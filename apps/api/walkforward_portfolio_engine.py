"""One continuous raw-price ledger for preregistered, label-free OOS forecasts."""
from __future__ import annotations
import copy
import time
from datetime import date,datetime,time as clock_time
from typing import Literal
from pydantic import Field,StrictInt
from .core import digest
from .portfolio_engine import (Strict,PortfolioPolicy,AccountSnapshot,ExitPolicy,RuleSet,
    build_target,simulate_target,aware,TZ,cents,money,fail,_context,_index_rows)
from .portfolio_actions import versions
from .portfolio_evaluation import evaluate_portfolio

VERSION='walkforward-portfolio-v1'
class SchedulePolicy(Strict):
    id:str=Field(min_length=1,max_length=100)
    version:StrictInt=Field(ge=1)
    rebalance_every_forecast_sessions:StrictInt=Field(default=1,ge=1,le=60)
    gap_policy:Literal['KEEP_PENDING']='KEEP_PENDING'
    cross_fold_policy:Literal['CARRY']='CARRY'
    receivable_policy:Literal['BLOCK_WHILE_RECEIVABLES']='BLOCK_WHILE_RECEIVABLES'
    stale_policy:Literal['BLOCK_REBALANCE']='BLOCK_REBALANCE'
    partial_universe_policy:Literal['BLOCK_DAY']='BLOCK_DAY'
    order_replace_policy:Literal['KEEP_IDENTICAL_CANCEL_CHANGED']='KEEP_IDENTICAL_CANCEL_CHANGED'


def construct_rebalance(batch,policy,account,rows,reference,rules,actions,flows,pending,fee_states,control_mode):
    """Internal: actual engine state only, never a caller-supplied account reset."""
    if control_mode=='CASH':return None
    signals=batch['rows'];symbols=[r['symbol'] for r in signals]
    if set(symbols)!=set(policy.allowed_symbols):fail('INCOMPLETE_FORECAST_UNIVERSE','缺预测日期保留旧挂单，不缩小预登记池')
    chosen=copy.deepcopy(batch);spec=policy.model_dump(mode='json')
    if control_mode=='EQUAL_WEIGHT':
        spec['top_n']=len(policy.allowed_symbols)
        for signal in chosen['rows']:signal['score']=0
    by_key={}
    for order in pending:
        key=(order['symbol'],order['side'])
        if key in by_key:fail('MULTIPLE_PENDING_REBALANCE_ORDERS','同证券方向存在多个待执行单，不能合并佣金身份')
        by_key[key]=order
    credits={key:fee_states[o['order_id']] for key,o in by_key.items()}
    # A paid minimum can be reused only when the exact old outstanding order survives.
    # Changed orders lose that credit and are re-estimated before committing any change.
    for _ in range(len(credits)+1):
        proposal=build_target(chosen,spec,account,rows,reference,rules,
            action_version=actions.model_dump(mode='json'),flow_version=flows.model_dump(mode='json'),
            _pending_fee_states=credits,_continuous_state=True)
        quantities={(o['symbol'],o['side']):o['quantity'] for o in proposal['orders']}
        invalid=[key for key in credits if quantities.get(key)!=by_key[key]['remaining_quantity']]
        if not invalid:return proposal
        for key in invalid:credits.pop(key)
    fail('REBALANCE_FEE_ESTIMATE_UNSTABLE','挂单费用估计未能稳定')


def _initial_cash_target(batch,policy,account,rows,reference,rules,actions,flows):
    """Real cash initialization; no substitute/fabricated model scores are generated."""
    decision=aware(batch['decision_time']);day=decision.astimezone(TZ).date().isoformat()
    _,parsed_rules,_,rule_for,calendar=_context(reference,rules,decision)
    index=_index_rows(rows,allow_actions=True);positions=[]
    for symbol in sorted(policy.allowed_symbols):
        if not calendar(symbol,day):fail('INITIAL_SESSION_CLOSED','初始登记日期不是完整共同股票池的会话')
        rule_for(symbol,day);row=index.get((symbol,day))
        if row is None or aware(row['available_at'])>decision:fail('INITIAL_MARK_UNAVAILABLE','初始估值缺少决策前可用原始价格')
        mark=cents(str(row['close']))
        if mark<=0:fail('INITIAL_MARK_UNAVAILABLE','初始价格必须为正')
        positions.append({'symbol':symbol,'current_quantity':0,'target_quantity':0,'locked_quantity':0,'reference_price_cny':money(mark)})
    result={'schema_version':'portfolio-cents-v2','status':'READY','mode':'HISTORICAL_RESEARCH',
        'strategy_version':policy.strategy_version,'decision_time':decision.isoformat(),'valid_until':policy.valid_until.isoformat(),
        'prediction_batch_id':batch['batch_id'],'input_hashes':{'prediction':digest(batch),'policy':digest(policy.model_dump(mode='json')),
        'account':digest(account.model_dump(mode='json')),'rows':digest(rows),'reference':digest(reference),'rules':digest(parsed_rules.model_dump(mode='json')),
        'actions':digest(actions.model_dump(mode='json')),'flows':digest(flows.model_dump(mode='json'))},
        'policy':policy.model_dump(mode='json'),'account':account.model_dump(mode='json'),'initial_nav_cny':account.cash_cny,
        'cash_target':'1','unallocated_cash':account.cash_cny,'estimated_fees_cny':'0.00','weights':{},'positions':positions,'orders':[],
        'constraints':{'initialization':'FLAT_CASH_ONLY','external_cashflows':flows.valuation_policy},
        'reason_codes':['EXPLICIT_CASH_INITIALIZATION_NOT_A_MODEL_FORECAST'],'excluded_symbols':[],
        'action_version':actions.model_dump(mode='json'),'flow_version':flows.model_dump(mode='json'),'action_coverage':'EXPLICIT_COMPLETE'}
    result['portfolio_id']='target_'+digest(result)[:24]
    return result


def simulate_walkforward_portfolio(batches,policy,account,rows,reference,rules,end_date,*,
        action_version,flow_version,schedule_policy,exit_policy,control_mode='CANDIDATE',deadline=None,execution_delay_sessions=0,observation_clock_overrides=None,_session_limit=60):
    """Consume label-free registered batches (including empty first-session placeholders).

    No folds are simulated separately: original order fees, actual lots, action record
    eligibility, cashflows and terminal exit clock all live in one simulate_target call.
    """
    if deadline is not None and time.monotonic()>deadline:fail('WALKFORWARD_PORTFOLIO_TIMEOUT','组合计算超过预登记资源时限')
    policy=PortfolioPolicy.model_validate(policy);account=AccountSnapshot.model_validate(account)
    schedule=SchedulePolicy.model_validate(schedule_policy);exit_spec=ExitPolicy.model_validate(exit_policy)
    if control_mode not in ('CANDIDATE','EQUAL_WEIGHT','CASH'):fail('INVALID_CONTROL_MODE','仅支持固定候选、等权和现金对照')
    if account.lots or cents(account.frozen_cash_cny) or cents(account.cash_cny)<=0:fail('WALKFORWARD_FLAT_ACCOUNT_REQUIRED','每个独立阶段必须从明确无冻结的正现金账户开始')
    actions,flows=versions(action_version,flow_version)
    if actions is None or flows.completeness!='COMPLETE' or flows.valuation_policy!='EXACT_SESSION_CLOSE':fail('WALKFORWARD_EXPLICIT_COVERAGE_REQUIRED','连续评价需要完整公司行为和精确资金流版本')
    if not isinstance(batches,list) or not batches:fail('FORECAST_SCHEDULE_LIMIT','缺少预登记会话批次')
    from .portfolio_engine import _validate_session_budget
    _validate_session_budget(_session_limit,len(batches),reference,observation_clock_overrides,{b.get('date') for b in batches if isinstance(b,dict)})
    batches=copy.deepcopy(batches);previous=None;identities=set();model_by_fold={}
    for batch in batches:
        if not isinstance(batch,dict):fail('INVALID_FORECAST_BATCH','预测批次格式无效')
        required=('batch_id','date','fold_id','decision_time','model_information_available_at','refit_cutoff','rows')
        if any(k not in batch for k in required):fail('INVALID_FORECAST_BATCH','预测批次缺少身份或信息时点')
        decision=aware(batch['decision_time']);day=decision.astimezone(TZ).date().isoformat()
        if decision<datetime.combine(date.fromisoformat(day),clock_time.fromisoformat(policy.data_cutoff_time),TZ):fail('FORECAST_BEFORE_SETTLEMENT_CUTOFF','收盘结算后再平衡不能使用结算之前的预测时点')
        if batch['date']!=day or previous is not None and day<=previous or day>str(end_date):fail('FORECAST_SCHEDULE_ORDER','预测日期必须严格递增且在模拟范围内')
        if batch['batch_id'] in identities:fail('DUPLICATE_FORECAST_BATCH','预测身份不能重复')
        identities.add(batch['batch_id']);previous=day
        if batch.get('synthetic') is not True:fail('SYNTHETIC_SCOPE_REQUIRED','连续组合仅允许明确合成研究预测')
        modelhash=batch.get('modelhash',batch.get('model_sha256'))
        if not isinstance(modelhash,str) or not modelhash:fail('FORECAST_MODEL_IDENTITY_MISSING','预测必须绑定冻结模型摘要')
        refit=aware(batch['refit_cutoff']);info_value=batch['model_information_available_at']
        unfitted=info_value is None and batch['rows']==[] and any(e.get('reason_code')=='NO_FITTED_TRAIN_VALIDATION_MODEL' for e in batch.get('exclusions',[]))
        if info_value is None and not unfitted:fail('FORECAST_MODEL_INFORMATION_MISSING','模型信息时点缺失，且不是明确未拟合的空预测批次')
        info=aware(info_value) if info_value is not None else None
        if (info is not None and info>refit) or refit>decision:fail('FORECAST_MODEL_FUTURE_INFORMATION','冻结模型不能包含决策之后的信息')
        signature=(modelhash,info.isoformat() if info else None,refit.isoformat())
        if batch['fold_id'] in model_by_fold and model_by_fold[batch['fold_id']]!=signature:fail('FOLD_MODEL_CHANGED','同一预登记折不能更换模型或信息截止')
        model_by_fold[batch['fold_id']]=signature
        symbols=[]
        if not isinstance(batch['rows'],list):fail('INVALID_FORECAST_BATCH','预测rows必须为列表')
        for row in batch['rows']:
            if not isinstance(row,dict) or 'symbol' not in row or 'feature_available_at' not in row:fail('FORECAST_FEATURE_IDENTITY_MISSING','预测缺少证券或特征可用时点')
            if aware(row['feature_available_at'])>decision:fail('FORECAST_FEATURE_FUTURE_INFORMATION','特征尚未在决策时可用')
            symbols.append(row['symbol'])
        if len(symbols)!=len(set(symbols)) or not set(symbols)<=set(policy.allowed_symbols):fail('FORECAST_UNIVERSE_MISMATCH','预测不能重复证券或超出共同股票池')
    if account.as_of!=aware(batches[0]['decision_time']):fail('ACCOUNT_ASOF_MISMATCH','初始现金账户必须绑定首个注册测试会话，即使该日无预测')
    if account.as_of>=policy.valid_until:fail('POLICY_VALIDITY','策略有效期必须晚于初始决策')
    _,_,_,_,calendar=_context(reference,rules,account.as_of)
    for batch in batches:
        if not all(calendar(s,batch['date']) for s in policy.allowed_symbols):fail('FORECAST_SESSION_CLOSED','注册预测日期不是共同池声明会话')
    target=_initial_cash_target(batches[0],policy,account,rows,reference,rules,actions,flows)
    report=simulate_target(target,rows,reference,rules,end_date,action_version=action_version,flow_version=flow_version,
        exit_policy=exit_spec.model_dump(mode='json'),rebalance_schedule={'batches':batches,'policy':schedule.model_dump(mode='json'),'control_mode':control_mode},execution_delay_sessions=execution_delay_sessions,observation_clock_overrides=observation_clock_overrides,_session_limit=_session_limit)
    if deadline is not None and time.monotonic()>deadline:fail('WALKFORWARD_PORTFOLIO_TIMEOUT','组合计算超过预登记资源时限')
    evaluation=evaluate_portfolio(report,flow_version=flow_version)
    boundaries=report['rebalance_events'];blocked=[b for b in boundaries if b['status']=='BLOCKED']
    return {'schema_version':VERSION,'status':'COMPLETED','research_conclusion':'INCONCLUSIVE','control_mode':control_mode,
        'report':report,'evaluation':evaluation,'boundaries':boundaries,
        'coverage':{'registered_forecast_sessions':len(batches),'complete_forecast_sessions':sum(set(r['symbol'] for r in b['rows'])==set(policy.allowed_symbols) for b in batches),
            'blocked_rebalances':len(blocked),'gap_sessions':sum(b['status']=='GAP_KEEP_PENDING' for b in boundaries),
            'labels_used_for_trading_schedule':False,'cross_fold_state':'CARRY','final_phase':'SEPARATE_EXPLICIT_ACCOUNT'},
        'input_hashes':{'batches':digest(batches),'policy':digest(policy.model_dump(mode='json')),'account':digest(account.model_dump(mode='json')),
            'schedule_policy':digest(schedule.model_dump(mode='json')),'exit_policy':digest(exit_spec.model_dump(mode='json')),
            'rows':digest(rows),'reference':digest(reference),'rules':digest(rules),'actions':digest(action_version),'flows':digest(flow_version),
            **({'execution_delay_sessions':execution_delay_sessions} if execution_delay_sessions else {})},
        'warnings':['SYNTHETIC_RESEARCH_ONLY','FORECASTS_ARE_LABEL_FREE','NO_PROFITABILITY_OR_FORWARD_VALIDATION_CLAIM','REBALANCE_BLOCKED_WHILE_RECEIVABLES']}
