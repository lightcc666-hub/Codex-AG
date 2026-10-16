"""Window-local causal research returns; raw execution prices are never rewritten."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime,date
from decimal import Decimal,localcontext
import math
from typing import Literal
from pydantic import BaseModel,ConfigDict,Field,StrictInt,field_validator,model_validator
from fastapi import HTTPException
from .core import digest
from .portfolio_actions import ActionCoverage,ActionVersion,CompanyAction
from .portfolio_engine import aware,dec
METHOD='CAUSAL_TOTAL_RETURN_V1'
def fail(code,message):raise HTTPException(422,{'code':code,'message':message})
class Strict(BaseModel):model_config=ConfigDict(extra='forbid')
class ActionVersionRef(Strict):
    version_id:str=Field(min_length=1,max_length=100)
    version_sha256:str=Field(pattern='^[a-f0-9]{64}$')
class AdjustmentFactor(Strict):
    action_id:str=Field(min_length=1,max_length=100)
    revision:StrictInt=Field(ge=1,le=10000)
    known_at:datetime
    action_version_id:str=Field(min_length=1,max_length=100)
    action_sha256:str=Field(pattern='^[a-f0-9]{64}$')
    supersedes_revision:StrictInt|None=None
    share_multiplier:str
    cash_per_old_share:str
    @field_validator('known_at')
    @classmethod
    def zoned(cls,v):return aware(v)
    @model_validator(mode='after')
    def valid(self):
        if dec(self.share_multiplier)<=0 or dec(self.cash_per_old_share)<0:raise ValueError('股份乘数必须正、现金权益非负且有限')
        if self.revision==1 and self.supersedes_revision is not None:raise ValueError('首修订不能替代不存在的版本')
        if self.revision>1 and self.supersedes_revision!=self.revision-1:raise ValueError('修订必须明确替代紧邻前版')
        return self
class AdjustmentView(Strict):
    id:str=Field(min_length=1,max_length=100)
    version:StrictInt=Field(ge=1)
    synthetic:Literal[True]
    method:Literal['CAUSAL_TOTAL_RETURN_V1']
    coverage_available_at:datetime
    coverage:list[ActionCoverage]=Field(min_length=1,max_length=1000)
    action_versions:list[ActionVersionRef]=Field(min_length=1,max_length=32)
    factors:list[AdjustmentFactor]=Field(default_factory=list,max_length=1000)
    @field_validator('coverage_available_at')
    @classmethod
    def zoned(cls,v):return aware(v)
    @model_validator(mode='after')
    def uniqueness(self):
        if len({r.version_id for r in self.action_versions})!=len(self.action_versions):raise ValueError('重复公司行为版本引用')
        if len({(f.action_id,f.revision) for f in self.factors})!=len(self.factors):raise ValueError('重复公司行为因子修订')
        for i,a in enumerate(self.coverage):
            for b in self.coverage[i+1:]:
                if a.symbol==b.symbol and a.coverage_start<=b.coverage_end and b.coverage_start<=a.coverage_end:raise ValueError('研究覆盖区间重叠')
        return self
@dataclass(frozen=True)
class AdjustmentContext:
    spec:AdjustmentView
    actions:tuple
    factors:dict
    source_versions:tuple
    reference:dict|None=None

def _expected(action):
    if action.action_type=='CASH_DIVIDEND':return Decimal(1),dec(action.cash_per_share)
    if action.action_type in ('BONUS','TRANSFER'):return 1+dec(action.share_ratio),Decimal(0)
    if action.action_type=='SPLIT':return dec(action.share_ratio),Decimal(0)
    fail('ADJUSTMENT_ACTION_UNSUPPORTED','该研究调整尚不支持配股、反向拆股或未知行为')

def build_adjustment_context(view,action_versions,reference=None):
    if isinstance(view,AdjustmentContext):return view
    spec=view if isinstance(view,AdjustmentView) else AdjustmentView.model_validate(view)
    bound={};all_actions=[];source_versions=[];source_times={}
    for ref in spec.action_versions:
        raw=action_versions.get(ref.version_id)
        if raw is None or digest(raw)!=ref.version_sha256:fail('ADJUSTMENT_VERSION_INTEGRITY','研究视图绑定的公司行为版本不存在或摘要不一致')
        version=ActionVersion.model_validate(raw)
        source_versions.append(version);source_times[ref.version_id]=version.available_at
        bound[ref.version_id]={a.action_id:a for a in version.actions}
        all_actions.extend(version.actions)
    factors={}
    for factor in spec.factors:
        action=bound.get(factor.action_version_id,{}).get(factor.action_id)
        if action is None or digest(action.model_dump(mode='json'))!=factor.action_sha256:fail('ADJUSTMENT_ACTION_INTEGRITY','因子对应的原始公司行为身份不一致')
        if factor.known_at<max(action.announcement_time,action.available_at,source_times[factor.action_version_id]):fail('ADJUSTMENT_FACTOR_PIT','因子不可早于公告和来源可用时间')
        multiplier,cash=_expected(action)
        if dec(factor.share_multiplier)!=multiplier or dec(factor.cash_per_old_share)!=cash:fail('ADJUSTMENT_FACTOR_VALUE','显式因子与公司行为原始现金/比例不一致')
        factors.setdefault(factor.action_id,[]).append((factor,action))
    for identifier,revisions in factors.items():
        revisions.sort(key=lambda pair:pair[0].revision)
        if [p[0].revision for p in revisions]!=list(range(1,len(revisions)+1)):fail('ADJUSTMENT_REVISION_GAP','因子修订链缺失中间版本')
        for left,right in zip(revisions,revisions[1:]):
            if right[0].known_at<=left[0].known_at:fail('ADJUSTMENT_REVISION_TIME','后续修订必须晚于前版可知时间')
            if left[1].symbol!=right[1].symbol or left[1].instrument_id!=right[1].instrument_id:fail('ADJUSTMENT_REVISION_IDENTITY','修订不能转移证券身份')
    return AdjustmentContext(spec,tuple(all_actions),factors,tuple(source_versions),reference)

def _rows(window_rows,cutoff,session_dates):
    if not 2<=len(window_rows)<=200:fail('ADJUSTMENT_WINDOW_SIZE','调整窗口需2至200条有界原始行')
    if session_dates!=sorted(set(session_dates)):fail('ADJUSTMENT_SESSION_AXIS','调整必须使用完整有序唯一会话轴')
    selected={};symbols={row['symbol'] for row in window_rows}
    if len(symbols)!=1:fail('ADJUSTMENT_WINDOW_SYMBOL','每个调整窗口必须仅一个证券')
    for row in window_rows:
        if row.get('price_type','raw')!='raw':fail('ADJUSTMENT_PRICE_PURPOSE','研究调整输入必须是原始价格，禁止重复复权')
        if row['date'] not in session_dates:fail('ADJUSTMENT_SESSION_AXIS','记录日期不在冻结会话轴')
        stamp=aware(row['available_at'])
        if stamp>cutoff:continue
        revision=row.get('revision',1)
        if type(revision) is not int or revision<0:fail('ADJUSTMENT_ROW_REVISION','行情修订序号无效')
        key=row['date'];order=(stamp,revision)
        if key in selected and selected[key][0]==order and digest(row)!=digest(selected[key][1]):fail('ADJUSTMENT_ROW_CONFLICT','同一时点修订有冲突的行情')
        if key not in selected or order>selected[key][0]:selected[key]=(order,row)
    dates=sorted({r['date'] for r in window_rows})
    if any(day not in selected for day in dates):fail('ADJUSTMENT_ROW_UNAVAILABLE','窗口行情在该样本时点尚不可用')
    indices=[session_dates.index(day) for day in dates]
    if indices!=list(range(indices[0],indices[-1]+1)):fail('ADJUSTMENT_WINDOW_GAP','不能跨缺失会话拼接研究窗口')
    rows=[selected[day][1] for day in dates]
    for row in rows:
        if row.get('trade_status','TRADING')!='TRADING':fail('ADJUSTMENT_NONTRADING_WINDOW','未登记对停牌缺口的研究填充语义')
        for field in ('open','high','low','close'):
            if dec(str(row[field]))<=0:fail('ADJUSTMENT_PRICE_INVALID','研究价格必须为有限正数')
        if not dec(str(row['low']))<=min(dec(str(row['open'])),dec(str(row['close'])))<=max(dec(str(row['open'])),dec(str(row['close'])))<=dec(str(row['high'])):fail('ADJUSTMENT_OHLC_INVALID','原始高低价关系不一致')
        if type(row.get('volume')) is not int or row['volume']<0:fail('ADJUSTMENT_VOLUME_INVALID','研究成交量须为非负整数股')
    return rows,next(iter(symbols))

def _events(context,rows,symbol,cutoff,axis):
    spec=context.spec;first,last=rows[0]['date'],rows[-1]['date']
    if spec.coverage_available_at>cutoff:fail('ADJUSTMENT_COVERAGE_PIT','研究调整覆盖声明在该样本时点尚不可用')
    for day in [r['date'] for r in rows]:
        if not any(v.available_at<=cutoff and any(c.symbol==symbol and c.status=='COMPLETE' and c.coverage_start<=date.fromisoformat(day)<=c.coverage_end for c in v.coverage) for v in context.source_versions):fail('ADJUSTMENT_SOURCE_COVERAGE_UNKNOWN','研究视图不能提升原公司行为来源的未知覆盖')
        if not any(c.symbol==symbol and c.status=='COMPLETE' and c.coverage_start<=date.fromisoformat(day)<=c.coverage_end for c in spec.coverage):fail('ADJUSTMENT_COVERAGE_UNKNOWN','缺失或未知调整覆盖不能默认因子为一')
    by_id={}
    for action in context.actions:
        if action.symbol==symbol:by_id.setdefault(action.action_id,[]).append(action)
    events={};selected=[]
    for identifier,versions in sorted(by_id.items()):
        eligible=[pair for pair in context.factors.get(identifier,[]) if pair[0].known_at<=cutoff]
        if eligible:
            factor,action=max(eligible,key=lambda p:p[0].revision)
            if not first<action.ex_date.isoformat()<=last:continue
        else:
            # A declared effective boundary inside this window cannot silently become raw return.
            if any(first<a.ex_date.isoformat()<=last for a in versions):fail('ADJUSTMENT_FACTOR_UNAVAILABLE','公司行为已落入窗口但缺少当时可用的显式因子')
            continue
        ex=action.ex_date.isoformat();record=action.record_date.isoformat()
        if record not in axis or ex not in axis or axis.index(ex)-axis.index(record)!=1:fail('ADJUSTMENT_RECORD_ELIGIBILITY','仅支持登记与除权紧邻开放会话；不猜测跨会话权益归属')
        if action.instrument_id!=rows[0].get('instrument_id',action.instrument_id):fail('ADJUSTMENT_INSTRUMENT_MISMATCH','调整事件与原始行证券身份不一致')
        fact={**factor.model_dump(mode='json'),'symbol':symbol,'ex_date':ex,'record_date':record,'action_type':action.action_type,'announcement_time':action.announcement_time.isoformat(),'available_at':action.available_at.isoformat(),'economic_basis':'GROSS_PER_PRE_EX_SHARE'}
        events.setdefault(ex,[]).append((factor,action));selected.append(fact)
    mapping={'DIVIDEND':{'CASH_DIVIDEND'},'BONUS':{'BONUS','TRANSFER'},'SPLIT':{'SPLIT'},'RIGHTS':{'RIGHTS'}}
    for row in rows[1:]:
        marker=row.get('company_action','NONE')
        if marker!='NONE' and not any(a.action_type in mapping.get(marker,set()) for _,a in events.get(row['date'],[])):fail('ADJUSTMENT_MARKER_UNRESOLVED','原始行公司行为标记没有匹配的可用因子')
    combined={}
    for ex,group in events.items():
        split=[a for _,a in group if a.action_type=='SPLIT']
        if split and len(group)>1:fail('ADJUSTMENT_SIMULTANEOUS_UNSUPPORTED','拆股与其他同日行为组合比例口径未登记')
        multiplier=dec(group[0][0].share_multiplier) if split else 1+sum((dec(f.share_multiplier)-1 for f,a in group if a.action_type in ('BONUS','TRANSFER')),Decimal(0))
        cash=sum((dec(f.cash_per_old_share) for f,a in group),Decimal(0))
        combined[ex]=(multiplier,cash)
    return combined,sorted(selected,key=lambda f:(f['ex_date'],f['action_id']))

def _inputs(window_rows,view,action_versions,cutoff,axis):
    context=build_adjustment_context(view,action_versions)
    cutoff=aware(cutoff);rows,symbol=_rows(window_rows,cutoff,axis)
    events,selected=_events(context,rows,symbol,cutoff,axis)
    refs=[{'symbol':r['symbol'],'date':r['date'],'revision':r.get('revision',1),'available_at':r['available_at'],'row_sha256':digest(r)} for r in rows]
    available=max([context.spec.coverage_available_at]+[aware(r['available_at']) for r in rows]+[aware(f['known_at']) for f in selected])
    coverage_refs=[]
    for row in rows:
        candidates=[]
        for ref,version in zip(context.spec.action_versions,context.source_versions):
            if version.available_at>cutoff:continue
            for coverage in version.coverage:
                if coverage.symbol==symbol and coverage.status=='COMPLETE' and coverage.coverage_start<=date.fromisoformat(row['date'])<=coverage.coverage_end:
                    candidates.append((version.available_at,ref.version_id,coverage.model_dump(mode='json')))
        stamp,identifier,coverage=min(candidates,key=lambda item:item[0])
        evidence={'source_version_id':identifier,'available_at':stamp.isoformat(),'coverage':coverage}
        if evidence not in coverage_refs:coverage_refs.append(evidence)
        available=max(available,stamp)
    calendar_refs=[]
    if context.reference is not None:
        from datetime import timedelta
        exchange=symbol.split('.')[0]
        calendar={(r['exchange'],str(r['date'])):r for r in context.reference['calendar']}
        start=date.fromisoformat(rows[0]['date']);end=date.fromisoformat(rows[-1]['date'])
        # Closed days also determine adjacency: a future holiday announcement is not usable.
        for offset in range((end-start).days+1):
            day=(start+timedelta(days=offset)).isoformat();entry=calendar.get((exchange,day))
            if entry is None or aware(entry['available_at'])>cutoff:fail('ADJUSTMENT_CALENDAR_PIT','窗口日历事实缺失或当时尚不可用')
            if bool(entry['is_open'])!=(day in axis):fail('ADJUSTMENT_CALENDAR_AXIS','完整会话轴与窗口日历不一致')
            calendar_refs.append(dict(entry));available=max(available,aware(entry['available_at']))
    return rows,symbol,events,selected,refs,available,calendar_refs,coverage_refs

def adjusted_window(window_rows,view,action_versions,*,decision_time,session_dates):
    rows,symbol,events,selected,refs,available,calendar_refs,coverage_refs=_inputs(window_rows,view,action_versions,decision_time,session_dates)
    with localcontext() as ctx:
        ctx.prec=40;chain=[Decimal(1)];step_returns=[]
        for previous,current in zip(rows,rows[1:]):
            multiplier,cash=events.get(current['date'],(Decimal(1),Decimal(0)))
            gross=(multiplier*dec(str(current['close']))+cash)/dec(str(previous['close']))
            if gross<=0:fail('ADJUSTMENT_RETURN_INVALID','研究财富因子必须正')
            step_returns.append(str(gross));chain.append(chain[-1]*gross)
        volumes=[]
        for row in rows:
            units=Decimal(1)
            for ex,(multiplier,_) in sorted(events.items()):
                if ex>row['date']:units*=multiplier
            volumes.append(str(Decimal(row['volume'])*units))
        evidence={'method':METHOD,'purpose':'RESEARCH_FEATURE_ONLY','return_type':'GROSS_ENTITLEMENT_REINVESTED_CHAIN','symbol':symbol,'raw_row_refs':refs,'calendar_dependencies':calendar_refs,'coverage_dependencies':coverage_refs,'selected_factors':selected,'session_dates':[r['date'] for r in rows],'research_closes':[str(v) for v in chain],'volumes_current_share_units':volumes,'step_gross_returns':step_returns,'raw_intraday_fields':{key:rows[-1][key] for key in ('open','high','low','close')},'available_at':available.isoformat()}
    return {**evidence,'effective_sha256':digest(evidence)}

def adjusted_label(window_rows,view,action_versions,*,label_available_at,session_dates):
    rows,symbol,events,selected,refs,available,calendar_refs,coverage_refs=_inputs(window_rows,view,action_versions,label_available_at,session_dates)
    with localcontext() as ctx:
        ctx.prec=40;quantity=Decimal(1);cash=Decimal(0)
        for row in rows[1:]:
            multiplier,distribution=events.get(row['date'],(Decimal(1),Decimal(0)))
            cash+=quantity*distribution;quantity*=multiplier
        entry=dec(str(rows[0]['open']));final=dec(str(rows[-1]['open']))
        gross=(quantity*final+cash)/entry
        evidence={'method':METHOD,'purpose':'SUPERVISED_LABEL_ONLY','label_return_type':'BUY_HOLD_GROSS_CASH_RETAINED','price_basis':'RAW_OPEN_PLUS_GROSS_ENTITLEMENTS','symbol':symbol,'entry_date':rows[0]['date'],'label_end':rows[-1]['date'],'raw_row_refs':refs,'calendar_dependencies':calendar_refs,'coverage_dependencies':coverage_refs,'selected_factors':selected,'entry_price':str(entry),'final_price':str(final),'ending_share_quantity':str(quantity),'gross_cash_entitlement':str(cash),'gross_return':str(gross-1),'log_return':math.log(float(gross)),'availability_at':available.isoformat()}
    return {**evidence,'effective_sha256':digest(evidence)}
