"""Preregistered chronological folds with mature-label gates and a separate final read."""
from __future__ import annotations
import math
from collections import Counter
from datetime import date,datetime,time,timedelta
from pydantic import BaseModel,ConfigDict,Field,StrictInt,field_validator,model_validator
from typing import Literal
from fastapi import HTTPException
from .core import digest
from . import models
from .portfolio_engine import aware

VERSION='walk-forward-ridge-v1'
class Strict(BaseModel):model_config=ConfigDict(extra='forbid')
class DateRange(Strict):
    start:date
    end:date
    @model_validator(mode='after')
    def ordered(self):
        if self.end<self.start:raise ValueError('日期范围必须有序且包含首尾日期')
        return self
class Fold(Strict):
    fold_id:str=Field(min_length=1,max_length=100)
    train:DateRange
    validation:DateRange
    test:DateRange
    refit_cutoff:datetime
    @field_validator('refit_cutoff')
    @classmethod
    def zoned(cls,v):return aware(v)
class Embargo(Strict):
    label_horizon_sessions:StrictInt=Field(ge=1,le=10)
    publish_delay_sessions:StrictInt=Field(ge=0,le=60)
class WalkForwardPlan(Strict):
    id:str=Field(min_length=1,max_length=100)
    version:StrictInt=Field(ge=1)
    mode:Literal['EXPANDING','ROLLING']
    refit_every_sessions:StrictInt=Field(ge=1,le=120)
    folds:list[Fold]=Field(min_length=1,max_length=12)
    final_holdout:DateRange
    evaluation_cutoff:datetime
    final_evaluation_cutoff:datetime
    embargo:Embargo
    @field_validator('evaluation_cutoff','final_evaluation_cutoff')
    @classmethod
    def zoned(cls,v):return aware(v)
    @model_validator(mode='after')
    def unique(self):
        if len({f.fold_id for f in self.folds})!=len(self.folds):raise ValueError('折叠ID不能重复')
        return self

def fail(code,message):raise HTTPException(422,{'code':code,'message':message})
def _end(day):return datetime.combine(date.fromisoformat(str(day)),time.max,models.SHANGHAI)
def _start(day):return datetime.combine(date.fromisoformat(str(day)),time.min,models.SHANGHAI)
def _parse(config,plan):
    return (config if isinstance(config,models.ModelExperiment) else models.ModelExperiment.model_validate(config),
            plan if isinstance(plan,WalkForwardPlan) else WalkForwardPlan.model_validate(plan))
def _validate(config,plan,axis):
    if not axis or axis!=sorted(set(axis)):fail('WALKFORWARD_SESSION_AXIS','完整交易日轴必须有序且唯一')
    if plan.embargo.label_horizon_sessions!=config.horizon:fail('WALKFORWARD_HORIZON_MISMATCH','隔离标签期限必须与模型标签一致')
    minimum=config.horizon+1+plan.embargo.publish_delay_sessions
    def bounds(span):
        first,last=span.start.isoformat(),span.end.isoformat()
        if first not in axis or last not in axis:fail('WALKFORWARD_DATE_COVERAGE','所有边界必须属于声明交易日轴')
        return axis.index(first),axis.index(last)
    hstart,hend=bounds(plan.final_holdout)
    if plan.evaluation_cutoff>=_start(plan.final_holdout.start) or plan.final_evaluation_cutoff<_end(plan.final_holdout.end):fail('WALKFORWARD_HOLDOUT_TIME','开发评价必须早于最终保留集；最终截止须覆盖保留集末日')
    previous=None;training_length=None
    for fold in plan.folds:
        tr,va,te=bounds(fold.train),bounds(fold.validation),bounds(fold.test)
        if not tr[1]<va[0]<=va[1]<te[0] or va[0]-tr[1]-1<minimum or te[0]-va[1]-1<minimum:fail('WALKFORWARD_EMBARGO','训练、验证、测试须按时间前进并满足标签期限和发布延迟隔离')
        if fold.refit_cutoff>=_start(fold.test.start) or fold.refit_cutoff<_end(fold.validation.end):fail('WALKFORWARD_REFIT_TIME','重新拟合截止应在验证结束后且严格早于测试首日')
        if plan.evaluation_cutoff<_end(fold.test.end):fail('WALKFORWARD_EVALUATION_TIME','开发测试评价截止不得早于测试末日')
        if te[1]>=hstart or hstart-te[1]-1<minimum:fail('WALKFORWARD_HOLDOUT_OVERLAP','最终保留集须与所有开发折分离并满足隔离边界')
        if previous:
            ptr,pva,pte=previous
            if te[0]-pte[0]!=plan.refit_every_sessions or te[0]<=pte[1] or tr[1]<=ptr[1] or va[0]<=pva[0]:fail('WALKFORWARD_REFIT_SCHEDULE','折叠须按预登记重训频率前进且测试不能重叠')
            if plan.mode=='EXPANDING' and tr[0]!=ptr[0]:fail('WALKFORWARD_EXPANDING_WINDOW','扩展窗口须保持训练起点')
            if plan.mode=='ROLLING' and (tr[0]<=ptr[0] or tr[1]-tr[0]+1!=training_length):fail('WALKFORWARD_ROLLING_WINDOW','滚动训练窗口须固定会话长度并前进')
        training_length=tr[1]-tr[0]+1;previous=(tr,va,te)
    return minimum

def _reference_context(reference):
    if reference is None:return None
    from .reference_data import ReferenceImport
    parsed=ReferenceImport.model_validate({k:reference[k] for k in ReferenceImport.model_fields if k in reference}).model_dump(mode='json')
    return {'instruments':{r['exchange']+'.'+r['local_code']:r for r in parsed['instruments']},
            'calendar':{(r['exchange'],r['date']):r for r in parsed['calendar']}}

def _reference_window(window,reference,cutoff=None):
    if reference is None:
        stamps=[aware(r['reference_available_at']) for r in window if r.get('reference_available_at')]
        if cutoff is not None and stamps and max(stamps)>cutoff:fail('REFERENCE_NOT_AVAILABLE_AT_FEATURE','证券参考事实晚于特征时点')
        return [],max(stamps) if stamps else None
    from .reference_data import active_interval
    symbol=window[-1]['symbol'];instrument=reference['instruments'].get(symbol)
    if instrument is None:fail('REFERENCE_INSTRUMENT_MISSING','历史证券不在冻结主数据中')
    dependencies=[];stamps=[]
    for row in window:
        day=row['date']
        if day<instrument['listed_at'] or instrument.get('delisted_at') and day>=instrument['delisted_at']:fail('REFERENCE_OUTSIDE_LISTING','不能把现有股票池回填到未上市或已退市区间')
        if row.get('instrument_id',instrument['instrument_id'])!=instrument['instrument_id']:fail('REFERENCE_INSTRUMENT_MISMATCH','证券身份与冻结主数据不符')
        status=active_interval(instrument['status_history'],day);name=active_interval(instrument['name_history'],day)
        if not status or not name:fail('REFERENCE_HISTORY_MISSING','缺失该交易日的历史身份或状态')
        if status['status']!='TRADING' or status['status']!=row.get('trade_status','TRADING'):fail('REFERENCE_NONTRADING','历史证券状态不允许构造该样本')
        dependencies.append({'date':day,'instrument_id':instrument['instrument_id'],'listed_at':instrument['listed_at'],'delisted_at':instrument.get('delisted_at'),'status':status,'name':name})
        stamps.extend([aware(status['available_at']),aware(name['available_at'])])
        if row.get('reference_available_at'):stamps.append(aware(row['reference_available_at']))
    start=date.fromisoformat(window[0]['date']);end=date.fromisoformat(window[-1]['date'])
    window_days={r['date'] for r in window}
    for offset in range((end-start).days+1):
        day=(start+timedelta(days=offset)).isoformat();entry=reference['calendar'].get((instrument['exchange'],day))
        if entry is None or bool(entry['is_open'])!=(day in window_days):fail('REFERENCE_SESSION_AXIS','特征窗口未保留完整声明交易日轴')
        dependencies.append({'calendar':entry});stamps.append(aware(entry['available_at']))
    maximum=max(stamps)
    if cutoff is not None and maximum>cutoff:fail('REFERENCE_NOT_AVAILABLE_AT_FEATURE','历史参考事实在该特征决策时点尚不可用')
    return dependencies,maximum

def build_samples(rows,config,session_dates,*,feature_start,feature_end,adjustment_context=None,deadline=None,reference=None):
    """Derive sample values only in the explicitly supplied feature range.

    Raw rows after feature_end are not required: labels crossing that bound remain
    unavailable. Late label rows may mature later; they are never backfilled as features.
    """
    config=config if isinstance(config,models.ModelExperiment) else models.ModelExperiment.model_validate(config)
    if len(rows)>config.max_rows:fail('WALKFORWARD_ROW_BUDGET','输入超出冻结的模型行数预算')
    start,end=str(feature_start),str(feature_end);axis=list(session_dates)
    source=[r for r in rows if r['date']<=end];index={}
    for row in source:
        key=(row['symbol'],row['date'])
        if key in index:fail('WALKFORWARD_ROW_REVISION','模型滚动研究只接受已选定修订的唯一日线')
        if row.get('price_type','raw')!='raw':fail('WALKFORWARD_PRICE_PURPOSE','研究输入必须保留原始价')
        if adjustment_context is None and row.get('company_action','NONE')!='NONE':fail('WALKFORWARD_ACTION_VIEW_REQUIRED','公司行为行情须显式绑定研究视图')
        index[key]=row
    # Call the trusted registered feature builder per window so invalid adjustment
    # coverage becomes an explicit sample exclusion rather than erasing other folds.
    records=[];excluded=[];symbols=sorted({r['symbol'] for r in source});reference_context=_reference_context(reference)
    if sum(start<=day<=end for day in axis)*len(symbols)>200000:fail('WALKFORWARD_SCAN_BUDGET','候选样本扫描超过二十万证券会话，请缩小计划')
    for i,day in enumerate(axis):
        if not start<=day<=end:continue
        for symbol in symbols:
            models._deadline(deadline)
            base={'symbol':symbol,'date':day,'feature_time':_end(day).isoformat()}
            if i<config.lookback:
                excluded.append({**base,'reason_code':'FEATURE_WINDOW_INSUFFICIENT'});continue
            window=[index.get((symbol,d)) for d in axis[i-config.lookback:i+1]]
            if any(r is None for r in window):excluded.append({**base,'reason_code':'FEATURE_WINDOW_MISSING'});continue
            try:
                reference_dependencies,reference_time=_reference_window(window,reference_context,_end(day))
                features,_,_,counts=models.feature_rows(window,config,deadline,session_dates=axis[i-config.lookback:i+1],adjustment_context=adjustment_context)
                feature=next((r for r in features if r['date']==day),None)
                if feature is None:
                    reason='FEATURE_LATE_OR_UNAVAILABLE' if counts['late_or_unavailable'] else 'FEATURE_NONTRADING' if counts['nontrading'] else 'FEATURE_ZERO_VOLUME' if counts['zero_volume_window'] else 'FEATURE_WINDOW_MISSING'
                    excluded.append({**base,'reason_code':reason});continue
                if aware(feature['decision_time'])!=_end(day):fail('WALKFORWARD_FEATURE_DECISION','特征不能通过推迟声明决策时点使用未来信息')
                feature['feature_available_at']=max([aware(feature['feature_available_at'])]+[aware(r['available_at']) for r in window]+([reference_time] if reference_time is not None else [])).isoformat()
                if aware(feature['feature_available_at'])>aware(feature['decision_time']):fail('WALKFORWARD_FUTURE_FEATURE','特征包含晚于自身决策时点的信息')
            except HTTPException as exc:
                detail=exc.detail if isinstance(exc.detail,dict) else {}
                if detail.get('code')=='MODEL_BUDGET_EXCEEDED':raise
                excluded.append({**base,'reason_code':detail.get('code','FEATURE_CONTRACT_BLOCKED')});continue
            sample={**feature,'date_index':i,'feature_time':feature['decision_time'],
                    'reference_dependencies':reference_dependencies,
                    'raw_feature_rows':[{'date':r['date'],'available_at':r['available_at'],'sha256':digest(r)} for r in window],
                    'label':None,'label_end':None,'entry_date':None,'label_available_at':None,'label_status':'UNAVAILABLE'}
            terminal=i+config.horizon+1
            if terminal<len(axis):sample.update(entry_date=axis[i+1],label_end=axis[terminal])
            if terminal>=len(axis) or axis[terminal]>end:
                sample['label_reason']='LABEL_OUTSIDE_RANGE'
            else:
                sample.update(entry_date=axis[i+1],label_end=axis[terminal])
                label_rows=[index.get((symbol,d)) for d in axis[i+1:terminal+1]]
                if any(r is None for r in label_rows):sample['label_reason']='LABEL_ROWS_MISSING'
                elif any(r.get('trade_status','TRADING')!='TRADING' for r in label_rows):sample['label_reason']='LABEL_NONTRADING'
                else:
                    available=max((aware(r['available_at']) for r in label_rows))
                    sample['label_available_at']=available.isoformat()
                    try:
                        label_reference,label_reference_time=_reference_window(label_rows,reference_context)
                        sample['label_reference_dependencies']=label_reference
                        if label_reference_time is not None:available=max(available,label_reference_time)
                        sample['label_available_at']=available.isoformat()
                        if adjustment_context:
                            from .research_adjustments import adjusted_label
                            evidence=adjusted_label(label_rows,adjustment_context,{},label_available_at=available,session_dates=axis)
                            value=evidence['log_return'];sample['research_label']=evidence;sample['label_available_at']=evidence['availability_at']
                        else:
                            value=math.log(float(label_rows[-1]['open']))-math.log(float(label_rows[0]['open']))
                        if not math.isfinite(value):fail('WALKFORWARD_LABEL_NONFINITE','标签不是有限值')
                        sample.update(label=value,label_status='AVAILABLE',raw_label_rows=[{'date':r['date'],'available_at':r['available_at'],'sha256':digest(r)} for r in label_rows])
                    except (HTTPException,ValueError,OverflowError) as exc:
                        detail=exc.detail if isinstance(exc,HTTPException) and isinstance(exc.detail,dict) else {}
                        sample['label_reason']=detail.get('code','LABEL_INVALID')
            sample['sample_id']='wfs_'+digest({'symbol':symbol,'date':day,'features':sample['raw_feature_rows'],'label_end':sample['label_end']})[:24]
            records.append(sample)
    return {'samples':records,'feature_exclusions':excluded,'label_convention':'BUY_HOLD_GROSS_CASH_RETAINED' if adjustment_context else 'RAW_OPEN_TO_OPEN_LOG_RETURN'}

def _partition(samples,feature_exclusions,span,cutoff,name):
    chosen=[];excluded=[];first,last=span.start.isoformat(),span.end.isoformat()
    for entry in feature_exclusions:
        if first<=entry['date']<=last:excluded.append({**entry,'partition':name})
    for sample in samples:
        if not first<=sample['date']<=last:continue
        reasons=[]
        if aware(sample['feature_available_at'])>aware(sample['feature_time']):reasons.append('FEATURE_AFTER_DECISION')
        if aware(sample['feature_available_at'])>cutoff:reasons.append('FEATURE_AFTER_PARTITION_CUTOFF')
        if sample['label_status']!='AVAILABLE':reasons.append(sample.get('label_reason','LABEL_UNAVAILABLE'))
        elif sample['label_end']>last:reasons.append('LABEL_CROSSES_PARTITION_END')
        if sample.get('label_available_at') and aware(sample['label_available_at'])>cutoff:reasons.append('LABEL_NOT_MATURE_AT_CUTOFF')
        if reasons:
            excluded.append({'sample_id':sample['sample_id'],'symbol':sample['symbol'],'date':sample['date'],'feature_time':sample['feature_time'],'label_end':sample.get('label_end'),'label_available_at':sample.get('label_available_at'),'partition':name,'reason_codes':reasons})
        else:chosen.append(sample)
    return {'count':len(chosen),'samples':chosen,'samples_sha256':digest(chosen),'exclusions':excluded,
            'maximum_feature_available_at':max((s['feature_available_at'] for s in chosen),key=aware,default=None),
            'maximum_label_end':max((s['label_end'] for s in chosen),default=None),
            'maximum_label_available_at':max((s['label_available_at'] for s in chosen),key=aware,default=None),
            'cutoff':cutoff.isoformat(),'range':span.model_dump(mode='json')}

def _predictions(samples,params):
    values=models.predict_values(params,[s['x'] for s in samples]).tolist() if samples else []
    return [{'sample_id':s['sample_id'],'symbol':s['symbol'],'date':s['date'],'feature_time':s['feature_time'],'feature_available_at':s['feature_available_at'],
             'score':value,'label':s['label'],'label_end':s['label_end'],'label_available_at':s['label_available_at'],'mode':'RESEARCH_DIAGNOSTIC'} for s,value in zip(samples,values)]

def _diagnostics(train,validation,test,params):
    baseline={**params,'coefficients':[0.0]*len(params['coefficients'])}
    return {'model':{key:models.metrics(samples,params) for key,samples in [('train',train),('validation',validation),('test',test)]},
            'train_mean':{'id':'TRAIN_MEAN','fit_partition':'train','constant_prediction':params['intercept'],
                          'metrics':{key:models.metrics(samples,baseline) for key,samples in [('train',train),('validation',validation),('test',test)]}},
            'costs_included':False,'claim':'PREDICTION_ERROR_NOT_TRADABLE_RETURN'}

def run_walkforward(rows,config,plan,session_dates,adjustment_context=None,deadline=None,*,reference=None):
    config,plan=_parse(config,plan);gap=_validate(config,plan,session_dates)
    if bool(config.research_view_id)!=bool(adjustment_context):fail('WALKFORWARD_RESEARCH_VIEW','调整配置与显式调整上下文必须一致')
    if len(rows)>config.max_rows:fail('WALKFORWARD_ROW_BUDGET','输入超出冻结的模型行数预算')
    dev_end=plan.folds[-1].test.end.isoformat()
    # Never construct final-holdout features or labels in the development stage.
    bounded=[r for r in rows if r['date']<=dev_end]
    built=build_samples(bounded,config,session_dates,feature_start=plan.folds[0].train.start,feature_end=dev_end,adjustment_context=adjustment_context,deadline=deadline,reference=reference)
    output=[]
    for fold in plan.folds:
        models._deadline(deadline)
        parts={name:_partition(built['samples'],built['feature_exclusions'],getattr(fold,name),plan.evaluation_cutoff if name=='test' else _end(fold.train.end) if name=='train' else fold.refit_cutoff,name) for name in ('train','validation','test')}
        samples={name:value['samples'] for name,value in parts.items()}
        minimums={'train':max(12,3*len(config.factors)),'validation':4,'test':4}
        insufficient=[name for name,n in minimums.items() if len(samples[name])<n]
        result={'fold_id':fold.fold_id,'definition':fold.model_dump(mode='json'),'partitions':parts,'status':'INSUFFICIENT_EVIDENCE' if insufficient else 'COMPLETED',
                'training_info_cutoff':_end(fold.train.end).isoformat(),'selection_info_cutoff':fold.refit_cutoff.isoformat(),
                'embargo_exclusions':[{'sample_id':r['sample_id'],'symbol':r['symbol'],'date':r['date'],'reason_code':'BOUNDARY_EMBARGO'} for r in built['samples'] if fold.train.end.isoformat()<r['date']<fold.validation.start.isoformat() or fold.validation.end.isoformat()<r['date']<fold.test.start.isoformat()],
                'insufficient_partitions':insufficient,'minimum_samples':minimums,'minimum_embargo_sessions':gap,'parameters':None,'selected_alpha':None,'candidates':[],
                'predictions':[],'diagnostics':None,'preprocessing_fit_partition':'train','selection_partitions':['train','validation'],'evidence_decision':'INCONCLUSIVE'}
        if not any(name in insufficient for name in ('train','validation')):
            chosen,candidates=models.train_select({'train':samples['train'],'validation':samples['validation']},config,deadline)
            params=chosen['parameters'];result.update(parameters=params,selected_alpha=chosen['alpha'],candidates=candidates,
                predictions=_predictions(samples['test'],params),diagnostics=_diagnostics(samples['train'],samples['validation'],samples['test'],params),
                information_available_at=max((parts[n]['maximum_label_available_at'] for n in ('train','validation')),key=aware))
        output.append(result)
    last=output[-1];final_model=None
    if last['parameters'] is not None:
        value={'schema_version':VERSION,'fold_id':last['fold_id'],'selection':'LAST_PREREGISTERED_FOLD_NOT_BEST_TEST','parameters':last['parameters'],
               'plan_sha256':digest(plan.model_dump(mode='json')),'config_sha256':digest(config.model_dump(mode='json')),
               'train_samples_sha256':last['partitions']['train']['samples_sha256'],'validation_samples_sha256':last['partitions']['validation']['samples_sha256'],
               'fit_partition':'train','information_available_at':last['information_available_at'],'feature_order':config.factors,
               'refit_cutoff':last['definition']['refit_cutoff'],'training_info_cutoff':last['training_info_cutoff'],'selection_info_cutoff':last['selection_info_cutoff']}
        final_model={**value,'model_sha256':digest(value)}
    return {'schema_version':VERSION,'plan':plan.model_dump(mode='json'),'folds':output,'final_model':final_model,
            'final_holdout':{'status':'RESERVED_NOT_EVALUATED','range':plan.final_holdout.model_dump(mode='json'),'labels_read':False},
            'development_input_sha256':digest(bounded),'minimum_embargo_sessions':gap,'embargo_method':'HORIZON_PLUS_ONE_PLUS_DECLARED_DELAY_AND_ACTUAL_MATURITY_PURGE',
            'label_convention':built['label_convention'],'causal_reuse_policy':'LATER_PREREGISTERED_FOLDS_MAY_TRAIN_ON_MATURE_PREVIOUS_TEST_SAMPLES_WITHOUT_TEST_SCORE_SELECTION','reference_gate':'DECLARED_PIT_HISTORY' if reference is not None else 'PURE_FIXTURE_NO_REFERENCE_AUTHORITY','status':'COMPLETED' if all(f['status']=='COMPLETED' for f in output) else 'INSUFFICIENT_EVIDENCE','evidence_decision':'INCONCLUSIVE','costs_included':False}

def evaluate_final_holdout(rows,config,plan,session_dates,final_model,*,evaluation_cutoff,adjustment_context=None,deadline=None,reference=None):
    config,plan=_parse(config,plan);_validate(config,plan,session_dates);cutoff=aware(evaluation_cutoff)
    if cutoff!=plan.final_evaluation_cutoff:fail('WALKFORWARD_FINAL_CUTOFF','最终评价必须使用预登记截止时点')
    if not final_model or final_model.get('model_sha256')!=digest({k:v for k,v in final_model.items() if k!='model_sha256'}):fail('WALKFORWARD_FINAL_MODEL','最终模型摘要缺失或不一致')
    if (final_model.get('plan_sha256')!=digest(plan.model_dump(mode='json')) or final_model.get('config_sha256')!=digest(config.model_dump(mode='json')) or
        final_model.get('fold_id')!=plan.folds[-1].fold_id or final_model.get('fit_partition')!='train' or final_model.get('selection')!='LAST_PREREGISTERED_FOLD_NOT_BEST_TEST' or
        aware(final_model['information_available_at'])>=_start(plan.final_holdout.start)):
        fail('WALKFORWARD_FINAL_MODEL','最终模型必须是预登记最后折且信息早于最终保留集')
    if bool(config.research_view_id)!=bool(adjustment_context):fail('WALKFORWARD_RESEARCH_VIEW','调整配置与显式调整上下文必须一致')
    built=build_samples(rows,config,session_dates,feature_start=plan.final_holdout.start,feature_end=plan.final_holdout.end,adjustment_context=adjustment_context,deadline=deadline,reference=reference)
    part=_partition(built['samples'],built['feature_exclusions'],plan.final_holdout,cutoff,'final_holdout');params=final_model['parameters']
    baseline={**params,'coefficients':[0.0]*len(params['coefficients'])}
    return {'schema_version':VERSION,'stage':'FINAL_HOLDOUT_EVALUATION','model_sha256':final_model['model_sha256'],'partition':part,
            'predictions':_predictions(part['samples'],params),'model_metrics':models.metrics(part['samples'],params),'train_mean_metrics':models.metrics(part['samples'],baseline),
            'status':'COMPLETED' if part['count']>=4 else 'INSUFFICIENT_EVIDENCE','evidence_decision':'INCONCLUSIVE','selection_performed':False,'refit_performed':False,'costs_included':False}
