"""Read-only daily comparison and explicit paired reevaluation of fixed manifests."""
import json
from decimal import Decimal
from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field
from .core import db, digest

POLICY_VERSION='daily-paired-reevaluation-v1'
CONTROLS=('dataset_id','initial_cash','train_ratio','commission_rate','minimum_commission','stamp_tax','slippage_bps','max_participation','annualization_days','fee_model','transfer_fee_treatment')
METHODS=('strategy','lookback','top_n','holding_days','stop_loss')
DECIMALS={'initial_cash','commission_rate','minimum_commission','stamp_tax','slippage_bps','max_participation','stop_loss'}
LIMITATIONS=['仅统一新建日线规则实验的登记口径，不启动任务；两项均须另行明确运行。',
             '运行后仍须重新核对实际日期轴与报告；同口径不是因果证明或策略通过。',
             '保留各自方法和退出参数；原实验、失败及报告均保留。']


def _experiment(c, identifier):
    from . import quant as q
    try:
        stored=q._find(c,identifier)
        row=q._decode(stored)
        try:row['result']=json.loads(stored['result']) if stored['result'] else None
        except (ValueError,TypeError):row['result']={'invalid_stored_report':True}
        if (digest(row['manifest'])!=row['manifest_hash'] or row['manifest'].get('config')!=row['config']
                or row['config'].get('dataset_id')!=row['dataset_id'] or row['config'].get('strategy')!=row['strategy']):
            raise ValueError('identity mismatch')
        return row
    except (ValueError,TypeError,KeyError):
        q.fail('EXPERIMENT_COMPARISON_INTEGRITY','实验固定清单或身份校验失败',409)


def _report(c, e):
    """Verify the stored publication and its original unsigned result checksum."""
    r=e['result']
    if r is None:return None,'NOT_AVAILABLE'
    try:
        run=c.execute('SELECT * FROM experiment_runs WHERE id=?',(r['run_id'],)).fetchone()
        unsigned={k:v for k,v in r.items() if k not in ('result_hash','run_id','generated_at')}
        if (not run or run['experiment_id']!=e['id'] or json.loads(run['result'])!=r
                or run['result_hash']!=r['result_hash'] or digest(unsigned)!=r['result_hash']
                or r['experiment_id']!=e['id'] or r['manifest_hash']!=e['manifest_hash']
                or r['manifest']!=e['manifest'] or r['data_hash']!=e['manifest'].get('data_hash')
                or r['evaluator_version']!=e['manifest'].get('evaluator_version')
                or not isinstance(r['metrics'],dict) or not isinstance(r['equity_curve'],list)):
            return None,'INVALID'
        return r,'READY'
    except (ValueError,TypeError,KeyError):return None,'INVALID'


def _get(obj,*keys):
    for key in keys:
        if not isinstance(obj,dict):return None
        obj=obj.get(key)
    return obj


def _canonical(value,field):
    if value is None:return None
    if field in DECIMALS:
        try:
            number=Decimal(value)
            return format(number.normalize(),'f') if number.is_finite() else None
        except Exception:return None
    return value


def _field(name,values):
    entries=[{'experiment_id':identifier,'value':_canonical(value,name),'status':'UNKNOWN' if _canonical(value,name) is None else 'KNOWN'} for identifier,value in values]
    known=all(v['status']=='KNOWN' for v in entries)
    status='UNKNOWN' if not known else 'MATCH' if len({digest(v['value']) for v in entries})==1 else 'DIFFERENT'
    return {'field':name,'status':status,'values':entries}


def compare(c,var,ids):
    from .data_withdrawals import impact_overlay
    experiments=[_experiment(c,identifier) for identifier in ids]
    facts=[];items=[]
    for e in experiments:
        r,state=_report(c,e);m=e['manifest'];config=e['config']
        dates=[point.get('date') for point in r['equity_curve']] if r else None
        if not dates or not all(isinstance(v,str) for v in dates):dates=None
        definition=({'valuation':'DAILY_MARK_TO_MARKET_NO_EXTERNAL_FLOWS','return':'EQUITY_RATIO_COST_AFTER',
                     'drawdown':'UNIT_NAV_FROM_INITIAL_CAPITAL'} if m.get('evaluator_version')=='daily-decimal-v1' else None)
        from .research_config import FEE_DEFAULTS
        from .historical_fees import config_manifest
        values={key:config.get(key,FEE_DEFAULTS.get(key)) for key in (*CONTROLS,*METHODS)}
        values['fee_policy']=m.get('fee_policy', config_manifest(config))
        values.update(data_hash=m.get('data_hash'),reference_version_id=m.get('reference_version_id'),
                      reference_sha256=_get(m,'dataset_manifest','manifest','reference_sha256'),
                      effective_dates=dates,fill_model=m.get('fill_model'),rule_set_id=m.get('rule_set_id'),
                      evaluator_version=m.get('evaluator_version'),valuation_return_definition=definition,
                      market=m.get('market'),frequency=m.get('frequency'),time_split=m.get('time_split'),
                      availability_policy=m.get('availability_policy'),code_sha256=m.get('code_sha256'),
                      dependency_lock_sha256=m.get('dependency_lock_sha256'),environment_hash=m.get('environment_hash'),
                      benchmark=r.get('benchmark') if r else None)
        facts.append((e['id'],values))
        warning=[] if state=='READY' else ['REPORT_NOT_AVAILABLE' if state=='NOT_AVAILABLE' else 'REPORT_INTEGRITY_INVALID']
        jobs=(c.execute("SELECT status FROM jobs WHERE kind='backtest' AND json_valid(payload) AND json_extract(payload,'$.experiment_id')=? ORDER BY created_at DESC,id DESC LIMIT 1",(e['id'],)).fetchone()
              if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='jobs'").fetchone() else None)
        item={'id':e['id'],'name':e['name'],'status':e['status'] if r or not jobs else jobs['status'],
              'report_state':state,'metrics':r['metrics'] if r else None,'manifest_hash':e['manifest_hash'],
              'report_url':'/api/v1/experiments/'+e['id']+'/report','manifest_url':'/api/v1/experiments/'+e['id'],
              'warnings':warning+(r.get('warnings',[]) if r else [])}
        items.append(impact_overlay(var,item,[e['dataset_id']]))
    keys=[key for key in facts[0][1] if key not in METHODS]
    fields=[_field(key,[(identifier,values[key]) for identifier,values in facts]) for key in keys]
    methods=[_field(key,[(identifier,values[key]) for identifier,values in facts]) for key in METHODS]
    differences=[field['field'] for field in fields if field['status']=='DIFFERENT']
    unknown=[field['field'] for field in fields if field['status']=='UNKNOWN']
    comparable=not differences and not unknown and all(item['report_state']=='READY' and item['reassessment']['status']=='NOT_REQUIRED' for item in items)
    return {'items':items,'comparable':comparable,'differences':differences,'comparison_fields':fields,
            'method_differences':methods,'conclusion':'INCONCLUSIVE','warnings':(['UNKNOWN_COMPARISON_FIELDS'] if unknown else [])+
            (['DATA_REASSESSMENT_REQUIRED'] if any(i['reassessment']['status']!='NOT_REQUIRED' for i in items) else []),
            'message':'登记与已发表结果口径一致；方法差异仍不构成因果或晋级证明' if comparable else '存在不同、未知或不可用口径，请先核对；保留所有原实验'}


def preview(c,request,baseline_id,candidate_id):
    from . import quant as q
    from .data import get_dataset_manifest
    from .data_withdrawals import assert_dataset_active, impact_overlay
    if baseline_id==candidate_id:q.fail('REEVALUATION_DISTINCT_REQUIRED','必须选择两个不同实验')
    baseline=_experiment(c,baseline_id);candidate=_experiment(c,candidate_id)
    datasets={};eligibility={}
    for e in (baseline,candidate):
        assert_dataset_active(request.app.state.var_dir,e['dataset_id'])
        fixed=get_dataset_manifest(request.app.state.var_dir,e['dataset_id'])
        if fixed.get('sha256')!=e['manifest'].get('data_hash'):
            q.fail('REEVALUATION_DATA_CHANGED','原固定数据摘要已变化',409)
        datasets[e['dataset_id']]=fixed
        eligibility[e['id']]=impact_overlay(request.app.state.var_dir,{},[e['dataset_id']])['reassessment']
    dataset=datasets[baseline['dataset_id']]
    output={}
    for role,e in (('baseline',baseline),('candidate',candidate)):
        # Only the two new fields have a known historical legacy meaning.
        from .research_config import FEE_DEFAULTS
        if any(e['config'].get(key,FEE_DEFAULTS.get(key)) is None for key in (*CONTROLS,*METHODS)):
            q.fail('REEVALUATION_UNKNOWN_CONFIGURATION','旧清单缺有效参数，不能推断统一重评条件',409)
        from .research_config import FEE_DEFAULTS
        params={key:baseline['config'].get(key,FEE_DEFAULTS.get(key)) for key in CONTROLS}
        params.update({key:e['config'][key] for key in METHODS})
        params['name']=('统一重评 '+('基线 ' if role=='baseline' else '候选 ')+e['name'])[:120]
        effective=q.ExperimentInput.model_validate(params).model_dump(exclude={'configuration_version_id'})
        output[role]={'effective_config':effective,'changes':[{'field':k,'before':e['config'].get(k),'after':v} for k,v in effective.items() if e['config'].get(k)!=v]}
    identity=q._source_identity()
    result={'baseline_id':baseline_id,'candidate_id':candidate_id,'baseline_manifest_hash':baseline['manifest_hash'],
            'candidate_manifest_hash':candidate['manifest_hash'],'policy_version':POLICY_VERSION,**output,'limitations':LIMITATIONS,
            'target_identity':{key:identity[key] for key in ('code_sha256','dependency_lock_sha256','environment_hash')},
            'dataset_sha256':dataset['sha256'],'source_dataset_manifests':{key:digest(value) for key,value in datasets.items()},
            'source_data_eligibility':eligibility}
    return {**result,'preview_hash':digest(result)}


class ReevaluationInput(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    baseline_id:str=Field(min_length=1,max_length=100)
    candidate_id:str=Field(min_length=1,max_length=100)
    baseline_manifest_hash:str=Field(pattern=r'^[a-f0-9]{64}$')
    candidate_manifest_hash:str=Field(pattern=r'^[a-f0-9]{64}$')
    preview_hash:str=Field(pattern=r'^[a-f0-9]{64}$')


def create_pair(body,request):
    from . import quant as q
    with db(request) as c:
        p=preview(c,request,body.baseline_id,body.candidate_id)
        if any(getattr(body,key)!=p[key] for key in ('baseline_manifest_hash','candidate_manifest_hash','preview_hash')):
            q.fail('REEVALUATION_PREVIEW_CHANGED','预览或原清单已变化，请重新核对',409)
        lineage={key:p[key] for key in ('baseline_id','candidate_id','baseline_manifest_hash','candidate_manifest_hash','preview_hash','policy_version')}
        baseline=q._create_experiment(q.ExperimentInput.model_validate(p['baseline']['effective_config']),request,lineage={**lineage,'role':'BASELINE'})
        candidate=q._create_experiment(q.ExperimentInput.model_validate(p['candidate']['effective_config']),request,lineage={**lineage,'role':'CANDIDATE'})
        return {'baseline':baseline,'candidate':candidate,'lineage':lineage}
