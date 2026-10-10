"""Bounded synthetic daily shadow: frozen inference and append-only economic replay.

The execution kernel remains HISTORICAL_RESEARCH. This adapter does not certify
real market feeds, exchange rules, live trading or real forward observation days.
"""
from __future__ import annotations
import copy
from datetime import date,datetime,time as day_time
import math
import time
from fastapi import HTTPException
from .core import digest
from . import models
from .portfolio_engine import PortfolioPolicy,AccountSnapshot,RuleSet,ExitPolicy,aware,TZ,cents,money,_context,build_target
from .walkforward_portfolio_engine import SchedulePolicy,simulate_walkforward_portfolio
from .walkforward_engine import _reference_context,_reference_window
from .portfolio_evaluation import evaluate_portfolio

VERSION='synthetic-shadow-engine-v1'


def fail(code):raise HTTPException(422,{'code':code,'message':code})


def _validate(frozen):
    required={'model','model_sha256','model_config','policy','rules','action_version','flow_version','schedule_policy','exit_policy','account','strategy_version','protocol_sha256','reference','session_dates'}
    if set(frozen)!=required:fail('SHADOW_FROZEN_INPUT_KEYS')
    model=frozen['model'];config=models.ModelExperiment.model_validate(frozen['model_config'])
    if digest(model)!=frozen['model_sha256']:fail('SHADOW_MODEL_IDENTITY')
    if model.get('model_type')!='ridge' or model.get('input',{}).get('synthetic') is not True:fail('SHADOW_SYNTHETIC_PUBLISHED_RIDGE_REQUIRED')
    if config.research_view_id or model.get('research_view_snapshot'):fail('SHADOW_ADJUSTMENT_VIEW_NOT_YET_SUPPORTED')
    if model.get('feature_order')!=config.factors or model.get('lookback')!=config.lookback or model.get('horizon')!=config.horizon:fail('SHADOW_FEATURE_CONFIG_MISMATCH')
    policy=PortfolioPolicy.model_validate(frozen['policy']);account=AccountSnapshot.model_validate(frozen['account'])
    RuleSet.model_validate(frozen['rules']);ExitPolicy.model_validate(frozen['exit_policy']);SchedulePolicy.model_validate(frozen['schedule_policy'])
    if frozen['strategy_version']!=policy.strategy_version:fail('SHADOW_STRATEGY_VERSION_MISMATCH')
    if set(policy.allowed_symbols)-set(model.get('universe',[])):fail('SHADOW_MODEL_UNIVERSE_MISMATCH')
    if account.lots or cents(account.frozen_cash_cny) or cents(account.cash_cny)<=0:fail('SHADOW_INITIAL_FLAT_ACCOUNT_REQUIRED')
    if frozen['reference'].get('synthetic') is not True or any(frozen[k].get('synthetic') is not True for k in ('action_version','flow_version')):fail('SHADOW_SYNTHETIC_INPUTS_REQUIRED')
    # Bootstrap has an explicit cash ledger. Corporate events/flows require the
    # mature multi-session kernel and cannot silently happen in the initial mark.
    if frozen['action_version'].get('actions') or frozen['flow_version'].get('flows'):fail('SHADOW_ACTIONS_FLOWS_NOT_YET_SUPPORTED')
    from .portfolio_actions import versions,validate_versions
    actions,flows=versions(frozen['action_version'],frozen['flow_version'])
    if flows.completeness!='COMPLETE' or flows.valuation_policy!='EXACT_SESSION_CLOSE':fail('SHADOW_EXPLICIT_COMPLETE_FLOWS_REQUIRED')
    _,_,instruments,_,calendar=_context(frozen['reference'],frozen['rules'],account.as_of)
    validate_versions(actions,flows,start=account.as_of.astimezone(TZ).date(),end=policy.valid_until.astimezone(TZ).date(),
        symbols=policy.allowed_symbols,instruments=instruments,calendar=calendar,decision=account.as_of,policy=policy)
    axis=frozen['session_dates']
    if not isinstance(axis,list) or not axis or len(axis)>10000 or axis!=sorted(set(axis)):fail('SHADOW_SESSION_AXIS')
    return model,config,policy,account


def _canonical(report,protocol):
    orders={o['order_id']:'shadow_order_'+digest({'protocol':protocol,'sequence':i,'symbol':o['symbol'],'side':o['side'],'earliest_session':o['earliest_session']})[:24] for i,o in enumerate(report['orders'])}
    ledger=[];event_ids={}
    for i,event in enumerate(report['ledger']):
        event=copy.deepcopy(event);raw=event.pop('event_id')
        if event['order_id'] is not None:event['order_id']=orders[event['order_id']]
        identifier='shadow_event_'+digest({'protocol':protocol,'sequence':i,'event':event})[:24]
        event['event_id']=identifier;event_ids[raw]=identifier;ledger.append(event)
    return ledger,orders,event_ids


def _forecast(frozen,rows,config,model,policy,session,decision,deadline):
    axis=frozen['session_dates'];i=axis.index(session);index={(r['symbol'],r['date']):r for r in rows}
    ref=_reference_context(frozen['reference']);outputs=[];exclusions=[];evidence=[]
    info=aware(model['information_available_at'])
    if info>decision:fail('SHADOW_MODEL_NOT_KNOWN_AT_DECISION')
    for symbol in sorted(policy.allowed_symbols):
        if i<config.lookback:exclusions.append({'symbol':symbol,'reason_code':'FEATURE_WINDOW_INSUFFICIENT'});continue
        window=[index.get((symbol,d)) for d in axis[i-config.lookback:i+1]]
        if any(r is None for r in window):exclusions.append({'symbol':symbol,'reason_code':'FEATURE_WINDOW_MISSING_RETRY_NEXT_SESSION'});continue
        if any(r.get('company_action','NONE')!='NONE' for r in window):exclusions.append({'symbol':symbol,'reason_code':'SHADOW_ACTION_VIEW_REQUIRED'});continue
        try:
            dependencies,ref_time=_reference_window(window,ref,decision)
            features,_,_,counts=models.feature_rows(window,config,deadline,axis[i-config.lookback:i+1],decision_cutoff=decision)
            feature=next((r for r in features if r['date']==session),None)
            if feature is None:exclusions.append({'symbol':symbol,'reason_code':'FEATURE_UNAVAILABLE','counts':counts});continue
            available=max([aware(r['available_at']) for r in window]+([ref_time] if ref_time else []))
            if available>decision:fail('SHADOW_FUTURE_FEATURE')
            score=float(models.predict_values(model['parameters'],[feature['x']])[0])
            if not math.isfinite(score):fail('SHADOW_NONFINITE_PREDICTION')
            trace={'symbol':symbol,'date':session,'feature_values':feature['x'],'feature_order':config.factors,
                'feature_available_at':available.isoformat(),'decision_time':decision.isoformat(),
                'raw_rows':[{'date':r['date'],'sha256':digest(r),'available_at':r['available_at']} for r in window],
                'reference_dependencies':dependencies}
            evidence.append(trace);outputs.append({'symbol':symbol,'score':score,'feature_available_at':available.isoformat(),'feature_evidence_sha256':digest(trace)})
        except HTTPException as exc:
            code=exc.detail.get('code','FEATURE_BLOCKED') if isinstance(exc.detail,dict) else 'FEATURE_BLOCKED'
            if 'BUDGET' in code:raise
            exclusions.append({'symbol':symbol,'reason_code':code})
    value={'date':session,'fold_id':'FROZEN_SHADOW_MODEL','decision_time':decision.isoformat(),'synthetic':True,
        'rows':outputs,'exclusions':exclusions,'feature_evidence':evidence,'model_sha256':frozen['model_sha256'],
        'model_information_available_at':info.isoformat(),'refit_cutoff':info.isoformat(),'training_info_cutoff':info.isoformat(),
        'labels_used_for_inference':False,'refit_performed':False}
    return {**value,'batch_id':'shadow_prediction_'+digest(value)[:24]}


def advance_shadow(frozen,accepted_rows,accepted_batches,*,new_rows,session_date,server_decision_at,mode,previous=None):
    model,config,policy,account=_validate(frozen)
    if mode not in ('SYNTHETIC_SHADOW','BACKFILL'):fail('SHADOW_MODE_UNSUPPORTED')
    server=aware(server_decision_at);session=date.fromisoformat(session_date).isoformat()
    if session not in frozen['session_dates'] or session>server.astimezone(TZ).date().isoformat():fail('SHADOW_SESSION_NOT_AVAILABLE')
    cutoff=datetime.combine(date.fromisoformat(session),day_time.fromisoformat(policy.data_cutoff_time),TZ)
    decision=server if mode=='SYNTHETIC_SHADOW' else cutoff
    if mode=='SYNTHETIC_SHADOW' and session!=server.astimezone(TZ).date().isoformat():fail('SHADOW_USE_BACKFILL_FOR_HISTORICAL_SESSION')
    if server<cutoff or decision>=policy.valid_until:fail('SHADOW_DECISION_OUTSIDE_REGISTERED_WINDOW')
    identity=digest(frozen)
    if previous is None:
        if accepted_rows or accepted_batches:fail('SHADOW_INITIAL_PREFIX_MUST_BE_EMPTY')
        if account.as_of!=decision:fail('SHADOW_INITIAL_ACCOUNT_CLOCK_MISMATCH')
    else:
        if previous.get('state_sha256')!=digest({k:v for k,v in previous.items() if k!='state_sha256'}):fail('SHADOW_PREVIOUS_STATE_INTEGRITY')
        if previous['frozen_sha256']!=identity or previous['mode']!=mode:fail('SHADOW_PROTOCOL_CHANGED')
        if previous['accepted_rows']!=accepted_rows or previous['accepted_batches']!=accepted_batches:fail('SHADOW_ACCEPTED_PREFIX_CHANGED')
        if session<=previous['business_date'] or server<=aware(previous['actual_decision_at']):fail('SHADOW_NONMONOTONIC_SESSION_OR_SERVER_TIME')
        last=frozen['session_dates'].index(previous['business_date'])
        if frozen['session_dates'][last+1:last+2]!=[session]:fail('SHADOW_SKIPPED_SESSION_REQUIRES_EXPLICIT_MISSING_RUN')
    if not isinstance(new_rows,list) or len(accepted_rows)+len(new_rows)>min(20000,config.max_rows):fail('SHADOW_ROW_BUDGET')
    rows=copy.deepcopy(accepted_rows);seen={(r['symbol'],r['date']) for r in rows};deferred=[]
    for raw in new_rows:
        row=copy.deepcopy(raw);key=(row['symbol'],row['date'])
        if key in seen:fail('SHADOW_HISTORICAL_REVISION_OR_DUPLICATE')
        if row['symbol'] not in policy.allowed_symbols or row['date'] not in frozen['session_dates'] or row['date']>session:fail('SHADOW_ROW_OUTSIDE_FROZEN_UNIVERSE_OR_AXIS')
        available=aware(row['available_at'])
        if previous is not None and row['date']!=session or available>min(decision,cutoff):
            deferred.append({'symbol':row['symbol'],'date':row['date'],'row_sha256':digest(row),'reason':'LATE_OR_FUTURE_ARRIVAL_NO_RETROACTIVE_FILL','retry_policy':'RECOMPUTE_NEXT_SESSION_WITH_CAUSALLY_AVAILABLE_WINDOW'});continue
        if row.get('price_type','raw')!='raw':fail('SHADOW_RAW_PRICES_REQUIRED')
        seen.add(key);rows.append(row)
    rows.sort(key=lambda r:(r['date'],r['symbol']))
    deadline=time.monotonic()+min(config.max_seconds,120)
    _,_,_,_,calendar=_context(frozen['reference'],frozen['rules'],account.as_of)
    if not all(calendar(symbol,session) for symbol in policy.allowed_symbols):fail('SHADOW_SESSION_NOT_OPEN')
    batch=_forecast(frozen,rows,config,model,policy,session,decision,deadline)
    batches=copy.deepcopy(accepted_batches)+[batch]
    if len(batches)>60:fail('SHADOW_SESSION_BUDGET')
    common={k:frozen[k] for k in ('policy','account','reference','rules','action_version','flow_version','schedule_policy','exit_policy')}
    if previous is None:
        marks=[];index={(r['symbol'],r['date']):r for r in rows}
        for symbol in sorted(policy.allowed_symbols):
            row=index.get((symbol,session))
            if row is None:fail('SHADOW_INITIAL_MARK_MISSING')
            price=cents(str(row['close']))
            if price<=0:fail('SHADOW_INITIAL_MARK_INVALID')
            marks.append({'symbol':symbol,'quantity':0,'mark_cents':price})
        checkpoint={'checkpoint_type':'INITIAL','date':session,'as_of':decision.isoformat(),'ledger_event_count':1,
            'cash_cents':cents(account.cash_cny),'positions':marks,'receivable_cash_cents':0,'receivable_shares':{},
            'nav_cents':cents(account.cash_cny),'valuation_status':'CURRENT','flow_id':None,'external_flow_cents':0}
        event={'event_type':'INITIAL_CASH','date':session,'symbol':None,'quantity_delta':0,'cash_delta_cents':cents(account.cash_cny),
            'cash_delta_cny':money(cents(account.cash_cny)),'order_id':None,'fee_components_cents':{},'currency':'CNY','mode':'HISTORICAL_RESEARCH',
            'receivable_cash_delta_cents':0,'receivable_share_delta':{},'external_flow_cents':0}
        event['event_id']='shadow_event_'+digest({'protocol':frozen['protocol_sha256'],'sequence':0,'event':event})[:24]
        target=None
        if len(batch['rows'])==len(policy.allowed_symbols):
            target=build_target(batch,frozen['policy'],frozen['account'],rows,frozen['reference'],frozen['rules'],action_version=frozen['action_version'],flow_version=frozen['flow_version'])
        engine=None;report=None;evaluation=None;canonical=[event];order_map={};event_map={};checkpoints=[checkpoint];status='AWAIT_NEXT_SESSION'
    else:
        engine=simulate_walkforward_portfolio(batches=batches,rows=rows,end_date=session,**common,deadline=deadline)
        report=engine['report'];evaluation=evaluate_portfolio(report,flow_version=frozen['flow_version'])
        canonical,order_map,event_map=_canonical(report,frozen['protocol_sha256']);checkpoints=report['valuation_checkpoints'];target=None;status='COMPLETED'
        if canonical[:len(previous['canonical_ledger'])]!=previous['canonical_ledger']:fail('SHADOW_HISTORICAL_LEDGER_CHANGED')
        if checkpoints[:len(previous['valuation_checkpoints'])]!=previous['valuation_checkpoints']:fail('SHADOW_HISTORICAL_VALUATION_CHANGED')
    canonical_fills=[]
    if report is not None:
        for fill in report['fills']:
            fill=copy.deepcopy(fill);fill['order_id']=order_map[fill['order_id']]
            fill['ledger_event_id']=event_map[fill['ledger_event_id']]
            fill['fill_id']='shadow_fill_'+fill['ledger_event_id']
            canonical_fills.append(fill)
    if previous is not None and canonical_fills[:len(previous['canonical_fills'])]!=previous['canonical_fills']:fail('SHADOW_HISTORICAL_FILL_CHANGED')
    latest=checkpoints[-1];cash=sum(e['cash_delta_cents'] for e in canonical);quantities={s:0 for s in policy.allowed_symbols}
    for event in canonical:
        if event['symbol']:quantities[event['symbol']]+=event['quantity_delta']
    if cash!=latest['cash_cents'] or quantities!={p['symbol']:p['quantity'] for p in latest['positions']}:fail('SHADOW_RECONCILIATION_FAILED')
    state={'schema_version':VERSION,'status':status,'mode':mode,'synthetic':True,'effective_forward_days':0,'live_authorized':False,
        'strategy_version':frozen['strategy_version'],'frozen_sha256':identity,'business_date':session,'actual_decision_at':server.isoformat(),
        'decision_time':decision.isoformat(),'accepted_rows':rows,'accepted_batches':batches,'new_batch':batch,'deferred_rows':deferred,
        'initial_target':target,'report':report,'evaluation':evaluation,'canonical_ledger':canonical,'valuation_checkpoints':checkpoints,
        'canonical_fills':canonical_fills,'engine_to_shadow_order_ids':order_map,'engine_to_shadow_event_ids':event_map,
        'reconciliation':{'status':'EXACT','cash_cents':cash,'quantities':quantities,'latest_checkpoint':latest,'prior_prefix_unchanged':True,
            'initialization':'EXPLICIT_INITIAL_CASH_NO_SIMULATED_FILL' if previous is None else 'INDEPENDENT_PORTFOLIO_EVALUATOR'},
        'limitations':['SYNTHETIC_ENGINE_RULES_NOT_REAL_FORWARD_ACCEPTANCE','HISTORICAL_KERNEL_REPLAY_WITH_IMMUTABLE_ECONOMIC_PREFIX',
            'NO_RETROACTIVE_LATE_BARS','NO_CORPORATE_ACTIONS_CASHFLOWS_OR_ADJUSTED_MODELS_IN_THIS_ADAPTER']}
    state['state_sha256']=digest(state);return state
