"""Date-complete OOS inference; never condition trade eligibility on future labels."""
from fastapi import HTTPException
from . import models
from .core import digest
from .data import aware
from .walkforward_engine import _end,_reference_context,_reference_window,_validate

VERSION='walkforward-oos-batches-v1'

def build_oos_batches(rows,config,plan,session_dates,calculated,phase,*,final_model=None,adjustment_context=None,reference=None,deadline=None):
    """Use each predeclared test date, including dates without mature labels.

    Every date has a batch, including explicit missing-feature/model exclusions.
    The portfolio policy, not future outcomes, decides whether to rebalance.
    """
    _validate(config,plan,session_dates)
    if phase not in ('DEVELOPMENT','FINAL'):raise ValueError('unknown research phase')
    index={}
    for row in rows:
        key=(row['symbol'],row['date'])
        if key in index:models.fail('WALKFORWARD_ROW_REVISION','预测输入存在重复修订')
        if row.get('price_type','raw')!='raw':models.fail('WALKFORWARD_PRICE_PURPOSE','预测只接受固定原始价')
        index[key]=row
    ref=_reference_context(reference)
    symbols=sorted({r['symbol'] for r in rows})
    specs=[]
    if phase=='DEVELOPMENT':
        byid={f['fold_id']:f for f in calculated['folds']}
        if len(byid)!=len(plan.folds):models.fail('OOS_FOLD_IDENTITY','预测缺折或重复折')
        for fold in plan.folds:
            fit=byid.get(fold.fold_id)
            if not fit or fit['definition']!=fold.model_dump(mode='json'):models.fail('OOS_FOLD_IDENTITY','折定义与预登记不一致')
            info={'fold_id':fold.fold_id,'parameters':fit['parameters'],'training_info_cutoff':fit['training_info_cutoff'],
                  'model_information_available_at':fit.get('information_available_at'),'refit_cutoff':fold.refit_cutoff.isoformat(),
                  'train_samples_sha256':fit['partitions']['train']['samples_sha256'],'validation_samples_sha256':fit['partitions']['validation']['samples_sha256']}
            specs.append((fold.test,info,digest(info)))
    else:
        if not final_model or final_model['model_sha256']!=digest({k:v for k,v in final_model.items() if k!='model_sha256'}):models.fail('OOS_FINAL_MODEL','最终预测模型身份不一致')
        if (final_model.get('plan_sha256')!=digest(plan.model_dump(mode='json')) or
            final_model.get('config_sha256')!=digest(config.model_dump(mode='json')) or
            final_model.get('fold_id')!=plan.folds[-1].fold_id or final_model.get('fit_partition')!='train' or
            final_model.get('selection')!='LAST_PREREGISTERED_FOLD_NOT_BEST_TEST'):
            models.fail('OOS_FINAL_MODEL','最终预测模型未绑定当前计划、特征配置和固定最后折')
        info={**final_model,'model_information_available_at':final_model['information_available_at']}
        specs=[(plan.final_holdout,info,final_model['model_sha256'])]
    batches=[];seen=set()
    for interval,info,modelhash in specs:
        for i,day in enumerate(session_dates):
            if not str(interval.start)<=day<=str(interval.end):continue
            if day in seen:models.fail('OOS_OVERLAPPING_DATE','同一日期不能由多个折发布预测')
            seen.add(day);decision=_end(day);outputs=[];excluded=[];feature_evidence=[]
            params=info['parameters']
            if params is not None and (aware(info['model_information_available_at'])>decision or aware(info['refit_cutoff'])>=decision or aware(info['training_info_cutoff'])>=decision):models.fail('OOS_MODEL_FUTURE','模型训练或选择时点晚于预测')
            for symbol in symbols:
                models._deadline(deadline)
                if params is None:excluded.append({'symbol':symbol,'reason_code':'NO_FITTED_TRAIN_VALIDATION_MODEL'});continue
                if i<config.lookback:excluded.append({'symbol':symbol,'reason_code':'FEATURE_WINDOW_INSUFFICIENT'});continue
                window=[index.get((symbol,d)) for d in session_dates[i-config.lookback:i+1]]
                if any(r is None for r in window):excluded.append({'symbol':symbol,'reason_code':'FEATURE_WINDOW_MISSING'});continue
                if adjustment_context is None and any(r.get('company_action','NONE')!='NONE' for r in window):excluded.append({'symbol':symbol,'reason_code':'WALKFORWARD_ACTION_VIEW_REQUIRED'});continue
                try:
                    dependencies,ref_time=_reference_window(window,ref,decision)
                    features,_,_,counts=models.feature_rows(window,config,deadline,session_dates=session_dates[i-config.lookback:i+1],adjustment_context=adjustment_context)
                    feature=next((r for r in features if r['date']==day),None)
                    if feature is None:excluded.append({'symbol':symbol,'reason_code':'FEATURE_LATE_MISSING_OR_NONTRADING','counts':counts});continue
                    if aware(feature['decision_time'])!=decision:models.fail('OOS_FEATURE_CLOCK','特征不可推迟决策时点')
                    available=max([aware(feature['feature_available_at'])]+[aware(r['available_at']) for r in window]+([ref_time] if ref_time else []))
                    if available>decision:models.fail('OOS_FEATURE_FUTURE','特征晚于决策时点')
                    score=float(models.predict_values(params,[feature['x']])[0])
                    evidence={'symbol':symbol,'date':day,'feature_time':decision.isoformat(),'feature_available_at':available.isoformat(),
                              'feature_values':feature['x'],'raw_rows':[{'date':r['date'],'sha256':digest(r),'available_at':r['available_at']} for r in window],
                              'reference_dependencies':dependencies,'feature_order':config.factors}
                    feature_evidence.append(evidence);outputs.append({'symbol':symbol,'score':score,'feature_available_at':available.isoformat(),'feature_evidence_sha256':digest(evidence)})
                except HTTPException as exc:
                    detail=exc.detail if isinstance(exc.detail,dict) else {}
                    if detail.get('code')=='MODEL_BUDGET_EXCEEDED':raise
                    excluded.append({'symbol':symbol,'reason_code':detail.get('code','FEATURE_CONTRACT_BLOCKED')})
            value={'schema_version':VERSION,'date':day,'fold_id':info['fold_id'],'phase':phase,'decision_time':decision.isoformat(),'synthetic':True,
                   'rows':outputs,'exclusions':excluded,'feature_evidence':feature_evidence,'model_sha256':modelhash,'model_parameters_sha256':digest(params),
                   'model_information_available_at':info.get('model_information_available_at'),'training_info_cutoff':info['training_info_cutoff'],'refit_cutoff':info['refit_cutoff'],
                   'oos_range':interval.model_dump(mode='json'),'labels_used_for_inference':False,'training_or_validation_rows_in_batch':False}
            batches.append({**value,'batch_id':'wfp_'+digest(value)[:24]})
    return batches
