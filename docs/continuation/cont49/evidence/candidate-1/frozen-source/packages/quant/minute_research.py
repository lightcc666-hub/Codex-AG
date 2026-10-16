"""Bounded deterministic offline minute research; no providers, clocks or broker calls."""
from __future__ import annotations
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_FLOOR
import hashlib
import json
from typing import Literal
from zoneinfo import ZoneInfo
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator, model_validator

SH = ZoneInfo('Asia/Shanghai')


class MinuteResearchError(ValueError):
    def __init__(self, code, location=''):
        self.code, self.location = code, location
        super().__init__(code + (': ' + location if location else ''))


def fail(code, location=''):
    raise MinuteResearchError(code, location)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def aware(value):
    if isinstance(value, str):
        try: value = datetime.fromisoformat(value.replace('Z', '+00:00'))
        except ValueError: fail('INVALID_TIMESTAMP')
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        fail('TIMEZONE_REQUIRED')
    return value.astimezone(SH)


def cents(value):
    if not isinstance(value, str) or len(value)>32: fail('PRICE_MUST_BE_DECIMAL_STRING')
    try: number = Decimal(value)
    except InvalidOperation: fail('INVALID_PRICE')
    if not number.is_finite() or number <= 0 or number>Decimal('1000000000') or number * 100 != (number * 100).to_integral_value():
        fail('INVALID_PRICE')
    return int(number * 100)


def money(value):
    return format(Decimal(value) / 100, '.2f')


def integer_money(value):
    if not isinstance(value,str) or not value.isascii() or not value.isdigit() or len(value)>16:
        fail('MONEY_REQUIRES_NONNEGATIVE_INTEGER_STRING')
    return str(int(value))


def json_money(value):
    if isinstance(value,list):return [json_money(v) for v in value]
    if isinstance(value,dict):return {k:(str(v) if k.endswith('_cents') and isinstance(v,int) and not isinstance(v,bool) else json_money(v)) for k,v in value.items()}
    return value


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Source(Model):
    source_id: str = Field(min_length=1, max_length=100)
    provenance: Literal['SYNTHETIC_FIXTURE', 'MANUAL_AUTHORIZED']
    authorization_ref: str = Field(min_length=1, max_length=500)
    license_declaration: str = Field(min_length=1, max_length=1000)
    volume_unit: Literal['SHARES'] = 'SHARES'
    price_unit: Literal['CNY_PER_SHARE'] = 'CNY_PER_SHARE'
    adjustment: Literal['RAW_UNADJUSTED'] = 'RAW_UNADJUSTED'


class Segment(Model):
    start: datetime
    end: datetime
    _times = field_validator('start','end',mode='before')(aware)
    @model_validator(mode='after')
    def valid(self):
        if self.end <= self.start or any(t.second or t.microsecond for t in (self.start,self.end)):
            fail('INVALID_SESSION_SEGMENT')
        return self


class Session(Model):
    trading_date: date
    segments: list[Segment] = Field(min_length=1,max_length=4)
    @model_validator(mode='after')
    def valid(self):
        previous=None
        for segment in self.segments:
            if segment.start.date()!=self.trading_date or segment.end.date()!=self.trading_date:
                fail('CROSS_DATE_SESSION')
            if previous and segment.start < previous:fail('OVERLAPPING_SESSION')
            previous=segment.end
        return self


class Calendar(Model):
    calendar_id: str = Field(min_length=1,max_length=100)
    version: str = Field(min_length=1,max_length=100)
    sessions: list[Session] = Field(min_length=1,max_length=10)
    @model_validator(mode='after')
    def valid(self):
        dates=[s.trading_date for s in self.sessions]
        if dates!=sorted(set(dates)):fail('CALENDAR_ORDER_OR_DUPLICATE')
        return self


class TradeRange(Model):
    start: datetime
    end: datetime
    _times = field_validator('start','end',mode='before')(aware)


class MinuteEvent(Model):
    source_id: str
    symbol: str = Field(min_length=1,max_length=32)
    bar_start: datetime
    bar_end: datetime
    bar_finalized_at: datetime | None
    source_timestamp: datetime
    received_at: datetime
    sequence: StrictInt = Field(ge=0,le=2**63-1)
    is_final: StrictBool
    revision: StrictInt = Field(ge=0,le=2**63-1)
    trade_status: Literal['TRADING','NO_TRADES','SUSPENDED','FEED_GAP']
    trade_range: TradeRange | None
    open: str | None
    high: str | None
    low: str | None
    close: str | None
    volume_shares: StrictInt | None = Field(ge=0,le=10**12)
    upper_limit: str | None = None
    lower_limit: str | None = None
    _times = field_validator('bar_start','bar_end','source_timestamp','received_at',mode='before')(aware)
    @field_validator('bar_finalized_at',mode='before')
    @classmethod
    def final_time(cls,value):return None if value is None else aware(value)
    @model_validator(mode='after')
    def valid(self):
        if self.bar_end-self.bar_start!=timedelta(minutes=1) or self.bar_start.second or self.bar_start.microsecond:
            fail('INVALID_MINUTE_BOUNDARY')
        if self.trade_range and not (self.bar_start<=self.trade_range.start<=self.trade_range.end<=self.bar_end):
            fail('TRADE_RANGE_OUTSIDE_BAR')
        if self.trade_status=='TRADING':
            if any(v is None for v in (self.open,self.high,self.low,self.close)) or self.volume_shares is None or self.volume_shares<=0 or self.trade_range is None:
                fail('TRADING_BAR_INCOMPLETE')
            o,h,l,c=[cents(v) for v in (self.open,self.high,self.low,self.close)]
            if not l<=min(o,c)<=max(o,c)<=h:fail('INVALID_OHLC')
        else:
            if any(v is not None for v in (self.open,self.high,self.low,self.close)) or self.trade_range is not None:
                fail('NONTRADING_BAR_HAS_PRICE')
            if self.trade_status=='NO_TRADES' and self.volume_shares!=0:fail('NO_TRADES_VOLUME_INVALID')
            if self.trade_status!='NO_TRADES' and self.volume_shares is not None:fail('UNAVAILABLE_VOLUME_MUST_BE_NULL')
        if self.is_final and self.bar_finalized_at is None:fail('FINAL_TIME_REQUIRED')
        if self.upper_limit is not None:cents(self.upper_limit)
        if self.lower_limit is not None:cents(self.lower_limit)
        if self.upper_limit is not None and self.lower_limit is not None and cents(self.lower_limit)>=cents(self.upper_limit):fail('LIMIT_RANGE_INVALID')
        return self


class TapeInput(Model):
    schema_version: Literal[1] = 1
    timezone: Literal['Asia/Shanghai'] = 'Asia/Shanghai'
    source: Source
    calendar: Calendar
    events: list[MinuteEvent] = Field(min_length=1,max_length=2000)
    @model_validator(mode='after')
    def valid(self):
        if len({e.symbol for e in self.events})>20:fail('SYMBOL_LIMIT')
        previous=None; identities={}; revisions={}; lastseq=-1
        for i,event in enumerate(self.events):
            if event.source_id!=self.source.source_id:fail('SOURCE_MISMATCH',str(i))
            if previous and event.received_at<previous:fail('RECEIPT_ORDER_INVALID',str(i))
            previous=event.received_at
            if segment_for(self,event) is None:fail('BAR_OUTSIDE_DECLARED_SESSION',str(i))
            raw=event.model_dump(mode='json'); key=event.sequence
            if key in identities:
                if identities[key]!=raw:fail('DUPLICATE_SEQUENCE_CONFLICT',str(i))
            else:
                if key<=lastseq:fail('SEQUENCE_ORDER_INVALID',str(i))
                identities[key]=raw;lastseq=key
            core={k:v for k,v in raw.items() if k not in ('received_at','sequence')}
            rev=(event.symbol,event.bar_start,event.bar_end,event.revision)
            if rev in revisions and revisions[rev]!=core:fail('DUPLICATE_REVISION_CONFLICT',str(i))
            revisions[rev]=core
        return self


def segment_for(tape,event):
    for session in tape.calendar.sessions:
        if session.trading_date==event.bar_start.date():
            for i,segment in enumerate(session.segments):
                if segment.start<=event.bar_start<event.bar_end<=segment.end:return f'{session.trading_date}:{i}'
    return None


class FeePolicy(Model):
    commission_bps: StrictInt = Field(ge=0,le=10000)
    minimum_commission_cents: str
    _minimum=field_validator('minimum_commission_cents',mode='before')(integer_money)
    sell_tax_bps: StrictInt = Field(ge=0,le=10000)
    transfer_bps: StrictInt = Field(ge=0,le=10000)


class ReplayConfig(Model):
    strategy_kind: Literal['MINUTE_THRESHOLD_V1'] = 'MINUTE_THRESHOLD_V1'
    strategy_version: str = Field(min_length=1,max_length=100)
    lookback_bars: StrictInt = Field(ge=2,le=120)
    buy_threshold_bps: StrictInt = Field(ge=-10000,le=10000)
    sell_threshold_bps: StrictInt = Field(ge=-10000,le=10000)
    stop_loss_bps: StrictInt = Field(ge=1,le=10000)
    order_quantity: StrictInt = Field(gt=0,le=10000000)
    max_bar_age_seconds: StrictInt = Field(ge=0,le=3600)
    max_future_source_skew_seconds: StrictInt = Field(ge=0,le=300)
    max_participation_bps: StrictInt = Field(gt=0,le=10000)
    slippage_bps: StrictInt = Field(ge=0,le=1000)
    buy_lot_size: StrictInt = Field(ge=1,le=10000)
    fee_policy: FeePolicy
    @model_validator(mode='after')
    def valid(self):
        if self.buy_threshold_bps>=self.sell_threshold_bps:fail('OVERLAPPING_SIGNAL_THRESHOLDS')
        if self.order_quantity%self.buy_lot_size:fail('ORDER_NOT_BUY_LOT_MULTIPLE')
        return self


class Position(Model):
    symbol: str = Field(min_length=1,max_length=32)
    quantity: StrictInt = Field(ge=0,le=10**12)
    confirmed_sellable: StrictInt = Field(ge=0,le=10**12)
    acquired_before_date: date
    total_cost_cents: str
    _cost=field_validator('total_cost_cents',mode='before')(integer_money)
    @model_validator(mode='after')
    def valid(self):
        if self.confirmed_sellable>self.quantity:fail('SELLABLE_EXCEEDS_HOLDING')
        if self.quantity==0 and int(self.total_cost_cents):fail('EMPTY_POSITION_HAS_COST')
        return self


class InitialAccount(Model):
    as_of: datetime
    cash_cents: str
    _cash=field_validator('cash_cents',mode='before')(integer_money)
    positions: list[Position] = Field(max_length=20)
    confirmation_ref: str = Field(min_length=1,max_length=500)
    _time=field_validator('as_of',mode='before')(aware)
    @model_validator(mode='after')
    def valid(self):
        if len({p.symbol for p in self.positions})!=len(self.positions):fail('DUPLICATE_POSITION')
        if any(p.acquired_before_date>=self.as_of.date() and p.confirmed_sellable for p in self.positions):fail('T1_INITIAL_CONFIRMATION_INVALID')
        return self


def validate_tape(tape):
    value=tape if isinstance(tape,TapeInput) else TapeInput.model_validate(tape)
    return value.model_dump(mode='json')


def _fee(notional,side,policy):
    ceil=lambda bps:(notional*bps+9999)//10000
    commission=max(int(policy.minimum_commission_cents),ceil(policy.commission_bps))
    tax=ceil(policy.sell_tax_bps) if side=='SELL' else 0
    transfer=ceil(policy.transfer_bps)
    return {'commission_cents':commission,'sell_tax_cents':tax,'transfer_cents':transfer,'total_cents':commission+tax+transfer}


def replay_minute(tape,config,account):
    tape=TapeInput.model_validate(tape); config=ReplayConfig.model_validate(config); account=InitialAccount.model_validate(account)
    if account.as_of>tape.events[0].received_at:fail('ACCOUNT_FROM_FUTURE')
    normalized=tape.model_dump(mode='json'); frozen_config=config.model_dump(mode='json'); frozen_account=account.model_dump(mode='json')
    observations=[]; decisions=[]; intents=[]; fills=[]; ledger=[]; corrections=[]; quality=[]
    positions={p.symbol:{'quantity':p.quantity,'confirmed_sellable':p.confirmed_sellable,'total_cost_cents':int(p.total_cost_cents),'new_buys_by_date':{}} for p in account.positions}
    cash=int(account.cash_cents); latest={}; first_versions={}; pending={}; last_segment={}; seen_sequences=set(); seen_revisions=set(); decided={}; marks={}
    first_day=account.as_of.date(); last_event_time=None; event_versions={}; forward_cursor={}
    def quality_add(code,event,index,**details):
        quality.append({'code':code,'event_index':index,'symbol':event.symbol,'at':event.received_at.isoformat(),**details})
    def snapshot():return {'cash_cents':cash,'positions':json.loads(json.dumps(positions))}
    def cancel(intent,reason,at):intent.update(status='CANCELLED',reason=reason,completed_at=at.isoformat())
    def window_for(event):
        result=[]
        for offset in reversed(range(config.lookback_bars)):
            key=(event.symbol,event.bar_start-timedelta(minutes=offset))
            row=latest.get(key)
            if not row or row['segment']!=segment_for(tape,event) or row['event'].trade_status!='TRADING':return []
            result.append(row)
        return result
    def signal_for(window,position):
        start=cents(window[0]['event'].close); end=cents(window[-1]['event'].close)
        numerator=(end-start)*10000
        risk=position['quantity']>0 and end*position['quantity']*10000<=position['total_cost_cents']*(10000-config.stop_loss_bps)
        if risk:return 'SELL','STOP_LOSS_OBSERVATION',numerator,start
        if numerator>=config.sell_threshold_bps*start:return 'SELL','UPPER_THRESHOLD',numerator,start
        if numerator<=config.buy_threshold_bps*start:return 'BUY','LOWER_THRESHOLD',numerator,start
        return 'HOLD','BETWEEN_THRESHOLDS',numerator,start
    for index,event in enumerate(tape.events):
        last_event_time=event.received_at
        raw=event.model_dump(mode='json'); version_key=(event.symbol,event.bar_start,event.revision); bar_key=(event.symbol,event.bar_start)
        event_id='minute_'+digest(raw)[:24]; segment=segment_for(tape,event)
        observation={'id':event_id,'event_index':index,'event':raw,'eligible':False,'reason':None}
        observations.append(observation)
        event_versions[event_id]={'event':event,'id':event_id,'segment':segment}
        if event.sequence in seen_sequences or version_key in seen_revisions:
            observation['reason']='DUPLICATE_OBSERVATION';quality_add('DUPLICATE_OBSERVATION',event,index);continue
        seen_sequences.add(event.sequence);seen_revisions.add(version_key)
        if not event.is_final:
            observation['reason']='BAR_NOT_FINAL';quality_add('BAR_NOT_FINAL',event,index);continue
        available=max(event.bar_end,event.bar_finalized_at,event.received_at,event.source_timestamp)
        if event.bar_finalized_at<event.bar_end or event.received_at<event.bar_finalized_at or event.source_timestamp>event.received_at+timedelta(seconds=config.max_future_source_skew_seconds):
            observation['reason']='CLOCK_SKEW';quality_add('CLOCK_SKEW',event,index);continue
        if available>event.received_at:
            observation['reason']='SOURCE_NOT_YET_AVAILABLE';quality_add('SOURCE_NOT_YET_AVAILABLE',event,index);continue
        if (event.received_at-event.bar_end).total_seconds()>config.max_bar_age_seconds:
            # Revisions remain visible as corrections, but never become retroactive execution opportunities.
            stale=True
        else:stale=False
        prior=latest.get(bar_key)
        if prior and event.revision<=prior['event'].revision:
            observation['reason']='STALE_REVISION';quality_add('STALE_REVISION',event,index);continue
        if prior:
            latest[bar_key]={'event':event,'id':event_id,'segment':segment}
            observation.update(eligible=not stale,reason='REVISION_DIAGNOSTIC_ONLY')
            correction={'id':'correction_'+digest({'old':prior['id'],'new':event_id})[:24],'old_observation_id':prior['id'],'new_observation_id':event_id,'received_at':event.received_at.isoformat(),'original_decision_id':decided.get(bar_key,{}).get('id'),'mode':'COUNTERFACTUAL_DIAGNOSTIC_NO_EXECUTION','old_decision_unchanged':True}
            affected=[]
            for original in decisions:
                frozen_window=[event_versions[identifier] for identifier in original['bar_version_ids']]
                if not any((row['event'].symbol,row['event'].bar_start)==bar_key for row in frozen_window):continue
                revised=[{'event':event,'id':event_id,'segment':segment} if (row['event'].symbol,row['event'].bar_start)==bar_key else row for row in frozen_window]
                pos=original['account_snapshot']['positions'].get(event.symbol,{'quantity':0,'total_cost_cents':0})
                new_signal=signal_for(revised,pos)[0] if event.trade_status=='TRADING' else None
                affected.append({'decision_id':original['id'],'decision_at':original['decision_at'],'original_signal':original['signal'],'recomputed_signal':new_signal,'signal_changed':new_signal!=original['signal'],'original_bar_version_ids':original['bar_version_ids'],'recomputed_bar_version_ids':[row['id'] for row in revised]})
            correction['affected_decisions']=affected
            correction['changed_fields']=[key for key in raw if raw[key]!=prior['event'].model_dump(mode='json').get(key)]
            if affected:
                correction.update(original_signal=affected[0]['original_signal'],recomputed_signal=affected[0]['recomputed_signal'],signal_changed=affected[0]['signal_changed'])
            else:correction['recomputed_signal']=None
            corrections.append(correction);continue
        if stale:
            observation['reason']='LATE_BAR_EXCLUDED';quality_add('LATE_BAR_EXCLUDED',event,index);continue
        if event.symbol in forward_cursor and event.bar_start<forward_cursor[event.symbol]:
            latest[bar_key]={'event':event,'id':event_id,'segment':segment}
            first_versions[bar_key]=event_id
            observation.update(eligible=True,reason='OUT_OF_ORDER_HISTORY_ONLY')
            quality_add('OUT_OF_ORDER_HISTORY_ONLY',event,index)
            continue
        forward_cursor[event.symbol]=event.bar_start
        if event.symbol in pending and last_segment.get(event.symbol)!=segment:
            cancel(pending.pop(event.symbol),'SESSION_BOUNDARY',event.received_at)
        last_segment[event.symbol]=segment
        observation.update(eligible=True,reason='AVAILABLE_FINAL')
        latest[bar_key]={'event':event,'id':event_id,'segment':segment}; first_versions[bar_key]=event_id
        if event.trade_status!='TRADING':
            observation['reason']=event.trade_status; quality_add(event.trade_status,event,index)
            if event.symbol in pending:cancel(pending.pop(event.symbol),event.trade_status,event.received_at)
            continue
        price=cents(event.close);marks[event.symbol]={'price_cents':price,'bar_end':event.bar_end.isoformat(),'received_at':event.received_at.isoformat(),'event_id':event_id}
        position=positions.setdefault(event.symbol,{'quantity':0,'confirmed_sellable':0,'total_cost_cents':0,'new_buys_by_date':{}})
        if event.received_at.date()!=first_day:
            if event.symbol in pending:cancel(pending.pop(event.symbol),'ACCOUNT_CONFIRMATION_REQUIRED',event.received_at)
            quality_add('ACCOUNT_CONFIRMATION_REQUIRED',event,index);continue
        intent=pending.get(event.symbol)
        if intent and event.bar_start>=aware(intent['created_at']):
            pending.pop(event.symbol)
            side=intent['side']; quantity=min(intent['quantity'],event.volume_shares*config.max_participation_bps//10000)
            quantity=quantity//config.buy_lot_size*config.buy_lot_size if side=='BUY' else quantity
            reason=None
            if event.upper_limit is None or event.lower_limit is None:reason='EXECUTION_RULES_UNKNOWN'
            elif not cents(event.lower_limit)<=price<=cents(event.upper_limit):reason='PRICE_OUTSIDE_LIMITS'
            elif side=='BUY' and price>=cents(event.upper_limit):reason='LIMIT_UP_NO_FILL'
            elif side=='SELL' and price<=cents(event.lower_limit):reason='LIMIT_DOWN_NO_FILL'
            if side=='SELL':quantity=min(quantity,position['confirmed_sellable'],position['quantity'])
            if quantity<=0:reason=reason or ('T1_OR_SELLABLE_ZERO' if side=='SELL' else 'VOLUME_CAPACITY_ZERO')
            execution=(price*(10000+config.slippage_bps)+9999)//10000 if side=='BUY' else price*(10000-config.slippage_bps)//10000
            if event.upper_limit and execution>cents(event.upper_limit) or event.lower_limit and execution<cents(event.lower_limit):reason=reason or 'SLIPPAGE_OUTSIDE_LIMITS'
            fees=_fee(execution*quantity,side,config.fee_policy) if quantity>0 else None
            if side=='BUY' and fees and execution*quantity+fees['total_cents']>cash:reason=reason or 'INSUFFICIENT_CASH'
            if side=='SELL' and fees and cash+execution*quantity-fees['total_cents']<0:reason=reason or 'INSUFFICIENT_CASH_FOR_FEES'
            if reason:cancel(intent,reason,event.received_at)
            else:
                before=snapshot();notional=execution*quantity
                delta=-notional-fees['total_cents'] if side=='BUY' else notional-fees['total_cents'];cash+=delta
                if side=='BUY':
                    position['quantity']+=quantity;position['total_cost_cents']+=notional+fees['total_cents']
                    day=str(event.bar_start.date());position['new_buys_by_date'][day]=position['new_buys_by_date'].get(day,0)+quantity
                else:
                    cost=position['total_cost_cents']*quantity//position['quantity'];position['quantity']-=quantity;position['confirmed_sellable']-=quantity;position['total_cost_cents']-=cost
                fill_id='fill_'+digest({'intent':intent['id'],'bar':event_id})[:24]
                fill={'id':fill_id,'intent_id':intent['id'],'event_id':event_id,'symbol':event.symbol,'side':side,'quantity':quantity,'price_cents':execution,'notional_cents':notional,'fees':fees,'cash_delta_cents':delta,'observed_at':event.received_at.isoformat(),'execution_bar_start':event.bar_start.isoformat(),'execution_bar_end':event.bar_end.isoformat(),'matching':'NEXT_VISIBLE_COMPLETED_BAR_CLOSE_RESEARCH_ASSUMPTION'}
                fills.append(fill);ledger.append({'id':'ledger_'+fill_id,'fill_id':fill_id,'before':before,'after':snapshot(),'cash_delta_cents':delta})
                intent.update(status='FILLED' if quantity==intent['quantity'] else 'PARTIALLY_FILLED_CANCELLED',filled_quantity=quantity,cancelled_quantity=intent['quantity']-quantity,completed_at=event.received_at.isoformat(),reason='ONE_ELIGIBLE_BAR_IOC')
        window=window_for(event)
        if not window:
            quality_add('INCOMPLETE_CONTIGUOUS_WINDOW',event,index);continue
        signal,reason,numerator,denominator=signal_for(window,position)
        decision={'id':'decision_'+digest({'bar':event_id,'config':frozen_config})[:24],'symbol':event.symbol,'decision_at':event.received_at.isoformat(),'observation_id':event_id,'bar_version_ids':[r['id'] for r in window],'account_snapshot':snapshot(),'signal':signal,'reason':reason,'feature_return_bps':{'numerator':str(numerator),'denominator':str(denominator)}}
        decisions.append(decision);decided[bar_key]=decision
        if signal=='HOLD':continue
        if event.symbol in pending:
            decision['intent_block_reason']='PENDING_INTENT';continue
        if signal=='SELL' and position['confirmed_sellable']<=0:
            decision['intent_block_reason']='T1_OR_SELLABLE_ZERO';continue
        quantity=min(config.order_quantity,position['confirmed_sellable']) if signal=='SELL' else config.order_quantity
        intent={'id':'intent_'+decision['id'],'decision_id':decision['id'],'symbol':event.symbol,'side':signal,'quantity':quantity,'created_at':event.received_at.isoformat(),'status':'PENDING','segment':segment}
        intents.append(intent);pending[event.symbol]=intent
    for intent in pending.values():cancel(intent,'END_OF_REPLAY',last_event_time)
    # Coverage excludes unobserved tail beyond last receipt, and never manufactures market bars.
    symbols=sorted({e.symbol for e in tape.events})
    for symbol in symbols:
        for session in tape.calendar.sessions:
            for segment in session.segments:
                start=segment.start; missing_start=None
                cutoff=min(segment.end,last_event_time)
                while start+timedelta(minutes=1)<=cutoff:
                    missing=(symbol,start) not in first_versions
                    if missing and missing_start is None:missing_start=start
                    if not missing and missing_start is not None:
                        quality.append({'code':'MISSING_USABLE_OBSERVATION','symbol':symbol,'bar_start':missing_start.isoformat(),'bar_end':start.isoformat(),'missing_minutes':int((start-missing_start).total_seconds()//60)})
                        missing_start=None
                    start+=timedelta(minutes=1)
                if missing_start is not None:
                    quality.append({'code':'MISSING_USABLE_OBSERVATION','symbol':symbol,'bar_start':missing_start.isoformat(),'bar_end':start.isoformat(),'missing_minutes':int((start-missing_start).total_seconds()//60)})
    valuation_positions=[];nav=cash;complete=True
    for symbol,position in sorted(positions.items()):
        if not position['quantity']:continue
        mark=marks.get(symbol)
        if not mark:complete=False;value=None
        else:value=position['quantity']*mark['price_cents'];nav+=value
        stale=not mark or aware(mark['bar_end'])<last_event_time-timedelta(seconds=config.max_bar_age_seconds)
        valuation_positions.append({'symbol':symbol,'quantity':position['quantity'],'market_value_cents':value,'mark':mark,'stale':stale})
    return json_money({'schema_version':1,'mode':'OFFLINE_MINUTE_RESEARCH','live_enabled':False,'effective_forward_days':0,'strategy_evidence_decision':'INCONCLUSIVE',
            'provenance':{**tape.source.model_dump(mode='json'),'verification':'DECLARED_RESEARCH_SOURCE_NOT_PROVIDER_VERIFIED'},
            'input_sha256':digest(normalized),'config_sha256':digest(frozen_config),'initial_account_sha256':digest(frozen_account),
            'observations':observations,'decisions':decisions,'intents':intents,'fills':fills,'ledger_events':ledger,'corrections':corrections,'quality_events':quality,
            'account_end':{'cash_cents':cash,'cash_cny':money(cash),'positions':positions},
            'valuation':{'as_of':last_event_time.isoformat(),'status':'MARKED_RESEARCH_ONLY' if complete else 'INCOMPLETE_VALUATION','nav_cents':nav if complete else None,'nav_cny':money(nav) if complete else None,'positions':valuation_positions},
            'coverage':{'observations':len(observations),'decisions':len(decisions),'fills':len(fills),'calendar_basis':'DECLARED_RESEARCH_CALENDAR'},
            'limitations':['OFFLINE_REPLAY_NOT_FORWARD_SHADOW','NO_LIVE_EXECUTION','DECLARED_RULES_FEES_AND_LICENSE_NOT_VERIFIED','COMPLETED_BAR_CLOSE_MATCH_IS_RESEARCH_ASSUMPTION','NO_STATISTICAL_OR_PROFITABILITY_CLAIM','CROSS_DATE_REQUIRES_NEW_ACCOUNT_CONFIRMATION','PERFORMANCE_NOT_MEASURED']})


def demo_tape():
    base=datetime(2026,10,8,9,30,tzinfo=SH);events=[]
    for index,price in enumerate(('10.10','10.00','10.00','10.00','10.20','10.20')):
        start=base+timedelta(minutes=index);end=start+timedelta(minutes=1)
        events.append({'source_id':'synthetic-minute-demo','symbol':'SYNTH_A','bar_start':start.isoformat(),'bar_end':end.isoformat(),'bar_finalized_at':end.isoformat(),'source_timestamp':end.isoformat(),'received_at':end.isoformat(),'sequence':index+1,'is_final':True,'revision':0,'trade_status':'TRADING','trade_range':{'start':start.isoformat(),'end':end.isoformat()},'open':price,'high':price,'low':price,'close':price,'volume_shares':10000,'upper_limit':'11.00','lower_limit':'9.00'})
    return {'schema_version':1,'timezone':'Asia/Shanghai','source':{'source_id':'synthetic-minute-demo','provenance':'SYNTHETIC_FIXTURE','authorization_ref':'SELF_AUTHORED_SYNTHETIC','license_declaration':'Synthetic fixture; no actual security or market feed'},'calendar':{'calendar_id':'synthetic-calendar','version':'1','sessions':[{'trading_date':'2026-10-08','segments':[{'start':base.isoformat(),'end':(base+timedelta(minutes=6)).isoformat()}]}]},'events':events}


def demo_config():
    return {'strategy_kind':'MINUTE_THRESHOLD_V1','strategy_version':'synthetic-minute-v1','lookback_bars':2,'buy_threshold_bps':-50,'sell_threshold_bps':100,'stop_loss_bps':500,'order_quantity':100,'max_bar_age_seconds':30,'max_future_source_skew_seconds':0,'max_participation_bps':1000,'slippage_bps':0,'buy_lot_size':100,'fee_policy':{'commission_bps':0,'minimum_commission_cents':'500','sell_tax_bps':0,'transfer_bps':0}}


def demo_account():
    return {'as_of':'2026-10-08T09:30:00+08:00','cash_cents':'1000000','positions':[],'confirmation_ref':'SELF_AUTHORED_SYNTHETIC_ACCOUNT'}
