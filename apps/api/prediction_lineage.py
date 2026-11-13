"""Immutable prediction batches with verified local data/model ancestry."""
import json,math,sqlite3
from pathlib import Path
from fastapi import APIRouter,Request,Query,HTTPException
from .core import database,db,digest
from . import artifact_publication as ap
from .data_withdrawals import assert_dataset_active,impact_overlay
router=APIRouter()

def fail(code,message,status=409):raise HTTPException(status,{'code':code,'message':message})
def init_db(var_dir):
    with database(var_dir) as c:
        c.execute('''CREATE TABLE IF NOT EXISTS prediction_batches(
            id TEXT PRIMARY KEY,created_at TEXT NOT NULL,model_id TEXT NOT NULL,
            prediction_dataset_id TEXT NOT NULL,training_dataset_id TEXT NOT NULL,data TEXT NOT NULL)''')
        c.execute("CREATE TRIGGER IF NOT EXISTS prediction_identity_no_update BEFORE UPDATE OF id,created_at,model_id,prediction_dataset_id,training_dataset_id ON prediction_batches BEGIN SELECT RAISE(ABORT,'prediction identity immutable'); END")
        c.execute("CREATE TRIGGER IF NOT EXISTS prediction_no_delete BEFORE DELETE ON prediction_batches BEGIN SELECT RAISE(ABORT,'prediction history immutable'); END")

def _read(var_dir,query,params=()):
    with sqlite3.connect((Path(var_dir).resolve()/'business.sqlite').as_uri()+'?mode=ro',uri=True) as c:
        c.row_factory=sqlite3.Row
        return [dict(r) for r in c.execute(query,params)]

def _owner(var_dir,record):
    rows=_read(var_dir,'SELECT data FROM prediction_batches WHERE id=?',(record['owner_id'],))
    if not rows:return 'ORPHAN'
    value=json.loads(rows[0]['data'])
    return 'COMMITTED' if ap.owner_reference(value).get('publication_id')==record['id'] else 'ORPHAN'

ap.register_owner('prediction',_owner)

def dataset_branch(var_dir,identifier):
    from .data import get_dataset_manifest,load_rows
    metadata=get_dataset_manifest(var_dir,identifier,allow_withdrawn=True)
    rows=load_rows(var_dir,identifier,include_revisions=True,allow_withdrawn=True)
    branch={'snapshot_id':identifier,'snapshot_sha256':metadata['sha256'],'content_sha256':metadata['content_sha256'],
      'schema_version':metadata['schema_version'],'row_count':metadata['row_count'],'source':metadata['source'],'synthetic':metadata['synthetic'],
      'quality_report_sha256':digest(metadata['quality_report']),'reference_version_id':metadata.get('reference_version_id'),
      'normalized_records_sha256':digest(rows),'publication_ref':metadata.get('publication_ref'),
      'provider_request':{'status':'UNAVAILABLE','request_id':None,'provider_verified':False,'reason':'没有实际供应商请求记录，不以手工声明代替请求证据'}}
    if metadata.get('quarantine_identity'):
        branch.update(quarantine_identity=metadata['quarantine_identity'],ancestor_dataset_ids=metadata['ancestor_dataset_ids'],session_dates_sha256=digest(metadata['session_dates']),eligible_row_count=metadata['eligible_row_count'],excluded_row_count=metadata['excluded_row_count'],exclusion_propagation='WHOLE_BAR')
    lineage=metadata.get('normalization_lineage')
    if lineage:
        from .raw_inputs import read_record,raw_content
        normalized=read_record(var_dir,'normalization_runs',lineage['normalization_id'])
        raw,content=raw_content(var_dir,lineage['raw_file_id'])
        branch.update(origin='SYNTHETIC_MANUAL_UPLOAD' if metadata['synthetic'] else 'AUTHORIZED_MANUAL_UPLOAD',
          normalization={'status':'VERIFIED','id':normalized['id'],'record_sha256':digest(normalized),'converter_version':lineage['converter_version'],'converter_sha256':lineage['converter_sha256'],'normalized_rows_sha256':lineage['normalized_rows_sha256'],'units':lineage['units'],'factors':lineage['factors']},
          raw_file={'status':'VERIFIED','id':raw['id'],'sha256':digest(content),'metadata_sha256':digest(raw),'file_name':raw['file_name'],'received_at':raw['received_at']})
    else:
        branch.update(origin='SYNTHETIC_FIXTURE' if metadata['synthetic'] else 'MANUAL_INLINE_IMPORT',
          normalization={'status':'INLINE_VALIDATED_NO_RETAINED_NORMALIZATION_RUN','id':None},
          raw_file={'status':'UNAVAILABLE','id':None,'sha256':None,'reason':'此历史导入路径未保留独立原始上传文件'})
    return branch

def _model_record(var_dir,identifier):
    rows=_read(var_dir,'SELECT metadata FROM model_experiments WHERE id=?',(identifier,))
    if not rows:fail('PREDICTION_MODEL_MISSING','预测引用的模型实验不存在')
    return json.loads(rows[0]['metadata'])

def _validate(var_dir,batch,lineage):
    from .data import load_rows
    result=_model_record(var_dir,batch['model_id'])
    from .models import verify_model_report_identity
    verify_model_report_identity(var_dir,result)
    if result.get('status')!='COMPLETED' or result.get('artifact')!=lineage['model_artifact'] or result.get('publication_ref')!=lineage.get('model_publication_ref'):
        fail('PREDICTION_MODEL_INTEGRITY','预测与已提交模型身份不一致')
    if result.get('publication_ref'):ap.verify_publication(var_dir,result['publication_ref'])
    artifact=lineage['model_artifact'];path=ap._path(Path(var_dir),artifact['path'])
    if not path.is_file() or digest(path.read_bytes())!=artifact['sha256']:fail('PREDICTION_MODEL_INTEGRITY','预测引用的模型文件摘要不符')
    model=json.loads(path.read_text())
    if lineage.get('configuration_snapshot')!=result.get('configuration_snapshot') or lineage.get('configuration_sha256')!=digest(result.get('configuration_snapshot')) or lineage.get('legacy_config_sha256')!=result.get('config_sha256'):
        fail('PREDICTION_CONFIG_INTEGRITY','预测配置快照不匹配')
    if lineage.get('run_id')!=result.get('job_id') or lineage.get('run_manifest_sha256')!=digest(result.get('run_manifest')) or lineage.get('report')!={'experiment_id':result['id'],'result_sha256':result.get('result_sha256')}:
        fail('PREDICTION_RUN_INTEGRITY','预测运行或报告身份不匹配')
    if lineage['training_dataset_id']!=result['config']['dataset_id'] or lineage['prediction_dataset_id']!=batch['snapshot_id'] or model['input']['id']!=lineage['training_dataset_id']:
        fail('PREDICTION_DATASET_INTEGRITY','预测数据归属不一致')
    for name,identifier in [('training',lineage['training_dataset_id']),('prediction',lineage['prediction_dataset_id'])]:
        if dataset_branch(var_dir,identifier)!=lineage['dataset_branches'][name]:fail('PREDICTION_LINEAGE_INTEGRITY','预测的数据、标准化或原始证据发生变化')
    research=None
    if result['config'].get('research_view_id'):
        from .models import _training_view, _research_view
        training=_training_view(var_dir,result,allow_withdrawn=True)
        identifier=batch.get('research_view_id')
        if not identifier:fail('PREDICTION_RESEARCH_VIEW_INTEGRITY','调整预测缺失明确的研究视图')
        research=_research_view(var_dir,identifier,batch['snapshot_id'],allow_withdrawn=True)
        if (training['snapshot']!=lineage.get('training_research_view_snapshot') or
            training['snapshot']!=batch.get('training_research_view_snapshot') or
            training['snapshot']!=model.get('research_view_snapshot') or
            research['snapshot']!=lineage.get('prediction_research_view_snapshot') or
            research['snapshot']!=batch.get('research_view_snapshot')):
            fail('PREDICTION_RESEARCH_VIEW_INTEGRITY','训练或预测调整视图与固定来源不一致')
    elif any(batch.get(k) for k in ('research_view_id','research_view_snapshot','training_research_view_snapshot')) or any(lineage.get(k) for k in ('training_research_view_snapshot','prediction_research_view_snapshot')):
        fail('PREDICTION_RESEARCH_VIEW_INTEGRITY','原价模型不能混入调整血缘')
    prep=lineage['preprocessor'];unsigned={k:v for k,v in prep.items() if k!='sha256'}
    if prep.get('sha256')!=digest(unsigned) or prep['mean']!=model['parameters']['mean'] or prep['scale']!=model['parameters']['scale'] or prep['training_sample_sha256']!=model['training_sample_sha256'] or prep['feature_order']!=model['feature_order']:
        fail('PREDICTION_PREPROCESSOR_INTEGRITY','预测预处理器与固定训练产物不一致')
    rows=load_rows(var_dir,batch['snapshot_id'],as_of=batch.get('decision_time'),allow_withdrawn=True)
    index={digest(row):row for row in rows}
    from .data import get_dataset_manifest
    prediction_meta=get_dataset_manifest(var_dir,batch['snapshot_id'],allow_withdrawn=True)
    dates=research['session_dates'] if research else prediction_meta.get('session_dates') or sorted({row['date'] for row in rows})
    if result['config'].get('framework') == 'qlib':
        from .models import ModelExperiment
        config = ModelExperiment.model_validate(result['config'])
        if batch['snapshot_id'] != config.dataset_id: fail('PREDICTION_DATASET_INTEGRITY', 'Qlib 首阶段预测须来自同一冻结快照')
        dates = config.qlib_session_dates
    if len(lineage['features'])!=len(batch['rows']):fail('PREDICTION_FEATURE_INTEGRITY','预测与特征条目数量不符')
    if result['config'].get('feature_set_version_id'):
        from . import models as m
        from datetime import datetime
        import time
        snapshot=m._feature_snapshot(var_dir,result,allow_withdrawn=True)
        if model.get('feature_set_snapshot')!=snapshot or batch['feature_set_id']!=snapshot['schema_hash']:
            fail('PREDICTION_FEATURE_INTEGRITY','FeatureSet identity mismatch')
        config=m.ModelExperiment.model_validate(result['config'])
        cutoff=datetime.fromisoformat(batch['decision_time']) if batch.get('decision_time') else None
        if batch.get('model_information_available_at')!=model['information_available_at'] or (cutoff and cutoff<datetime.fromisoformat(model['information_available_at'])):
            fail('PREDICTION_MODEL_INTEGRITY','Model not available at decision')
        if cutoff: dates=[d for d in dates if d<=cutoff.astimezone(m.SHANGHAI).date().isoformat()]
        records,axis,observed,excluded=m.feature_rows(rows,config,time.monotonic()+config.max_seconds,
            session_dates=dates,decision_cutoff=cutoff,feature_set_snapshot=snapshot)
        records=[r for r in records if axis and r['date']==axis[-1]]
        rebuilt=m.prediction_feature_lineage(records,axis,observed,config,model)
        scores=m.predict_values(model['parameters'],[r['x'] for r in records]).tolist() if records else []
        if len(rebuilt)!=len(batch['rows']): fail('PREDICTION_FEATURE_INTEGRITY','FeatureSet rows mismatch')
        for i,(feature,output,score) in enumerate(zip(rebuilt,batch['rows'],scores)):
            feature['prediction_id']=batch['batch_id']+':'+str(i)
            if feature!=lineage['features'][i] or output['prediction_id']!=feature['prediction_id'] or output['date']!=feature['date'] or output.get('symbol')!=feature['symbol'] or output['instrument_id']!=feature['instrument_id'] or output['feature_available_at']!=feature['feature_available_at'] or output['score']!=score:
                fail('PREDICTION_FEATURE_INTEGRITY','FeatureSet values, ordered columns, dependencies or score failed full reconstruction')
        return
    seen=set()
    for output,feature in zip(batch['rows'],lineage['features']):
        identifier=feature['prediction_id']
        if identifier in seen or identifier!=output.get('prediction_id') or feature['symbol']!=output.get('symbol') or feature['date']!=output['date']:
            fail('PREDICTION_FEATURE_INTEGRITY','单条预测与特征身份不符')
        seen.add(identifier)
        for ref in feature['row_references']:
            row=index.get(ref.get('row_sha256'))
            if row is None or any(ref.get(k)!=row.get(k,0 if k=='revision' else None) for k in ('symbol','date','revision','available_at')) or row['symbol']!=feature['symbol']:
                fail('PREDICTION_ROW_INTEGRITY','特征窗口引用不属于固定标准化数据')
        if feature.get('feature_order')!=prep['feature_order'] or set(feature.get('feature_inputs',{}))!=set(prep['feature_order']):
            fail('PREDICTION_FEATURE_INTEGRITY','因子次序或输入映射不一致')
        feature_identity={'feature_order':feature['feature_order'],'values':feature['raw_values'],'inputs':feature['feature_inputs'],'rows':feature['row_references']}
        if research:feature_identity['research_adjustment']=feature.get('research_adjustment')
        elif feature.get('research_adjustment'):fail('PREDICTION_RESEARCH_VIEW_INTEGRITY','原价特征不能携带调整证据')
        if feature.get('feature_sha256')!=digest(feature_identity):fail('PREDICTION_FEATURE_INTEGRITY','特征摘要不匹配')
        import numpy as np
        calculated=[];adjustment=None
        if research:
            from .research_adjustments import adjusted_window
            endpoint=dates.index(feature['date']) if feature['date'] in dates else -1
            days=dates[endpoint-model['lookback']:endpoint+1] if endpoint>=model['lookback'] else []
            observed={(r['symbol'],r['date']):r for r in rows}
            window_rows=[observed.get((feature['symbol'],day)) for day in days]
            if not window_rows or any(r is None for r in window_rows):fail('PREDICTION_FEATURE_INTEGRITY','调整窗口缺少原始行情')
            adjustment=adjusted_window(window_rows,research['context'],{},decision_time=batch['decision_time'],session_dates=dates)
            if adjustment!=feature.get('research_adjustment') or adjustment['available_at']!=feature.get('feature_available_at'):
                fail('PREDICTION_RESEARCH_VIEW_INTEGRITY','调整因子、可用时点或数值无法从固定原始证据重算')
        for factor in prep['feature_order']:
            from .models import FACTOR_REGISTRY, ADJUSTED_FACTOR_REGISTRY
            registry=ADJUSTED_FACTOR_REGISTRY if research else FACTOR_REGISTRY
            input_spec=feature['feature_inputs'][factor]
            if factor not in registry or input_spec.get('fields')!=registry[factor]['fields'] or input_spec.get('formula')!=registry[factor]['formula'] or input_spec.get('version')!=model['implementation_version']:
                fail('PREDICTION_FEATURE_INTEGRITY','因子公式、字段或实现身份不匹配')
            positions=feature['feature_inputs'][factor]['row_reference_indices']
            if not isinstance(positions,list) or not positions or any(type(i)!=int or not 0<=i<len(feature['row_references']) for i in positions):fail('PREDICTION_FEATURE_INTEGRITY','因子窗口索引无效')
            dependencies=[index[feature['row_references'][i]['row_sha256']] for i in positions]
            endpoint=dates.index(feature['date']) if feature['date'] in dates else -1
            window=dates[endpoint-model['lookback']:endpoint+1] if endpoint>=model['lookback'] else []
            expected_dates=([window[0],window[-1]] if factor=='momentum' and not research else window if factor in ('momentum','volatility','volume_ratio') else [window[-1]]) if window else []
            if [r['date'] for r in dependencies]!=expected_dates:fail('PREDICTION_FEATURE_INTEGRITY','特征引用的窗口不符合固定回看范围')
            from .data import aware
            if batch.get('decision_time') and any(aware(r['available_at'])>aware(batch['decision_time']) for r in dependencies):fail('PREDICTION_FEATURE_INTEGRITY','特征引用晚于预测决策时点')
            if adjustment and factor=='momentum':value=float(adjustment['research_closes'][-1])/float(adjustment['research_closes'][0])-1
            elif adjustment and factor=='volatility':value=float(np.std(np.diff(np.log([float(v) for v in adjustment['research_closes']])),ddof=0))
            elif adjustment and factor=='volume_ratio':value=float(adjustment['volumes_current_share_units'][-1])/float(np.mean([float(v) for v in adjustment['volumes_current_share_units'][:-1]]))-1
            elif factor=='momentum':value=float(dependencies[-1]['close'])/float(dependencies[0]['close'])-1
            elif factor=='volatility':value=float(np.std(np.diff(np.log([float(r['close']) for r in dependencies])),ddof=0))
            elif factor=='volume_ratio':value=float(dependencies[-1]['volume'])/float(np.mean([float(r['volume']) for r in dependencies[:-1]]))-1
            elif factor=='intraday_return':value=float(dependencies[-1]['close'])/float(dependencies[-1]['open'])-1
            elif factor=='range_ratio':value=(float(dependencies[-1]['high'])-float(dependencies[-1]['low']))/float(dependencies[-1]['close'])
            else:fail('PREDICTION_FEATURE_INTEGRITY','未登记的本地因子')
            calculated.append(value)
        if len(calculated)!=len(feature['raw_values']) or any(not math.isfinite(a) or not math.isclose(a,b,rel_tol=1e-12,abs_tol=1e-12) for a,b in zip(calculated,feature['raw_values'])):
            fail('PREDICTION_FEATURE_INTEGRITY','原始因子值与标准化数据记录不符')
        raw=feature['raw_values'];transformed=feature['transformed_values']
        if len(raw)!=len(prep['mean']) or len(transformed)!=len(raw) or not feature['row_references']:fail('PREDICTION_FEATURE_INTEGRITY','特征向量或窗口不完整')
        expected=[(x-mean)/scale for x,mean,scale in zip(raw,prep['mean'],prep['scale'])]
        if any(not math.isfinite(a) or not math.isclose(a,b,rel_tol=1e-12,abs_tol=1e-12) for a,b in zip(transformed,expected)):
            fail('PREDICTION_PREPROCESSOR_INTEGRITY','特征标准化值无法核对')
        score=sum(v*b for v,b in zip(transformed,model['parameters']['coefficients']))+model['parameters']['intercept']
        if not math.isclose(score,output['score'],rel_tol=1e-10,abs_tol=1e-12):fail('PREDICTION_SCORE_INTEGRITY','预测数值与固定参数不符')


def _public_overlay(var_dir,value,lineage):
    from .research_views import research_source_overlay
    value=impact_overlay(var_dir,value,[lineage['training_dataset_id'],lineage['prediction_dataset_id']])
    return research_source_overlay(var_dir,value,[lineage.get('training_research_view_snapshot'),lineage.get('prediction_research_view_snapshot')])

def persist_prediction(request,batch,lineage):
    var_dir=request.app.state.var_dir
    with db(request) as c:
        for identifier in (lineage['training_dataset_id'],lineage['prediction_dataset_id']):assert_dataset_active(var_dir,identifier)
        lineage={**lineage,'dataset_branches':{'training':dataset_branch(var_dir,lineage['training_dataset_id']),'prediction':dataset_branch(var_dir,lineage['prediction_dataset_id'])}}
        _validate(var_dir,batch,lineage)
        reference=ap.stage_json(var_dir,'prediction',batch['batch_id'],batch['batch_id'],{'batch':batch,'lineage':lineage})
        c.execute('INSERT INTO prediction_batches VALUES(?,?,?,?,?,?)',(batch['batch_id'],batch['generated_at'],batch['model_id'],batch['snapshot_id'],lineage['training_dataset_id'],json.dumps({'publication_intent':reference['publication_id']})))
        ap.bind_after_commit(var_dir,reference['publication_id'])
    return _public_overlay(var_dir,{**batch,'publication_ref':reference,'lineage_available':True,'integrity_status':'VERIFIED'},lineage)


def read_prediction(var_dir,identifier):
    rows=_read(var_dir,'SELECT * FROM prediction_batches WHERE id=?',(identifier,))
    if not rows:fail('PREDICTION_NOT_FOUND','预测记录不存在',404)
    row=rows[0];stored=json.loads(row['data']);ap.pending_guard(stored)
    if set(stored)!={'publication_ref'}:fail('PREDICTION_REFERENCE_INTEGRITY','预测正式引用缺失或含额外内容')
    manifest=ap.verify_publication(var_dir,stored['publication_ref'])
    if manifest['owner_kind']!='prediction' or manifest['owner_id']!=identifier:fail('PREDICTION_REFERENCE_INTEGRITY','预测引用所属对象不一致')
    payload=json.loads((Path(var_dir)/manifest['path']).read_text());batch,lineage=payload['batch'],payload['lineage']
    if batch['batch_id']!=row['id'] or batch['model_id']!=row['model_id'] or batch['snapshot_id']!=row['prediction_dataset_id'] or lineage['training_dataset_id']!=row['training_dataset_id'] or batch['generated_at']!=row['created_at']:
        fail('PREDICTION_REFERENCE_INTEGRITY','预测索引与不可变产物不一致')
    _validate(var_dir,batch,lineage)
    return payload,stored['publication_ref']

@router.get('/predictions/{identifier}')
def prediction(identifier:str,request:Request):
    payload,reference=read_prediction(request.app.state.var_dir,identifier);batch=payload['batch'];lineage=payload['lineage']
    return _public_overlay(request.app.state.var_dir,{**batch,'publication_ref':reference,'lineage_available':True,'integrity_status':'VERIFIED'},lineage)

@router.get('/predictions/{identifier}/lineage')
def lineage_detail(identifier:str,request:Request):
    payload,reference=read_prediction(request.app.state.var_dir,identifier);lineage=payload['lineage']
    return _public_overlay(request.app.state.var_dir,{'batch_id':identifier,'lineage':lineage,'publication_ref':reference,'integrity_status':'VERIFIED'},lineage)

@router.get('/predictions')
def predictions(request:Request,model_id:str|None=None,limit:int=Query(default=100,ge=1,le=500)):
    query='SELECT * FROM prediction_batches'+(' WHERE model_id=?' if model_id else '')+' ORDER BY created_at DESC,id LIMIT ?'
    rows=_read(request.app.state.var_dir,query,(model_id,limit) if model_id else (limit,));items=[]
    for row in rows:
        item={'batch_id':row['id'],'model_id':row['model_id'],'snapshot_id':row['prediction_dataset_id'],'training_dataset_id':row['training_dataset_id'],'created_at':row['created_at'],'integrity_status':'VERIFIED'}
        try:
            payload,_=read_prediction(request.app.state.var_dir,row['id'])
            item=_public_overlay(request.app.state.var_dir,item,payload['lineage'])
        except (HTTPException,ValueError,KeyError,TypeError,OSError):item['integrity_status']='BLOCKED'
        items.append(impact_overlay(request.app.state.var_dir,item,[row['training_dataset_id'],row['prediction_dataset_id']]))
    return {'items':items}
