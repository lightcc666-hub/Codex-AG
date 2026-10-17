"""Five preregistered matched-condition arms, retaining every failed simulation."""
from __future__ import annotations
import copy
import time
from fastapi import HTTPException
from .core import digest
from .portfolio_engine import (ExitPolicy,PortfolioPolicy,AccountSnapshot,build_target,
                               simulate_target,cents,fail)
from .portfolio_actions import versions

ARM_IDS=('candidate_none','candidate_max_holding','candidate_drawdown','universe_equal_weight_none','cash')
NONE={'id':'comparison-no-exit','version':1,'kind':'NONE'}

def _cash_target(target):
    """An explicit no-position control; retain marks/universe for the identical calendar."""
    value=copy.deepcopy(target);value.pop('portfolio_id')
    value['orders']=[];value['weights']={};value['cash_target']='1'
    value['unallocated_cash']=value['account']['cash_cny'];value['estimated_fees_cny']='0.00'
    value['reason_codes']=['REGISTERED_CASH_CONTROL_NO_ORDERS']
    for position in value['positions']:position.update(target_quantity=0)
    value['portfolio_id']='target_'+digest(value)[:24]
    return value

def compare_targets(target,batch,rows,reference,rules,end_date,exit_policies,*,action_version,flow_version,deadline=None,execution_delay_sessions=0,checkpoint=None,on_arm_progress=None):
    """Return exactly five ordered arm dictionaries. Deadline is an optional monotonic time."""
    policy=PortfolioPolicy.model_validate(target['policy']);account=AccountSnapshot.model_validate(target['account'])
    if account.lots or cents(account.frozen_cash_cny)!=0:fail('COMPARISON_FLAT_ACCOUNT_REQUIRED','对照必须使用相同无持仓、无冻结的现金账户')
    if target['input_hashes']['prediction']!=digest(batch):fail('COMPARISON_PREDICTION_MISMATCH','候选预测与固定目标不一致')
    symbols=[row.get('symbol') for row in batch.get('rows',[])]
    if len(symbols)!=len(set(symbols)) or set(symbols)!=set(policy.allowed_symbols):fail('COMPARISON_UNIVERSE_MISMATCH','全部预测必须恰好覆盖共同允许股票池，不得缩小对照池')
    actions,flows=versions(action_version,flow_version)
    if actions is None or flows.completeness!='COMPLETE' or flows.valuation_policy!='EXACT_SESSION_CLOSE':fail('COMPARISON_EXPLICIT_COVERAGE_REQUIRED','对照要求明确完整公司行为与精确资金流覆盖')
    policies=[ExitPolicy.model_validate(item) for item in exit_policies]
    if len(policies)!=2 or {item.kind for item in policies}!={'MAX_HOLDING_SESSIONS','UNIT_NAV_DRAWDOWN'} or len({item.id for item in policies})!=2:
        fail('COMPARISON_EXIT_SET','必须预登记恰好一个最长持有和一个回撤退出策略，且身份不同')
    by_kind={item.kind:item.model_dump(mode='json') for item in policies}
    if build_target(batch,policy,account,rows,reference,rules,action_version=action_version,flow_version=flow_version)!=target:
        fail('COMPARISON_TARGET_MISMATCH','共同固定输入无法重建原候选目标')
    equal_batch=copy.deepcopy(batch)
    for row in equal_batch['rows']:row['score']=0
    equal_policy=policy.model_dump(mode='json');equal_policy['top_n']=len(policy.allowed_symbols)
    equal_target=None;equal_failure=None
    try:
        equal_target=build_target(equal_batch,equal_policy,account,rows,reference,rules,action_version=action_version,flow_version=flow_version)
    except Exception as exc:
        equal_failure=exc
    if equal_target is not None and sorted(set(equal_target.get('excluded_symbols',[])))!=sorted(set(target.get('excluded_symbols',[]))):
        fail('COMPARISON_ELIGIBILITY_MISMATCH','候选和等权对照的决策时资格排除必须完全一致')
    definitions=[('candidate_none','CANDIDATE','NONE',NONE),
                 ('candidate_max_holding','EXIT_ABLATION','EXIT_POLICY_ONLY',by_kind['MAX_HOLDING_SESSIONS']),
                 ('candidate_drawdown','EXIT_ABLATION','EXIT_POLICY_ONLY',by_kind['UNIT_NAV_DRAWDOWN']),
                 ('universe_equal_weight_none','TRADABLE_CONTROL','IGNORE_RANKING_AND_TOP_N_FULL_COMMON_UNIVERSE',NONE),
                 ('cash','CASH_CONTROL','ZERO_HOLDINGS_NO_ORDERS_SAME_FLOWS',NONE)]
    arms=[]
    for identifier,role,changed,exit_spec in definitions:
        arm={'arm_id':identifier,'role':role,'changed_component':changed,'exit_policy':ExitPolicy.model_validate(exit_spec).model_dump(mode='json'),
             'target':None,'report':None,'status':'FAILED','error':None}
        if checkpoint is not None:checkpoint()
        if on_arm_progress is not None:on_arm_progress(identifier,None)
        try:
            if deadline is not None and time.monotonic()>deadline:fail('COMPARISON_RESOURCE_TIMEOUT','比较计算超过预登记资源时限，剩余分支保留为失败')
            if role=='TRADABLE_CONTROL' and equal_failure is not None:raise equal_failure
            chosen=copy.deepcopy(equal_target) if role=='TRADABLE_CONTROL' else _cash_target(target) if role=='CASH_CONTROL' else copy.deepcopy(target)
            arm['target']=chosen
            arm['report']=simulate_target(chosen,rows,reference,rules,end_date,action_version=action_version,flow_version=flow_version,exit_policy=exit_spec,**({'execution_delay_sessions':execution_delay_sessions} if execution_delay_sessions else {}))
            arm['status']='COMPLETED'
        except HTTPException as exc:
            detail=exc.detail if isinstance(exc.detail,dict) else {}
            arm['error']={'code':str(detail.get('code','COMPARISON_ARM_BLOCKED')),'message':str(detail.get('message','对照分支无法完成')),'http_status':exc.status_code}
        except (ValueError,KeyError,TypeError,ArithmeticError):
            arm['error']={'code':'COMPARISON_ARM_INVALID_INPUT','message':'对照分支输入或数值不满足固定契约','http_status':422}
        except Exception:
            arm['error']={'code':'COMPARISON_ARM_INTERNAL_FAILURE','message':'对照分支执行失败；保留失败分支，不输出内部异常内容','http_status':500}
        if on_arm_progress is not None:on_arm_progress(identifier,copy.deepcopy(arm))
        if checkpoint is not None:checkpoint()
        arms.append(arm)
    return arms
