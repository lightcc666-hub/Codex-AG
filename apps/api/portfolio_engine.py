"""Pure, bounded, synthetic daily-close portfolio research; no execution adapter."""
from __future__ import annotations
from datetime import date,datetime,time,timedelta
from decimal import Decimal,InvalidOperation,ROUND_HALF_UP,ROUND_FLOOR,ROUND_CEILING
from typing import Literal,Annotated
from zoneinfo import ZoneInfo
from fastapi import HTTPException
from pydantic import BaseModel,ConfigDict,Field,StrictInt,field_validator,model_validator,model_serializer
from .core import digest
from .reference_data import ReferenceImport
TZ=ZoneInfo('Asia/Shanghai')
VERSION='portfolio-cents-v1'
Qty=Annotated[StrictInt,Field(ge=0,le=100000000)]
def fail(code,message):raise HTTPException(422,{'code':code,'message':message})
def dec(value):
    if not isinstance(value,str) or len(value)>80:raise ValueError('数值必须为有界十进制字符串')
    try:n=Decimal(value)
    except InvalidOperation:raise ValueError('十进制格式无效')
    if not n.is_finite() or abs(n)>Decimal('1e12') or n.as_tuple().exponent < -12:raise ValueError('数值非有限、超限或精度超过12位')
    return n

def cents(value):
    n=dec(value)
    if n<0 or n*100!=(n*100).to_integral_value():raise ValueError('金额必须非负且精确到分')
    return int(n*100)
def money(n):return format(Decimal(n)/100,'.2f')
def rounded(n):return int(n.to_integral_value(rounding=ROUND_HALF_UP))
def aware(value):
    value=datetime.fromisoformat(value) if isinstance(value,str) else value
    if value.tzinfo is None or value.utcoffset() is None:raise ValueError('时间必须包含时区')
    return value
class Strict(BaseModel):model_config=ConfigDict(extra='forbid')
class PortfolioPolicy(Strict):
    id:str=Field(min_length=1,max_length=100)
    version:StrictInt=Field(ge=1)
    strategy_version:str=Field(min_length=1,max_length=100)
    top_n:StrictInt=Field(ge=1,le=100)
    allowed_symbols:list[str]=Field(min_length=1,max_length=100)
    max_weight:str
    cash_buffer:str
    max_participation:str
    slippage_bps:str
    valid_until:datetime
    session_close_time:str
    data_cutoff_time:str
    missing_policy:Literal['BLOCK']='BLOCK'
    weighting:Literal['EQUAL']='EQUAL'
    fill_model:Literal['NEXT_SESSION_DAILY_CLOSE_ESTIMATE']='NEXT_SESSION_DAILY_CLOSE_ESTIMATE'
    @field_validator('valid_until')
    @classmethod
    def zoned(cls,v):return aware(v)
    @field_validator('max_weight','cash_buffer','max_participation')
    @classmethod
    def ratio(cls,v):
        if not 0<=dec(v)<=1:raise ValueError('比例范围0至1')
        return v
    @field_validator('slippage_bps')
    @classmethod
    def slip(cls,v):
        if not 0<=dec(v)<=1000:raise ValueError('滑点范围0至1000bp')
        return v
    @model_validator(mode='after')
    def consistent(self):
        if len(set(self.allowed_symbols))!=len(self.allowed_symbols):raise ValueError('允许股票池不可重复')
        for value in (self.session_close_time,self.data_cutoff_time):
            if len(value)!=5 or time.fromisoformat(value).isoformat(timespec='minutes')!=value:raise ValueError('会话时间必须HH:MM')
        if self.data_cutoff_time<self.session_close_time or dec(self.max_weight)<=0 or dec(self.max_participation)<=0:raise ValueError('截止时间/权重/参与率无效')
        return self
class ExitPolicy(Strict):
    id:str=Field(min_length=1,max_length=100)
    version:StrictInt=Field(ge=1)
    kind:Literal['NONE','MAX_HOLDING_SESSIONS','UNIT_NAV_DRAWDOWN']
    max_holding_sessions:StrictInt|None=Field(default=None,ge=1,le=60)
    drawdown_threshold:str|None=None
    signal_time:Literal['SESSION_END_AFTER_FLOWS']='SESSION_END_AFTER_FLOWS'
    execution:Literal['NEXT_DECLARED_SESSION_DAILY_CLOSE']='NEXT_DECLARED_SESSION_DAILY_CLOSE'
    reentry:Literal['FORBIDDEN']='FORBIDDEN'
    @model_validator(mode='after')
    def consistent(self):
        if self.kind=='MAX_HOLDING_SESSIONS':
            if self.max_holding_sessions is None or self.drawdown_threshold is not None:raise ValueError('最长持有策略仅允许必填会话数量')
        elif self.kind=='UNIT_NAV_DRAWDOWN':
            if self.max_holding_sessions is not None or self.drawdown_threshold is None or not 0<dec(self.drawdown_threshold)<1:raise ValueError('回撤策略仅允许必填0至1之间的阈值')
        elif self.max_holding_sessions is not None or self.drawdown_threshold is not None:raise ValueError('NONE退出策略不能含阈值')
        return self

class AccountLot(Strict):
    lot_id:str=Field(min_length=1,max_length=100)
    symbol:str
    quantity:Qty
    sellable_quantity:Qty
    frozen_quantity:Qty
    acquired_date:date
    reference_cost_cny:str
    @field_validator('reference_cost_cny')
    @classmethod
    def cost(cls,v):cents(v);return v
    @model_validator(mode='after')
    def quantities(self):
        if self.sellable_quantity+self.frozen_quantity>self.quantity:raise ValueError('可卖与冻结超过总数量')
        return self
class AccountSnapshot(Strict):
    id:str=Field(min_length=1,max_length=100)
    version:StrictInt=Field(ge=1)
    as_of:datetime
    cash_cny:str
    frozen_cash_cny:str
    lots:list[AccountLot]=Field(default_factory=list,max_length=100)
    cashflows:list=Field(default_factory=list,max_length=0)
    mode:Literal['HISTORICAL_RESEARCH']='HISTORICAL_RESEARCH'
    @field_validator('as_of')
    @classmethod
    def zoned(cls,v):return aware(v)
    @model_validator(mode='after')
    def balance(self):
        if cents(self.frozen_cash_cny)>cents(self.cash_cny):raise ValueError('冻结资金超过现金')
        if len({r.lot_id for r in self.lots})!=len(self.lots):raise ValueError('重复持仓批次')
        return self
class ExecutionRule(Strict):
    rule_id:str=Field(min_length=1,max_length=100)
    symbols:list[str]=Field(min_length=1,max_length=100)
    board:Literal['MAINBOARD']
    effective_from:date
    effective_to:date
    available_at:datetime
    tplus_sessions:Literal[1]
    buy_lot_size:StrictInt=Field(ge=1,le=10000)
    sell_lot_size:StrictInt=Field(ge=1,le=10000)
    allow_odd_lot_full_exit:bool=Field(strict=True)
    tick_size:str
    commission_rate_buy:str
    commission_rate_sell:str
    min_commission_cny_buy:str
    min_commission_cny_sell:str
    stamp_rate_buy:str
    stamp_rate_sell:str
    transfer_rate_buy:str
    transfer_rate_sell:str
    account_agreement:str=Field(min_length=1,max_length=300)
    fee_rounding:Literal['HALF_UP_CENTS']='HALF_UP_CENTS'
    commission_granularity:Literal['CUMULATIVE_LOGICAL_ORDER']='CUMULATIVE_LOGICAL_ORDER'
    transfer_fee_treatment:Literal['separate','included_in_commission']='separate'
    @model_serializer(mode='wrap')
    def legacy_fee_serialization(self,handler):
        value=handler(self)
        if self.transfer_fee_treatment=='separate':value.pop('transfer_fee_treatment',None)
        return value
    @field_validator('available_at')
    @classmethod
    def zoned(cls,v):return aware(v)
    @model_validator(mode='after')
    def valid(self):
        if self.effective_to<=self.effective_from or len(set(self.symbols))!=len(self.symbols):raise ValueError('规则有效区间或证券重复')
        if cents(self.tick_size)<=0:raise ValueError('本研究价格tick须为正整数分')
        for side in ('buy','sell'):
            cents(getattr(self,'min_commission_cny_'+side))
            for prefix in ('commission_rate_','stamp_rate_','transfer_rate_'):
                if not 0<=dec(getattr(self,prefix+side))<=Decimal('.1'):raise ValueError('费率范围0至0.1')
        return self
class RuleSet(Strict):
    id:str=Field(min_length=1,max_length=100)
    version:StrictInt=Field(ge=1)
    provenance:Literal['SYNTHETIC_ASSUMPTION','USER_DECLARED_UNVERIFIED']
    rules:list[ExecutionRule]=Field(min_length=1,max_length=1000)
    @model_validator(mode='after')
    def unique(self):
        if len({r.rule_id for r in self.rules})!=len(self.rules):raise ValueError('重复规则ID')
        for i,a in enumerate(self.rules):
            for b in self.rules[i+1:]:
                if set(a.symbols)&set(b.symbols) and a.effective_from<b.effective_to and b.effective_from<a.effective_to:raise ValueError('规则日期范围重叠')
        return self
# API integration aliases retain one canonical schema.
Rules=RuleSet

def _parse(cls,value):return value if isinstance(value,cls) else cls.model_validate(value)
def _reference(reference):
    parsed=ReferenceImport.model_validate({k:reference[k] for k in ReferenceImport.model_fields if k in reference})
    return parsed.model_dump(mode='json')
def _context(reference,rules,decision):
    ref=_reference(reference);rules=_parse(RuleSet,rules)
    if not ref['synthetic'] or rules.provenance!='SYNTHETIC_ASSUMPTION':fail('RULE_AUTHORITY_UNVERIFIED','当前规则仅验收合成研究；未核验真实交易规则不得用于该模拟')
    instruments={r['exchange']+'.'+r['local_code']:r for r in ref['instruments']}
    calendars={(r['exchange'],r['date']):r for r in ref['calendar']}
    def rule_for(symbol,day):
        instrument=instruments.get(symbol)
        if not instrument or instrument['board']!='MAINBOARD':fail('RULE_COVERAGE_MISSING','证券或板块缺少明确覆盖')
        matching=[r for r in rules.rules if symbol in r.symbols and r.effective_from<=date.fromisoformat(day)<r.effective_to]
        if len(matching)!=1 or aware(matching[0].available_at)>decision:fail('RULE_COVERAGE_MISSING','日期规则缺失或规则在决策时不可知')
        return matching[0]
    def calendar(symbol,day):
        entry=calendars.get((symbol.split('.')[0],day))
        if not entry or aware(entry['available_at'])>decision:fail('CALENDAR_COVERAGE_MISSING','日历日期缺失或决策时未知')
        return entry['is_open']
    return ref,rules,instruments,rule_for,calendar

def _index_rows(rows,allow_actions=False):
    if len(rows)>20000:fail('RESOURCE_LIMIT','组合纯引擎最多20000条日线')
    result={}
    for row in rows:
        key=(row['symbol'],row['date'])
        if key in result:fail('AMBIGUOUS_DAILY_ROW','模拟输入须为已选定修订的唯一证券日期行')
        if isinstance(row.get('volume'),bool) or not isinstance(row.get('volume'),int) or row['volume']<0:fail('INVALID_QUANTITY','日线数量必须非负整数股')
        for field in ('open','high','low','close'):
            if cents(str(row[field]))<=0:fail('INVALID_PRICE','原始日线价格必须正且精确到分')
        if not Decimal(str(row['low']))<=min(Decimal(str(row['open'])),Decimal(str(row['close'])))<=max(Decimal(str(row['open'])),Decimal(str(row['close'])))<=Decimal(str(row['high'])):fail('INVALID_OHLC','日线高低价关系无效')
        if (row.get('company_action','NONE')!='NONE' and not allow_actions) or row.get('company_action','NONE')=='UNKNOWN' or row.get('price_type','raw')!='raw':fail('CORPORATE_ACTION_UNSUPPORTED','公司行为或非原始价格尚未支持，禁止模拟')
        aware(row['available_at']);result[key]=dict(row)
    return result

def _status(instrument,day,cutoff):
    if day<instrument['listed_at'] or instrument.get('delisted_at') and day>=instrument['delisted_at']:return 'NOT_LISTED'
    entries=[r for r in instrument['status_history'] if r['effective_from']<=day and(not r.get('effective_to') or day<r['effective_to'])]
    if len(entries)!=1 or aware(entries[0]['available_at'])>cutoff:fail('STATUS_COVERAGE_MISSING','证券状态缺失或时点不可用')
    return entries[0]['status']
def _dates(start,end):
    if (end-start).days>366 or end<start:fail('SESSION_LIMIT','研究区间须有序且不超过366自然日')
    return [(start+timedelta(days=i)).isoformat() for i in range((end-start).days+1)]
def _fee_state():return {'commission_accrual':Decimal(0),'minimum':0,'commission_paid':0}
def _fees(notional,rule,side,state):
    side=side.lower();accrual=state['commission_accrual']+Decimal(notional)*dec(getattr(rule,'commission_rate_'+side))
    minimum=max(state['minimum'],cents(getattr(rule,'min_commission_cny_'+side)))
    commission=max(minimum,rounded(accrual)) if notional else state['commission_paid']
    treatment=rule.transfer_fee_treatment
    if (state['commission_paid'] or 'transfer_fee_treatment' in state) and state.get('transfer_fee_treatment','separate')!=treatment:
        fail('FEE_TREATMENT_CHANGE_REQUIRES_NEW_ORDER','同一逻辑订单不能中途变更佣金归并合同；须明确新订单')
    transfer=rounded(Decimal(notional)*dec(getattr(rule,'transfer_rate_'+side)))
    next_state={'commission_accrual':accrual,'minimum':minimum,'commission_paid':commission}
    if notional or 'transfer_fee_treatment' in state:next_state['transfer_fee_treatment']=treatment
    if treatment=='included_in_commission':
        assessed=state.get('bundled_transfer_assessed',0)+transfer
        if commission<assessed:fail('FEE_BUNDLED_COMMISSION_TOO_SMALL','累计佣金不足以覆盖合同声明已包含的累计过户费')
        next_state.update(bundled_transfer_assessed=assessed)
    fees={'commission':commission-state['commission_paid'],'stamp':rounded(Decimal(notional)*dec(getattr(rule,'stamp_rate_'+side))),'transfer':0 if treatment=='included_in_commission' else transfer}
    return fees,next_state
def _fee_total(notional,rule,side,state=None):return sum(_fees(notional,rule,side,state or _fee_state())[0].values())
def _max_lots(limit,lot,predicate):
    lo,hi=0,limit//lot
    while lo<hi:
        mid=(lo+hi+1)//2
        if predicate(mid*lot):lo=mid
        else:hi=mid-1
    return lo*lot

def build_target(batch,policy,account,rows,reference,rules,*,action_version=None,flow_version=None,_pending_fee_states=None,_continuous_state=False):
    from .portfolio_actions import versions,validate_versions,validate_markers
    actions,flows=versions(action_version,flow_version)
    policy=_parse(PortfolioPolicy,policy);account=_parse(AccountSnapshot,account)
    decision=aware(batch['decision_time']);day=decision.astimezone(TZ).date()
    if account.as_of!=decision:fail('ACCOUNT_ASOF_MISMATCH','账户快照时点必须与预测决策时点完全一致')
    if policy.valid_until<=decision or (policy.valid_until-decision).days>90:fail('POLICY_VALIDITY','策略有效期必须在决策之后且最多90日')
    if not batch.get('synthetic'):fail('SYNTHETIC_SCOPE_REQUIRED','该模拟只接受明确合成预测')
    ref,rules,instruments,rule_for,calendar=_context(reference,rules,decision);index=_index_rows(rows,allow_actions=actions is not None)
    signals=batch.get('rows',[])
    if not signals or len(signals)>100:fail('PREDICTIONS_MISSING','预测为空或超过100项')
    if len({r['symbol'] for r in signals})!=len(signals):fail('DUPLICATE_PREDICTION','每个证券只允许一个决策预测')
    scores={}
    for row in signals:
        if isinstance(row.get('score'),bool):fail('INVALID_SCORE','预测分数不能为布尔值')
        try:score=Decimal(str(row['score']))
        except (InvalidOperation,KeyError):fail('INVALID_SCORE','预测分数缺失')
        if not score.is_finite():fail('INVALID_SCORE','预测分数必须有限')
        scores[row['symbol']]=score
    permitted=set(scores)&set(policy.allowed_symbols)
    if not permitted:fail('ALL_CANDIDATES_FILTERED','预测均不在已登记允许股票池')
    universe=permitted|{lot.symbol for lot in account.lots}
    if len(universe)>100:fail('RESOURCE_LIMIT','组合最多100个证券')
    if actions is not None:
        validate_markers(rows,actions)
        if not _continuous_state:validate_versions(actions,flows,start=day,end=policy.valid_until.astimezone(TZ).date(),symbols=universe,instruments=instruments,calendar=calendar,decision=decision,policy=policy)
    quotes={};first_session={};selected_rules={};excluded=sorted(set(scores)-permitted)
    for symbol in sorted(universe):
        rule_for(symbol,day.isoformat())
        if not calendar(symbol,day.isoformat()):fail('DECISION_SESSION_CLOSED','预测决策日不是该证券的已声明开市日')
        future=[d for d in _dates(day+timedelta(days=1),policy.valid_until.astimezone(TZ).date()) if calendar(symbol,d)]
        if not future:fail('NO_EXECUTION_SESSION','有效期内没有已声明开市日')
        first_session[symbol]=future[0];selected_rules[symbol]=rule_for(symbol,future[0])
        candidates=[r for (s,d),r in index.items() if s==symbol and d<=day.isoformat() and aware(r['available_at'])<=decision]
        if not candidates:fail('REFERENCE_PRICE_MISSING','决策时点缺少可用参考价格')
        quote=max(candidates,key=lambda r:(r['date'],aware(r['available_at'])))
        if quote['date']!=day.isoformat():fail('STALE_REFERENCE_PRICE','决策参考价格不是当前明确会话日期')
        quotes[symbol]=cents(str(quote['close']))
        if quotes[symbol]%cents(selected_rules[symbol].tick_size):fail('PRICE_TICK_MISMATCH','参考价格不符合明确规则最小价格单位')
        if _status(instruments[symbol],day.isoformat(),decision)!='TRADING' or quote.get('trade_status','TRADING')!='TRADING':excluded.append(symbol)
    candidates=sorted((s for s in permitted if s not in excluded),key=lambda s:(-scores[s],s))[:policy.top_n]
    if not candidates:fail('ALL_CANDIDATES_FILTERED','没有合格候选，未随机选股')
    cash=cents(account.cash_cny);frozen=cents(account.frozen_cash_cny);current={s:0 for s in universe};sellable={s:0 for s in universe}
    for lot in account.lots:
        if lot.acquired_date>day:fail('INVALID_LOT_TIME','持仓取得日不能在决策之后')
        if not calendar(lot.symbol,lot.acquired_date.isoformat()):fail('INVALID_LOT_TIME','持仓取得日不是已声明开市日')
        if lot.acquired_date==day and lot.sellable_quantity and not _continuous_state:fail('TPLUS_ONE_VIOLATION','当日买入不得声明可卖')
        current[lot.symbol]+=lot.quantity;sellable[lot.symbol]+=lot.sellable_quantity
    nav=cash+sum(current[s]*quotes[s] for s in universe)
    if nav<=0:fail('EMPTY_ACCOUNT','账户净资产必须大于零')
    if nav>100000000000000:fail('ACCOUNT_VALUE_LIMIT','研究账户净资产不得超过一万亿元')
    cap=int(Decimal(nav)*dec(policy.max_weight));weight=min(dec(policy.max_weight),(1-dec(policy.cash_buffer))/len(candidates))
    desired={};reasons=[]
    for symbol in sorted(universe):
        locked=current[symbol]-sellable[symbol]
        if locked*quotes[symbol]>cap:fail('LOCKED_CONCENTRATION_INFEASIBLE','不可卖持仓已超过单股上限，不能伪造可达目标')
        raw=int(Decimal(nav)*weight/quotes[symbol]) if symbol in candidates else 0
        requested=max(locked,raw)
        rule=selected_rules[symbol]
        if requested>=current[symbol]:desired[symbol]=current[symbol]+((requested-current[symbol])//rule.buy_lot_size)*rule.buy_lot_size
        else:
            delta=min(current[symbol]-requested,sellable[symbol]);delta=(delta//rule.sell_lot_size)*rule.sell_lot_size
            if requested==0 and rule.allow_odd_lot_full_exit and sellable[symbol]==current[symbol]:delta=current[symbol]
            desired[symbol]=current[symbol]-delta
        if desired[symbol]*quotes[symbol]>cap:fail('LOT_CONCENTRATION_INFEASIBLE','申报单位与锁定约束使单股上限不可达')
    orders=[];available=cash-frozen;estimated_fees=0
    for side in ('SELL','BUY'):
        for symbol in sorted(universe):
            delta=desired[symbol]-current[symbol]
            qty=max(0,delta if side=='BUY' else -delta)
            if not qty:continue
            rule=selected_rules[symbol];price=quotes[symbol]
            fee_state=(_pending_fee_states or {}).get((symbol,side))
            if side=='BUY':
                allowed=_max_lots(qty,rule.buy_lot_size,lambda q:q*price+_fee_total(q*price,rule,side,fee_state)<=available-max(0,int(Decimal(nav)*dec(policy.cash_buffer))-frozen))
                if allowed<qty:reasons.append('CASH_AND_FEES_LIMITED')
                qty=allowed;desired[symbol]=current[symbol]+qty
            if not qty:continue
            fee=_fee_total(qty*price,rule,side,fee_state);estimated_fees+=fee
            available+=qty*price-fee if side=='SELL' else -qty*price-fee
            if available<0:fail('INSUFFICIENT_CASH_FOR_FEES','卖出或买入费用导致现金不足')
            orders.append({'symbol':symbol,'side':side,'quantity':qty,'reference_price_cny':money(price),'estimated_fee_cny':money(fee),'earliest_session':first_session[symbol],'rule_id':rule.rule_id})
    final_cash=available+frozen
    if final_cash<int(Decimal(nav)*dec(policy.cash_buffer)):fail('CASH_BUFFER_INFEASIBLE','锁定持仓与费用使保留现金目标不可达')
    if any(Decimal(desired[s]*quotes[s])>dec(policy.max_weight)*Decimal(nav-estimated_fees) for s in universe):fail('AFTER_COST_CONCENTRATION_INFEASIBLE','费用后单股集中度超过上限，拒绝不可行目标')
    if not orders:reasons.append('NO_EXECUTABLE_LOTS')
    reasons+=['INTEGER_LOT_ROUNDING','UNALLOCATED_CASH_RETAINED','RISK_ESTIMATE_NOT_USED_EQUAL_WEIGHT','DAILY_CLOSE_CAPACITY_ESTIMATE','SYNTHETIC_RULES_NOT_EXCHANGE_CERTIFICATION']
    result={'schema_version':VERSION,'status':'READY','mode':'HISTORICAL_RESEARCH','strategy_version':policy.strategy_version,'decision_time':decision.isoformat(),'valid_until':policy.valid_until.isoformat(),'prediction_batch_id':batch.get('batch_id'),'input_hashes':{'prediction':digest(batch),'policy':digest(policy.model_dump(mode='json')),'account':digest(account.model_dump(mode='json')),'rows':digest(rows),'reference':digest(reference),'rules':digest(rules.model_dump(mode='json'))},'policy':policy.model_dump(mode='json'),'account':account.model_dump(mode='json'),'initial_nav_cny':money(nav),'cash_target':str(Decimal(final_cash)/Decimal(nav)),'unallocated_cash':money(final_cash),'estimated_fees_cny':money(estimated_fees),'weights':{s:str(Decimal(desired[s]*quotes[s])/Decimal(nav)) for s in sorted(universe) if desired[s]},'positions':[{'symbol':s,'current_quantity':current[s],'target_quantity':desired[s],'locked_quantity':current[s]-sellable[s],'reference_price_cny':money(quotes[s])} for s in sorted(universe)],'orders':orders,'constraints':{'max_weight':policy.max_weight,'cash_buffer':policy.cash_buffer,'risk_estimate':'NOT_USED_EQUAL_WEIGHT','external_cashflows':'UNSUPPORTED_REJECTED'},'reason_codes':sorted(set(reasons)),'excluded_symbols':excluded}
    if actions is not None:
        result.update(schema_version='portfolio-cents-v2',action_version=actions.model_dump(mode='json'),flow_version=flows.model_dump(mode='json'),action_coverage='EXPLICIT_COMPLETE',action_source_warnings=validate_markers(rows,actions))
        result['input_hashes'].update(actions=digest(result['action_version']),flows=digest(result['flow_version']))
        result['constraints']['external_cashflows']=flows.valuation_policy
    identifier='target_'+digest(result)[:24];result['portfolio_id']=identifier
    for i,order in enumerate(result['orders']):order['order_id']=identifier+f'_order_{i+1}'
    return result

def _validate_session_budget(limit,count,reference,clocks,expected):
    if type(limit) is not int or limit not in (60,120):fail('SESSION_LIMIT','会话预算无效')
    if count>limit:fail('SESSION_LIMIT','超过明确开市会话预算')
    if limit==120 and (reference.get('synthetic') is not True or not isinstance(clocks,dict) or set(clocks)!=set(expected)):
        fail('SYNTHETIC_SESSION_SCOPE_REQUIRED','扩展预算仅用于完整观察时钟的合成连续运行')


def simulate_target(target,rows,reference,rules,end_date,*,action_version=None,flow_version=None,exit_policy=None,rebalance_schedule=None,execution_delay_sessions=0,observation_clock_overrides=None,_session_limit=60):
    """Replay with default 60 sessions; explicit synthetic clock-bound budget may be 120."""
    import copy
    if type(execution_delay_sessions) is not int or not 0<=execution_delay_sessions<=10:
        fail('INVALID_EXECUTION_DELAY','压力执行延迟必须为0至10个明确会话')
    from .portfolio_actions import versions,validate_versions,ActionState,validate_markers
    actions,flows=versions(action_version,flow_version)
    exit_spec=_parse(ExitPolicy,exit_policy) if exit_policy is not None else None
    if exit_spec and (actions is None or flows.completeness!='COMPLETE' or flows.valuation_policy!='EXACT_SESSION_CLOSE'):
        fail('EXIT_EXPLICIT_COVERAGE_REQUIRED','退出对照须明确完整公司行为与精确资金流覆盖')
    if (target.get('action_version') is None)!=(actions is None):fail('ACTION_VERSION_REQUIRED','目标公司行为版本绑定不可省略或增补')
    if actions is not None and (actions.model_dump(mode='json')!=target['action_version'] or flows.model_dump(mode='json')!=target['flow_version']):fail('ACTION_VERSION_MISMATCH','目标公司行为或资金流版本不一致')
    base_target=copy.deepcopy(target);identifier=base_target.pop('portfolio_id',None)
    for i,order in enumerate(base_target.get('orders',[])):
        if order.pop('order_id',None)!=str(identifier)+f'_order_{i+1}':fail('TARGET_IDENTITY_MISMATCH','目标订单身份不一致')
    if identifier!='target_'+digest(base_target)[:24]:fail('TARGET_IDENTITY_MISMATCH','目标组合内容摘要不一致')
    policy=_parse(PortfolioPolicy,target['policy']);account=_parse(AccountSnapshot,target['account'])
    if digest(policy.model_dump(mode='json'))!=target['input_hashes']['policy'] or digest(account.model_dump(mode='json'))!=target['input_hashes']['account']:fail('TARGET_INPUT_MISMATCH','目标策略或账户快照摘要不一致')
    decision=aware(target['decision_time']);start=decision.astimezone(TZ).date();end=date.fromisoformat(str(end_date))
    ref,rules,instruments,rule_for,calendar=_context(reference,rules,decision)
    if digest(reference)!=target['input_hashes']['reference'] or digest(rules.model_dump(mode='json'))!=target['input_hashes']['rules'] or digest(rows)!=target['input_hashes']['rows']:fail('TARGET_INPUT_MISMATCH','模拟输入与目标固定身份不一致')
    if end<=start:fail('INVALID_SIMULATION_END','模拟截止日期必须晚于决策日')
    index=_index_rows(rows,allow_actions=actions is not None);symbols=sorted({r['symbol'] for r in target['positions']})
    if actions is not None:validate_versions(actions,flows,start=start,end=end,symbols=symbols,instruments=instruments,calendar=calendar,decision=decision,policy=policy)
    days=_dates(start+timedelta(days=1),end)
    sessions=[d for d in days if any(calendar(s,d) for s in symbols)]
    observation_clocks={} if observation_clock_overrides is None else observation_clock_overrides
    if not isinstance(observation_clocks,dict) or set(observation_clocks)-set(sessions+[start.isoformat()]):
        fail('INVALID_OBSERVATION_CLOCKS','观察时钟必须属于声明会话')
    if start.isoformat() in observation_clocks and observation_clocks[start.isoformat()] is None:
        fail('INVALID_OBSERVATION_CLOCKS','初始账户必须来自实际已知决策')
    for day,clock in observation_clocks.items():
        if clock is not None and aware(clock)<datetime.combine(date.fromisoformat(day),time.fromisoformat(policy.data_cutoff_time),TZ):
            fail('INVALID_OBSERVATION_CLOCKS','实际观察时间不能早于会话截止')
        if clock is None and any(r['date']==day for r in rows):
            fail('MISSING_OBSERVATION_HAS_QUOTES','缺失观察会话不可包含补录成交行情')
    _validate_session_budget(_session_limit,len(sessions),reference,observation_clock_overrides,set(sessions+[start.isoformat()]))
    def apply_delay(order):
        if execution_delay_sessions:
            eligible=[d for d in sessions if d>=order['earliest_session'] and calendar(order['symbol'],d)]
            order['execution_delay_sessions']=execution_delay_sessions
            order['execution_eligible_session']=eligible[execution_delay_sessions] if len(eligible)>execution_delay_sessions else None
        return order
    orders=[apply_delay(o) for o in copy.deepcopy(target['orders'])];fee_states={o['order_id']:_fee_state() for o in orders}
    for order in orders:order.update(filled_quantity=0,remaining_quantity=order['quantity'],status='PENDING',fee_cny='0.00',blocks=[])
    lots=[]
    for lot in account.lots:
        lots.append({**lot.model_dump(mode='json'),'remaining':lot.quantity,'initial':True,'permanent_lock':lot.quantity-lot.sellable_quantity if lot.acquired_date<start else lot.frozen_quantity})
    events=[];fills=[];navpoints=[];marks={p['symbol']:cents(p['reference_price_cny']) for p in target['positions']};cash=cents(account.cash_cny);frozen=cents(account.frozen_cash_cny)
    def emit(kind,day,symbol=None,quantity=0,cash_delta=0,order_id=None,fees=None,**extra):
        event={'event_type':kind,'date':day,'symbol':symbol,'quantity_delta':quantity,'cash_delta_cents':cash_delta,'cash_delta_cny':money(cash_delta),'order_id':order_id,'fee_components_cents':fees or {},'currency':'CNY','mode':'HISTORICAL_RESEARCH'}
        event.update(receivable_cash_delta_cents=0,receivable_share_delta={},external_flow_cents=0)
        event.update(extra)
        event['event_id']='pe_'+digest({'target':target['portfolio_id'],'sequence':len(events),**event})[:24]
        events.append(event);return event
    emit('INITIAL_CASH',start.isoformat(),cash_delta=cash)
    for lot in lots:emit('INITIAL_POSITION',start.isoformat(),lot['symbol'],lot['remaining'])
    def quantities():
        answer={s:0 for s in symbols}
        for lot in lots:answer[lot['symbol']]+=lot['remaining']
        return answer
    def available(symbol,day):
        total=0
        for lot in lots:
            if lot['symbol']!=symbol:continue
            if lot.get('sellable_from'):
                if day>=lot['sellable_from'] and calendar(symbol,day):total+=max(0,lot['remaining']-lot['permanent_lock'])
                continue
            if lot['acquired_date']>=day:continue
            # Exactly one or more explicitly open sessions after acquisition, not calendar midnight.
            if not any(calendar(symbol,d) for d in _dates(date.fromisoformat(lot['acquired_date'])+timedelta(days=1),date.fromisoformat(day))):continue
            total+=max(0,lot['remaining']-lot['permanent_lock'])
        return total
    def assert_replay():
        replaycash=sum(e['cash_delta_cents'] for e in events);replayqty={s:0 for s in symbols}
        for event in events:
            if event['symbol']:replayqty[event['symbol']]+=event['quantity_delta']
        if replaycash!=cash or replayqty!=quantities() or cash<0 or any(q<0 for q in replayqty.values()):fail('LEDGER_INVARIANT','事件重放与账户状态不一致或发生负余额')
    action_state=ActionState(actions,lots,orders,emit,symbols) if actions is not None else None
    checkpoints=[]
    def checkpoint(kind,day,at,stale=(),flow_id=None,external=0):
        qty=quantities();rec_cash=action_state.cash() if action_state else 0;rec_shares=action_state.shares() if action_state else {}
        nav=cash+sum(qty[s]*marks[s] for s in symbols)+rec_cash+sum(q*marks[s] for s,q in rec_shares.items())
        value={'checkpoint_type':kind,'date':day,'as_of':at.isoformat(),'ledger_event_count':len(events),'cash_cents':cash,'positions':[{'symbol':s,'quantity':qty[s],'mark_cents':marks[s]} for s in symbols],'receivable_cash_cents':rec_cash,'receivable_shares':rec_shares,'nav_cents':nav,'valuation_status':'STALE' if any(qty[s] or rec_shares.get(s,0) for s in stale) else 'CURRENT','flow_id':flow_id,'external_flow_cents':external}
        checkpoints.append(value);return value
    checkpoint('INITIAL',start.isoformat(),decision)
    if action_state:action_state.record(start.isoformat())
    total_fees=0;initial_nav=cents(target['initial_nav_cny']);peak=Decimal(initial_nav);previous=Decimal(initial_nav);max_drawdown=Decimal(0)
    exit_signals=[];exit_trigger=None;first_buy_session=None;exit_units=Decimal(initial_nav);exit_peak=Decimal(1);exit_strict=True
    def exit_observation(day,cutoff,before_flow,end_checkpoint,session_index):
        nonlocal exit_units,exit_peak,exit_strict,exit_trigger
        if exit_spec is None or exit_spec.kind=='NONE':return
        if before_flow['valuation_status']!='CURRENT':exit_strict=False
        pre_nav=Decimal(before_flow['nav_cents'])
        if exit_units<=0 or pre_nav<=0:exit_strict=False
        unit=pre_nav/exit_units if exit_units>0 else None
        daily_flows=sum(e['external_flow_cents'] for e in events if e['date']==day)
        if daily_flows:
            if unit is None or unit<=0 or not exit_strict:exit_strict=False
            else:exit_units+=Decimal(daily_flows)/unit
        if exit_trigger:return
        clock=observation_clocks.get(day,cutoff.isoformat())
        if clock is None:
            exit_signals.append({'date':day,'trigger_time':None,'status':'BLOCKED','reason_code':'MISSING_OBSERVATION_NO_NEW_EXIT_DECISION','policy_kind':exit_spec.kind,'positions':[]})
            return
        observation={'date':day,'trigger_time':clock,'policy_kind':exit_spec.kind,
                     'valuation_status':before_flow['valuation_status'],'strict_signal_eligible':exit_strict,
                     'unit_nav':str(unit) if unit is not None and exit_strict else None,
                     'first_buy_session':first_buy_session,'positions':[]}
        if exit_spec.kind=='UNIT_NAV_DRAWDOWN':
            if not exit_strict:
                observation.update(status='BLOCKED',reason_code='BLOCKED_MISSING_VALUATION_OR_UNIT_BASE')
                exit_signals.append(observation);return
            exit_peak=max(exit_peak,unit);drawdown=1-unit/exit_peak
            observation.update(peak_unit_nav=str(exit_peak),drawdown=str(drawdown))
            triggered=drawdown>=dec(exit_spec.drawdown_threshold) and first_buy_session is not None
        else:
            held=session_index-first_buy_session+1 if first_buy_session is not None else 0
            observation['holding_sessions']=held;triggered=held>=exit_spec.max_holding_sessions
        observation['status']='TRIGGERED' if triggered else 'OBSERVED'
        if triggered:
            observation['reason_code']=exit_spec.kind
            observation['exit_id']='exit_'+digest({'target':target['portfolio_id'],'policy':exit_spec.model_dump(mode='json'),'date':day})[:24]
            for symbol,quantity in quantities().items():
                eligible=available(symbol,day)
                future=[d for d in ([d for d in _dates(start,policy.valid_until.astimezone(TZ).date()) if d>day] if observation_clock_overrides is not None else sessions[session_index+1:]) if calendar(symbol,d)]
                observation['positions'].append({'symbol':symbol,'reference_price_cny':money(marks[symbol]),'desired_qty':quantity,'eligible_qty':eligible,'blocked_qty':quantity-eligible,'blocking_reason':'TPLUS_OR_LOCKED' if quantity>eligible else None,'earliest_session':future[0] if future else None})
            for order in orders:
                if order['remaining_quantity'] and not order['status'].startswith('CANCELLED'):
                    order.update(cancelled_quantity=order['remaining_quantity'],remaining_quantity=0,status='CANCELLED_EXIT' if order['side']=='BUY' else 'CANCELLED_SUPERSEDED_EXIT')
                    order['blocks'].append({'date':day,'reason_code':'TERMINAL_EXIT_NO_REENTRY'})
            exit_trigger=observation
        exit_signals.append(observation)
    def refresh_exit_orders(day):
        if not exit_trigger:return
        for symbol,quantity in quantities().items():
            gate=next(p['earliest_session'] for p in exit_trigger['positions'] if p['symbol']==symbol)
            if gate is None or day<gate:continue
            pending=[o for o in orders if o.get('exit_intent_id')==exit_trigger['exit_id']+':'+symbol and o['remaining_quantity'] and not o['status'].startswith('CANCELLED')]
            outstanding=sum(o['remaining_quantity'] for o in pending)
            if outstanding>quantity:fail('EXIT_PENDING_QUANTITY_INVARIANT','退出挂单超过实际剩余股份')
            additional=quantity-outstanding
            if additional<=0:continue
            if pending:
                pending[0]['quantity']+=additional;pending[0]['remaining_quantity']+=additional
            else:
                identifier=exit_trigger['exit_id']+':'+symbol+':'+str(len(orders))
                orders.append({'order_id':identifier,'symbol':symbol,'side':'SELL','quantity':additional,'remaining_quantity':additional,'filled_quantity':0,'status':'PENDING','fee_cny':'0.00','blocks':[],
                               'earliest_session':day,'reference_price_cny':money(marks[symbol]),'estimated_fee_cny':None,'rule_id':rule_for(symbol,day).rule_id,'exit_intent_id':exit_trigger['exit_id']+':'+symbol})
                apply_delay(orders[-1])
                fee_states[identifier]=_fee_state()
    rebalance_events=[]
    schedule_by_day={b['date']:b for b in rebalance_schedule['batches']} if rebalance_schedule else {}
    forecast_indices={b['date']:i for i,b in enumerate(rebalance_schedule['batches'])} if rebalance_schedule else {}
    def rebalance(day,stale=()):
        if rebalance_schedule is None:return
        from .walkforward_portfolio_engine import construct_rebalance
        batch=schedule_by_day.get(day)
        record={'date':day,'status':'GAP_KEEP_PENDING','fold_id':batch.get('fold_id') if batch else None,
                'batch_id':batch.get('batch_id') if batch else None,'cash_cents':cash,'quantities':quantities(),
                'ledger_event_count':len(events),'retained_order_ids':[],'cancelled_order_ids':[],'new_order_ids':[]}
        rebalance_events.append(record)
        if observation_clocks.get(day,'OBSERVED') is None:
            record.update(status='BLOCKED',reason_code='MISSING_OBSERVATION_NO_NEW_DECISION');return
        if batch is None:return
        if forecast_indices[day]%rebalance_schedule['policy']['rebalance_every_forecast_sessions']:
            record['status']='INTERVAL_KEEP_PENDING';return
        if exit_trigger:
            record.update(status='BLOCKED',reason_code='TERMINAL_EXIT_NO_REENTRY');return
        if any(quantities()[s] or (action_state and action_state.shares().get(s,0)) for s in stale):
            record.update(status='BLOCKED',reason_code='STALE_HOLDING_VALUATION');return
        if action_state and (action_state.cash() or any(action_state.shares().values())):
            record.update(status='BLOCKED',reason_code='BLOCK_WHILE_RECEIVABLES');return
        runtime_lots=[]
        for lot in lots:
            if not lot['remaining']:continue
            can_sell=0
            if lot.get('sellable_from'):
                if day>=lot['sellable_from'] and calendar(lot['symbol'],day):can_sell=lot['remaining']-lot['permanent_lock']
            elif lot['acquired_date']<day and any(calendar(lot['symbol'],d) for d in _dates(date.fromisoformat(lot['acquired_date'])+timedelta(days=1),date.fromisoformat(day))):
                can_sell=lot['remaining']-lot['permanent_lock']
            runtime_lots.append({'lot_id':'runtime_'+digest(lot['lot_id'])[:24],'symbol':lot['symbol'],'quantity':lot['remaining'],
                'sellable_quantity':max(0,can_sell),'frozen_quantity':min(lot['remaining'],lot.get('frozen_quantity',0)),
                'acquired_date':lot['acquired_date'],'reference_cost_cny':lot['reference_cost_cny']})
        runtime_account={'id':'continuous_'+digest({'initial':account.id,'batch':batch['batch_id']})[:24],
            'version':1,'as_of':batch['decision_time'],'cash_cny':money(cash),'frozen_cash_cny':money(frozen),'lots':runtime_lots}
        pending=[o for o in orders if o['remaining_quantity'] and not o['status'].startswith('CANCELLED') and o['status']!='EXPIRED']
        try:
            proposal=construct_rebalance(batch,policy,runtime_account,rows,reference,rules,actions,flows,pending,fee_states,rebalance_schedule['control_mode'])
        except HTTPException as exc:
            record.update(status='BLOCKED',reason_code=exc.detail.get('code','REBALANCE_BLOCKED'));return
        if proposal is None:
            record['status']='CASH_CONTROL';return
        record.update(status='REBALANCED',target=proposal)
        desired={(o['symbol'],o['side']):o for o in proposal['orders']}
        retained=set()
        for order in pending:
            key=(order['symbol'],order['side']);new=desired.get(key)
            if new and order['remaining_quantity']==new['quantity'] and key not in retained:
                retained.add(key);record['retained_order_ids'].append(order['order_id']);continue
            order.update(cancelled_quantity=order['remaining_quantity'],remaining_quantity=0,status='CANCELLED_REBALANCE')
            order['blocks'].append({'date':day,'reason_code':'CHANGED_TARGET_CANCEL_REPLACE'})
            record['cancelled_order_ids'].append(order['order_id'])
        for key,new in desired.items():
            if key in retained:continue
            new=copy.deepcopy(new);new.update(filled_quantity=0,remaining_quantity=new['quantity'],status='PENDING',fee_cny='0.00',blocks=[])
            apply_delay(new)
            orders.append(new);fee_states[new['order_id']]=_fee_state();record['new_order_ids'].append(new['order_id'])
    rebalance(start.isoformat())
    for session_index,day in enumerate(sessions):
        cutoff=datetime.combine(date.fromisoformat(day),time.fromisoformat(policy.data_cutoff_time),TZ)
        close=datetime.combine(date.fromisoformat(day),time.fromisoformat(policy.session_close_time),TZ)
        dayrows={};stale=[]
        for symbol in symbols:
            if not calendar(symbol,day):
                stale.append(symbol);continue
            rule_for(symbol,day)
            row=index.get((symbol,day))
            if row is None or aware(row['available_at'])>cutoff:
                stale.append(symbol);continue
            dayrows[symbol]=row;marks[symbol]=cents(str(row['close']))
        if action_state:
            for action in action_state.actions:
                if action.ex_date.isoformat()==day and action_state.entitlements.get(action.action_id,0)>0 and action.symbol in stale:fail('ACTION_EX_PRICE_UNAVAILABLE','除权日缺少可靠原始价，不能用旧含权估值重复计算权益')
            for action in action_state.actions:
                if action.ex_date.isoformat()==day and action_state.entitlements.get(action.action_id,0)>0 and (dayrows[action.symbol].get('trade_status','TRADING')!='TRADING' or _status(instruments[action.symbol],day,cutoff) not in ('TRADING','RISK_WARNING')):fail('ACTION_EX_VALUATION_UNVERIFIED','除权停牌或非交易状态缺少独立估值认证，不能猜测权益估值')
            cash+=action_state.stages(day)
        if observation_clocks.get(day,'OBSERVED') is not None:refresh_exit_orders(day)
        capacity_used={symbol:0 for symbol in symbols}
        for order in orders:
            if not order['remaining_quantity'] or order['status'].startswith('CANCELLED'):continue
            symbol=order['symbol'];side=order['side']
            if close>policy.valid_until:
                order['status']='EXPIRED';continue
            if day<order['earliest_session'] or not calendar(symbol,day):continue
            if execution_delay_sessions and (order['execution_eligible_session'] is None or day<order['execution_eligible_session']):
                order['blocks'].append({'date':day,'reason_code':'PREREGISTERED_EXECUTION_DELAY'})
                continue
            reason=None;rule=rule_for(symbol,day);row=dayrows.get(symbol)
            if row is None:reason='MISSING_OR_LATE_DAILY_DATA'
            elif _status(instruments[symbol],day,cutoff) not in ('TRADING','RISK_WARNING') or row.get('trade_status','TRADING')!='TRADING':reason='SUSPENDED_OR_UNAVAILABLE'
            elif side=='BUY' and _status(instruments[symbol],day,cutoff)=='RISK_WARNING':reason='RISK_WARNING_NO_NEW_BUY'
            elif row.get('limit_up_price') is None or row.get('limit_down_price') is None:reason='LIMIT_PRICE_MISSING'
            elif side=='BUY' and Decimal(str(row['close']))>=Decimal(str(row['limit_up_price'])):reason='LIMIT_UP_BUY_BLOCKED'
            elif side=='SELL' and Decimal(str(row['close']))<=Decimal(str(row['limit_down_price'])):reason='LIMIT_DOWN_SELL_BLOCKED'
            if reason:
                order['blocks'].append({'date':day,'reason_code':reason});order['status']='PARTIALLY_FILLED' if order['filled_quantity'] else 'BLOCKED';continue
            tick=cents(rule.tick_size);base=cents(str(row['close']));slip=dec(policy.slippage_bps)/10000
            price=int((Decimal(base)*(1+slip if side=='BUY' else 1-slip)/tick).to_integral_value(rounding=ROUND_CEILING if side=='BUY' else ROUND_FLOOR))*tick
            if price<=0 or price>cents(str(row['limit_up_price'])) or price<cents(str(row['limit_down_price'])):
                order['blocks'].append({'date':day,'reason_code':'SLIPPAGE_PRICE_OUTSIDE_LIMITS'});order['status']='PARTIALLY_FILLED' if order['filled_quantity'] else 'BLOCKED';continue
            if price>cents(str(row['high'])) or price<cents(str(row['low'])):
                order['blocks'].append({'date':day,'reason_code':'QUOTED_RANGE_BOUND'});order['status']='PARTIALLY_FILLED' if order['filled_quantity'] else 'BLOCKED';continue
            lot_size=rule.buy_lot_size if side=='BUY' else rule.sell_lot_size
            capacity=int(Decimal(row['volume'])*dec(policy.max_participation))
            if exit_spec is not None or rebalance_schedule is not None:capacity=max(0,capacity-capacity_used[symbol])
            qty=min(order['remaining_quantity'],capacity)
            if side=='SELL':qty=min(qty,available(symbol,day))
            odd_exit=side=='SELL' and rule.allow_odd_lot_full_exit and qty==quantities()[symbol] and qty==order['remaining_quantity']
            if not odd_exit:qty=(qty//lot_size)*lot_size
            state=fee_states[order['order_id']]
            if side=='BUY':
                current=quantities();pending_shares=action_state.shares() if action_state else {}
                nav=cash+sum(current[s]*marks[s] for s in symbols)+(action_state.cash() if action_state else 0)+sum(q*marks[s] for s,q in pending_shares.items())
                buffer=int(Decimal(nav)*dec(policy.cash_buffer));spendable=max(0,cash-max(frozen,buffer))
                qty=_max_lots(qty,lot_size,lambda q:q*price+_fee_total(q*price,rule,side,state)<=spendable and Decimal((current[symbol]+pending_shares.get(symbol,0)+q)*marks[symbol])<=dec(policy.max_weight)*Decimal(nav-_fee_total(q*price,rule,side,state)-q*(price-marks[symbol])))
            if qty<=0:
                order['blocks'].append({'date':day,'reason_code':'TPLUS_OR_VOLUME_OR_CASH_CONSTRAINT'});order['status']='PARTIALLY_FILLED' if order['filled_quantity'] else 'BLOCKED';continue
            notional=qty*price;fees,newstate=_fees(notional,rule,side,state);fee=sum(fees.values())
            delta=notional-fee if side=='SELL' else -notional-fee
            if cash+delta<frozen:
                order['blocks'].append({'date':day,'reason_code':'INSUFFICIENT_CASH_FOR_FEES'});order['status']='PARTIALLY_FILLED' if order['filled_quantity'] else 'BLOCKED';continue
            cash+=delta;fee_states[order['order_id']]=newstate;total_fees+=fee
            capacity_used[symbol]+=qty
            if side=='BUY' and first_buy_session is None:first_buy_session=session_index
            if side=='BUY':lots.append({'lot_id':order['order_id']+'_'+day,'symbol':symbol,'quantity':qty,'remaining':qty,'acquired_date':day,'permanent_lock':0,'initial':False,'frozen_quantity':0,'reference_cost_cny':money(notional+fee)})
            else:
                remaining=qty
                for lot in lots:
                    if lot['symbol']!=symbol or (lot.get('sellable_from') and day<lot['sellable_from']) or (not lot.get('sellable_from') and lot['acquired_date']>=day):continue
                    take=min(remaining,max(0,lot['remaining']-lot['permanent_lock']));lot['remaining']-=take;remaining-=take
                    if not remaining:break
                if remaining:fail('SELLABLE_INVARIANT','卖出数量超过可用批次')
            event=emit('SIMULATED_FILL',day,symbol,qty if side=='BUY' else -qty,delta,order['order_id'],fees)
            fill={'fill_id':'fill_'+event['event_id'],'order_id':order['order_id'],'date':day,'execution_time':close.isoformat(),'recorded_at_cutoff':cutoff.isoformat(),'symbol':symbol,'side':side,'quantity':qty,'price_cny':money(price),'notional_cny':money(notional),'fee_components':{k:money(v) for k,v in fees.items()},'fee_cny':money(fee),'rule_id':rule.rule_id,'assumption':'DAILY_CLOSE_VOLUME_PARTICIPATION_ESTIMATE','ledger_event_id':event['event_id']}
            if rule.transfer_fee_treatment=='included_in_commission':
                fill['fee_contract']={'version':'portfolio-bundled-transfer-v1','transfer_fee_treatment':'included_in_commission','transfer_assessed_cny':money(newstate['bundled_transfer_assessed']-state.get('bundled_transfer_assessed',0)),'transfer_charged_cny':'0.00','cumulative_transfer_assessed_cny':money(newstate['bundled_transfer_assessed']),'cumulative_commission_paid_cny':money(newstate['commission_paid']),'authority':'RULESET_DECLARATION_NOT_BROKER_VERIFICATION'}
            fills.append(fill);order['filled_quantity']+=qty;order['remaining_quantity']-=qty;order['fee_cny']=money(cents(order['fee_cny'])+fee);order['status']='FILLED' if not order['remaining_quantity'] else 'PARTIALLY_FILLED'
            assert_replay()
        if action_state:action_state.record(day)
        before_flow=checkpoint('SESSION_PRE_FLOW',day,cutoff,stale)
        if flows is not None:
            for flow in sorted((f for f in flows.flows if f.business_time.astimezone(TZ).date().isoformat()==day),key=lambda f:(f.business_time,f.flow_id)):
                if before_flow['valuation_status']!='CURRENT' and flows.valuation_policy=='EXACT_SESSION_CLOSE':fail('FLOW_VALUATION_UNAVAILABLE','资金流时点缺少可靠估值，不能标记精确TWR')
                amount=int(dec(flow.amount_cny)*100)
                if cash+amount<frozen:fail('FLOW_INSUFFICIENT_CASH','外部出金超过非冻结现金')
                cash+=amount
                emit('EXTERNAL_FLOW',day,cash_delta=amount,source_event_key=flow.flow_id,flow_id=flow.flow_id,external_flow_cents=amount)
                checkpoint('FLOW_POST',day,cutoff,stale,flow.flow_id,amount)
        assert_replay();end_checkpoint=checkpoint('SESSION_END',day,cutoff,stale);qty=quantities();nav=end_checkpoint['nav_cents']
        exit_observation(day,cutoff,before_flow,end_checkpoint,session_index)
        rebalance(day,stale)
        if nav<0:fail('NAV_INVARIANT','净资产不能为负')
        peak=max(peak,Decimal(nav));drawdown=1-Decimal(nav)/peak if peak else Decimal(0);max_drawdown=max(max_drawdown,drawdown)
        daily_return=Decimal(nav)/previous-1 if previous else Decimal(0);previous=Decimal(nav)
        positions=[{'symbol':s,'total_qty':qty[s],'sellable_qty':available(s,day),'frozen_sell_qty':sum(min(l['remaining'],l.get('frozen_quantity',0)) for l in lots if l['symbol']==s),'unsettled_qty':sum(l['remaining'] for l in lots if l['symbol']==s and l['acquired_date']==day and not l.get('action_id')),'today_buy_qty':sum(l['remaining'] for l in lots if l['symbol']==s and l['acquired_date']==day and not l.get('action_id')),'market_value_cny':money(qty[s]*marks[s]),'valuation_status':'STALE' if s in stale else 'CURRENT'} for s in symbols if qty[s]]
        navpoints.append({'date':day,'cash_cny':money(cash),'frozen_cash_cny':money(frozen),'market_value_cny':money(sum(qty[s]*marks[s] for s in symbols)),'receivable_cash_cny':money(end_checkpoint['receivable_cash_cents']),'receivable_shares':end_checkpoint['receivable_shares'],'nav_cny':money(nav),'unit_nav':str(Decimal(nav)/Decimal(initial_nav)),'daily_return':str(daily_return),'drawdown':str(drawdown),'valuation_status':end_checkpoint['valuation_status'],'stale_symbols':stale,'positions':positions,'ledger_event_ids':[e['event_id'] for e in events if e['date']==day]})
    final_nav=cents(navpoints[-1]['nav_cny']) if navpoints else initial_nav
    result={'schema_version':VERSION,'target_id':target['portfolio_id'],'status':'COMPLETED','research_conclusion':'INCONCLUSIVE','mode':'HISTORICAL_RESEARCH','fill_model':policy.fill_model,'external_api_cost_cny':'0.00','total_resource_cost_status':'UNKNOWN','orders':orders,'fills':fills,'ledger':events,'nav':navpoints,'metrics':{'initial_nav_cny':money(initial_nav),'final_nav_cny':money(final_nav),'net_pnl_cny':money(final_nav-initial_nav),'total_return':str(Decimal(final_nav)/Decimal(initial_nav)-1),'max_drawdown':str(max_drawdown),'total_fees_cny':money(total_fees),'cashflow_method':'NO_EXTERNAL_CASHFLOWS','annualized_return':None,'benchmark_total_return':None},'strict_valuation_eligible':all(p['valuation_status']=='CURRENT' for p in navpoints),'ledger_replay':'EXACT_CENTS_AND_INTEGER_SHARES','warnings':['SYNTHETIC_RULES_NOT_EXCHANGE_CERTIFICATION','DAILY_CLOSE_CAPACITY_NOT_OPENING_FILL_EVIDENCE','NO_CORPORATE_ACTIONS_OR_EXTERNAL_CASHFLOWS','UNEXECUTED_ORDERS_AND_STALE_MARKS_REMAIN_VISIBLE'],'input_hashes':target['input_hashes']}

    if observation_clock_overrides is not None:
        result['observation_clock_overrides']=copy.deepcopy(observation_clocks)
        result['account_lots']=copy.deepcopy(lots)
    result['valuation_checkpoints']=checkpoints
    result['action_coverage']='EXPLICIT_COMPLETE' if actions else 'LEGACY_UNVERIFIED_ACTION_COVERAGE'
    if actions is None:
        result['strict_valuation_eligible']=False;result['warnings'].append('LEGACY_UNVERIFIED_ACTION_COVERAGE')
    else:
        result['schema_version']='portfolio-cents-v2'
        result['warnings']=[w for w in result['warnings'] if w!='NO_CORPORATE_ACTIONS_OR_EXTERNAL_CASHFLOWS']
        result['warnings']+=validate_markers(rows,actions)
        result['flow_completeness']=flows.completeness
        result['valuation_policy']=flows.valuation_policy
        result['strict_valuation_eligible']=result['strict_valuation_eligible'] and flows.completeness=='COMPLETE' and flows.valuation_policy=='EXACT_SESSION_CLOSE'
        result['metrics'].update(total_return=None,max_drawdown=None,cashflow_method='INDEPENDENT_EVALUATOR_REQUIRED',net_pnl_cny=money(final_nav-initial_nav-sum(e['external_flow_cents'] for e in events)))
        for point in result['nav']:
            point['unit_nav']=None;point['daily_return']=None;point['drawdown']=None
    if exit_spec is not None:
        result['exit_policy']=exit_spec.model_dump(mode='json');result['exit_signals']=exit_signals
        result['exit_state']={'status':'NOT_TRIGGERED' if exit_trigger is None else 'PENDING' if any(quantities().values()) or (action_state and any(action_state.shares().values())) else 'COMPLETED',
            'exit_id':exit_trigger['exit_id'] if exit_trigger else None,'first_trigger_time':exit_trigger['trigger_time'] if exit_trigger else None,
            'strict_signal_eligible':exit_strict,'remaining_positions':quantities(),'pending_share_receivables':action_state.shares() if action_state else {},
            'no_reentry':True,'capacity_scope':'AGGREGATE_SYMBOL_SESSION','unit_nav_method':'CASHFLOW_NEUTRAL_SHARES_WITH_RECEIVABLES',
            'stale_policy':'STICKY_SIGNAL_INELIGIBLE','holding_count':'PORTFOLIO_SESSIONS_INCLUSIVE_FIRST_ACTUAL_BUY',
            'waiting_sessions':len(sessions)-sessions.index(exit_trigger['date'])-1 if exit_trigger else 0}
    if rebalance_schedule is not None:
        result['rebalance_events']=rebalance_events
        result['schedule_policy']=rebalance_schedule['policy']
        result['continuous_state']='SINGLE_CASH_LOTS_FEES_ACTIONS_EXIT_STATE'
    return result
