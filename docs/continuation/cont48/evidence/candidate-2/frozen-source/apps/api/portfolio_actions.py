"""Explicit synthetic corporate-action and external-flow coverage, never implicit NONE."""
from datetime import date,datetime,timedelta,time
from typing import Literal
from decimal import Decimal
from pydantic import Field,StrictInt,field_validator,model_validator
from .portfolio_engine import Strict,dec,cents,money,aware,fail,TZ,rounded
class ActionCoverage(Strict):
    symbol:str
    coverage_start:date
    coverage_end:date
    status:Literal['COMPLETE','UNKNOWN']
    @model_validator(mode='after')
    def ordered(self):
        if self.coverage_end<self.coverage_start:raise ValueError('覆盖日期顺序无效')
        return self
class CompanyAction(Strict):
    action_id:str=Field(min_length=1,max_length=100)
    instrument_id:str
    symbol:str
    action_type:Literal['CASH_DIVIDEND','BONUS','TRANSFER','SPLIT','REVERSE_SPLIT','RIGHTS','UNKNOWN']
    announcement_time:datetime
    available_at:datetime
    record_date:date
    ex_date:date
    pay_date:date|None=None
    share_credit_date:date|None=None
    tradable_date:date|None=None
    cash_per_share:str
    share_ratio:str
    currency:Literal['CNY']='CNY'
    source_version:str
    withholding_rate:str
    rounding:Literal['HALF_UP_CENTS']='HALF_UP_CENTS'
    @field_validator('announcement_time','available_at')
    @classmethod
    def zoned(cls,v):return aware(v)
    @model_validator(mode='after')
    def phases(self):
        if self.available_at<self.announcement_time or self.record_date>=self.ex_date:raise ValueError('公告/登记/除权时序无效')
        if not 0<=dec(self.withholding_rate)<=1 or dec(self.cash_per_share)<0 or dec(self.share_ratio)<0:raise ValueError('公司行为金额、比例或税率无效')
        if self.action_type=='CASH_DIVIDEND':
            if self.pay_date is None or self.pay_date<self.ex_date or self.share_credit_date is not None or self.tradable_date is not None or dec(self.share_ratio)!=0:raise ValueError('现金分红阶段或股份比例无效')
        elif self.action_type in ('BONUS','TRANSFER','SPLIT'):
            if self.share_credit_date is None or self.tradable_date is None or self.share_credit_date<self.ex_date or self.tradable_date<self.share_credit_date or self.pay_date is not None or dec(self.cash_per_share)!=0 or dec(self.withholding_rate)!=0 or dec(self.share_ratio)<=0:raise ValueError('股份行为阶段或比例无效')
            if self.action_type=='SPLIT' and (dec(self.share_ratio)<=1 or self.share_credit_date!=self.ex_date):raise ValueError('拆股只支持大于1比例且除权同时到账')
        return self
class ActionVersion(Strict):
    id:str=Field(min_length=1,max_length=100)
    version:StrictInt=Field(ge=1)
    source_version:str
    synthetic:Literal[True]
    available_at:datetime
    coverage:list[ActionCoverage]=Field(min_length=1,max_length=1000)
    actions:list[CompanyAction]=Field(default_factory=list,max_length=1000)
    @field_validator('available_at')
    @classmethod
    def zoned(cls,v):return aware(v)
    @model_validator(mode='after')
    def unique(self):
        if len({a.action_id for a in self.actions})!=len(self.actions):raise ValueError('重复公司行为ID')
        if any(a.source_version!=self.source_version for a in self.actions):raise ValueError('公司行为来源版本不一致')
        for i,a in enumerate(self.coverage):
            for b in self.coverage[i+1:]:
                if a.symbol==b.symbol and a.coverage_start<=b.coverage_end and b.coverage_start<=a.coverage_end:raise ValueError('覆盖区间重叠')
        return self
class ExternalFlow(Strict):
    flow_id:str=Field(min_length=1,max_length=100)
    business_time:datetime
    available_at:datetime
    amount_cny:str
    source:str=Field(min_length=1,max_length=300)
    @field_validator('business_time','available_at')
    @classmethod
    def zoned(cls,v):return aware(v)
    @field_validator('amount_cny')
    @classmethod
    def amount(cls,v):
        n=dec(v)
        if n==0 or n*100!=(n*100).to_integral_value():raise ValueError('资金流必须非零并精确到分')
        return v
class FlowVersion(Strict):
    id:str=Field(min_length=1,max_length=100)
    version:StrictInt=Field(ge=1)
    synthetic:Literal[True]
    coverage_start:date
    coverage_end:date
    completeness:Literal['COMPLETE','UNKNOWN']
    valuation_policy:Literal['EXACT_SESSION_CLOSE','APPROXIMATE_PREVIOUS_CLOSE']
    flows:list[ExternalFlow]=Field(default_factory=list,max_length=1000)
    @model_validator(mode='after')
    def unique(self):
        if self.coverage_end<self.coverage_start or len({a.flow_id for a in self.flows})!=len(self.flows):raise ValueError('资金流日期或重复ID无效')
        if self.completeness=='UNKNOWN' and self.valuation_policy!='APPROXIMATE_PREVIOUS_CLOSE':raise ValueError('未知完整性仅支持明确近似评价')
        if any(not self.coverage_start<=a.business_time.astimezone(TZ).date()<=self.coverage_end for a in self.flows):raise ValueError('资金流超出声明覆盖')
        return self

def versions(actions,flows):
    if (actions is None)!=(flows is None):fail('ACTION_FLOW_PAIR_REQUIRED','公司行为与资金流版本必须成对绑定')
    if actions is None:return None,None
    return (actions if isinstance(actions,ActionVersion) else ActionVersion.model_validate(actions),flows if isinstance(flows,FlowVersion) else FlowVersion.model_validate(flows))

def validate_versions(actions,flows,*,start,end,symbols,instruments,calendar,decision,policy):
    if actions.available_at>decision:fail('ACTION_COVERAGE_NOT_KNOWN','公司行为覆盖声明在决策时不可知')
    if flows.coverage_start>start or flows.coverage_end<end:fail('FLOW_COVERAGE_MISSING','资金流覆盖不足')
    for symbol in symbols:
        for offset in range((end-start).days+1):
            day=start+timedelta(days=offset)
            if not any(c.symbol==symbol and c.status=='COMPLETE' and c.coverage_start<=day<=c.coverage_end for c in actions.coverage):fail('ACTION_COVERAGE_UNKNOWN','证券日期公司行为缺失或未知，不能默认为无事件')
    for action in actions.actions:
        if action.symbol not in symbols:continue
        if action.instrument_id!=instruments[action.symbol]['instrument_id']:fail('ACTION_INSTRUMENT_MISMATCH','公司行为证券身份不符')
        stages=[d for d in (action.record_date,action.ex_date,action.pay_date,action.share_credit_date,action.tradable_date) if d is not None]
        if max(stages)<start or action.record_date>end:continue
        if action.action_type not in ('CASH_DIVIDEND','BONUS','TRANSFER','SPLIT'):fail('ACTION_UNSUPPORTED','该公司行为类型未支持，相关研究阻断')
        if action.record_date<start:fail('INITIAL_ENTITLEMENT_REQUIRED','初始权益资格不可由当前持仓猜测')
        if action.available_at>datetime.combine(action.record_date,time.fromisoformat(policy.session_close_time),TZ):fail('ACTION_PIT_INVALID','登记时公司行为条款尚不可用')
        for day in stages:
            if day<=end and not calendar(action.symbol,day.isoformat()):fail('ACTION_SESSION_INVALID','公司行为阶段未对应明确开放会话')
        if action.action_type=='SPLIT' and any(calendar(action.symbol,(action.record_date+timedelta(days=i)).isoformat()) for i in range(1,(action.ex_date-action.record_date).days)):fail('SPLIT_INTERVENING_SESSION','受限拆股登记与除权之间不能有开放会话')
    for flow in flows.flows:
        day=flow.business_time.astimezone(TZ).date()
        if day==start and flow.business_time>decision:fail('FLOW_INITIAL_DAY_UNSUPPORTED','初始决策日之后的同日资金流尚未支持；请从下一声明会话开始')
        if day<=start or day>end:continue
        expected=datetime.combine(day,time.fromisoformat(policy.data_cutoff_time),TZ)
        if flow.business_time!=expected or flow.available_at>expected:fail('FLOW_TIME_UNSUPPORTED','资金流须在已知收盘截止时点，不支持伪造盘中精确估值')
        if not all(calendar(symbol,day.isoformat()) for symbol in symbols):fail('FLOW_SESSION_INVALID','资金流日期并非相关市场明确开市日')

class ActionState:
    """In-memory entitlement state; every economic change is also a replayable event."""
    def __init__(self,version,lots,orders,emit,symbols):
        self.actions=sorted((a for a in version.actions if a.symbol in symbols),key=lambda a:a.action_id);self.lots=lots;self.orders=orders;self.emit=emit
        self.entitlements={};self.cash_receivables={};self.share_receivables={}
    def record(self,day):
        for action in self.actions:
            if action.record_date.isoformat()!=day or action.action_id in self.entitlements:continue
            quantity=sum(lot['remaining'] for lot in self.lots if lot['symbol']==action.symbol)
            self.entitlements[action.action_id]=quantity
            self.emit('ACTION_RECORD',day,action.symbol,source_event_key=action.action_id+':RECORD',action_id=action.action_id,entitlement_quantity=quantity)
    def shares(self):
        answer={}
        for identifier,(symbol,quantity) in self.share_receivables.items():answer[symbol]=answer.get(symbol,0)+quantity
        return answer
    def cash(self):return sum(self.cash_receivables.values())
    def _integer(self,number):
        if number!=number.to_integral_value():fail('FRACTIONAL_ACTION_SHARES','公司行为产生非整数股份，不能静默舍入')
        return int(number)
    def stages(self,day):
        cash_delta=0
        for action in self.actions:
            identifier=action.action_id
            if action.ex_date.isoformat()==day:
                if identifier not in self.entitlements:fail('ACTION_ENTITLEMENT_MISSING','公司行为缺少已登记权益资格')
                quantity=self.entitlements[identifier]
                for order in self.orders:
                    if action.action_type=='SPLIT' and order['symbol']==action.symbol and order['remaining_quantity']:
                        order.update(status='CANCELLED_CORPORATE_ACTION',cancelled_quantity=order['remaining_quantity'])
                        order['blocks'].append({'date':day,'reason_code':'CORPORATE_ACTION_ORDER_CANCELLED'})
                if action.action_type=='CASH_DIVIDEND':
                    gross=rounded(Decimal(quantity)*dec(action.cash_per_share)*100);tax=rounded(Decimal(gross)*dec(action.withholding_rate));net=gross-tax
                    self.cash_receivables[identifier]=net
                    self.emit('ACTION_EX_CASH',day,action.symbol,receivable_cash_delta_cents=net,source_event_key=identifier+':EX',action_id=identifier,gross_dividend_cents=gross,withholding_cents=tax)
                elif action.action_type in ('BONUS','TRANSFER'):
                    bonus=self._integer(Decimal(quantity)*dec(action.share_ratio));self.share_receivables[identifier]=(action.symbol,bonus)
                    self.emit('ACTION_EX_SHARES',day,action.symbol,receivable_share_delta={action.symbol:bonus},source_event_key=identifier+':EX',action_id=identifier)
                elif action.action_type=='SPLIT':
                    delta=0
                    for lot in self.lots:
                        if lot['symbol']!=action.symbol:continue
                        new=self._integer(Decimal(lot['remaining'])*dec(action.share_ratio));delta+=new-lot['remaining'];lot['remaining']=new
                        for key in ('permanent_lock','frozen_quantity'):lot[key]=self._integer(Decimal(lot.get(key,0))*dec(action.share_ratio))
                        lot['sellable_from']=action.tradable_date.isoformat()
                    self.emit('ACTION_SPLIT',day,action.symbol,quantity=delta,source_event_key=identifier+':EX',action_id=identifier)
            if action.pay_date and action.pay_date.isoformat()==day:
                if identifier not in self.cash_receivables:fail('ACTION_RECEIVABLE_MISSING','支付没有对应应收权益')
                amount=self.cash_receivables.pop(identifier);cash_delta+=amount
                self.emit('ACTION_PAY',day,action.symbol,cash_delta=amount,receivable_cash_delta_cents=-amount,source_event_key=identifier+':PAY',action_id=identifier)
            if action.action_type in ('BONUS','TRANSFER') and action.share_credit_date.isoformat()==day:
                if identifier not in self.share_receivables:fail('ACTION_RECEIVABLE_MISSING','股份到账没有对应待到账权益')
                symbol,quantity=self.share_receivables.pop(identifier)
                self.lots.append({'lot_id':'action_'+identifier,'symbol':symbol,'quantity':quantity,'remaining':quantity,'acquired_date':day,'sellable_from':action.tradable_date.isoformat(),'permanent_lock':0,'frozen_quantity':0,'reference_cost_cny':'0.00','initial':False,'action_id':identifier})
                self.emit('ACTION_SHARE_CREDIT',day,symbol,quantity=quantity,receivable_share_delta={symbol:-quantity},source_event_key=identifier+':CREDIT',action_id=identifier)
        return cash_delta


def validate_markers(rows,actions):
    mapping={'DIVIDEND':{'CASH_DIVIDEND'},'BONUS':{'BONUS','TRANSFER'},'SPLIT':{'SPLIT'},'RIGHTS':{'RIGHTS'}}
    warnings=set()
    for row in rows:
        marker=row.get('company_action','NONE')
        matches=[a for a in actions.actions if a.symbol==row['symbol'] and a.ex_date.isoformat()==row['date']]
        if marker!='NONE' and not any(a.action_type in mapping.get(marker,set()) for a in matches):fail('ACTION_FLAG_UNRESOLVED','原始行公司行为标记缺少匹配的显式事件')
        if marker=='NONE' and matches:warnings.add('SOURCE_FLAG_OMISSION_RESOLVED_BY_EXPLICIT_ACTION_VERSION')
    return sorted(warnings)
