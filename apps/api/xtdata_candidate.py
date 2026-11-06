"""Disabled xtdata preparation. Only injected synthetic projections; no SDK import.

Projection lists below are our fixture format, not the vendor DataFrame format.
Unknown units and first availability prevent any canonical data publication.
"""
from copy import deepcopy
from datetime import date
from decimal import Decimal, InvalidOperation
import re

FIELDS=['open','high','low','close','volume','amount','suspendFlag']
FACTORS=['interest','stockBonus','stockGift','allotNum','allotPrice','gugai','dr']
BLOCKERS=['BROKER_EDITION_COMPATIBILITY_UNVERIFIED','CLIENT_PERMISSION_UNVERIFIED','DATA_LICENSE_UNVERIFIED',
          'BAR_UNITS_UNVERIFIED','FIRST_AVAILABLE_AT_MISSING','HISTORICAL_UNIVERSE_AND_STATUS_UNVERIFIED',
          'CALENDAR_AUTHENTICITY_UNVERIFIED','CORPORATE_ACTION_TIMING_UNVERIFIED','SDK_PROJECTION_UNVALIDATED']
class CandidateError(ValueError):pass

def require(condition,code):
    if not condition:raise CandidateError(code)

def day(value):
    require(isinstance(value,str),'DATE_INVALID')
    try:d=date.fromisoformat(value)
    except ValueError:raise CandidateError('DATE_INVALID') from None
    require(d.isoformat()==value,'DATE_INVALID')
    return d

def number(value):
    require(type(value) in (str,int,float) and len(str(value))<=40,'NUMBER_INVALID')
    try:n=Decimal(str(value))
    except InvalidOperation:raise CandidateError('NUMBER_INVALID') from None
    require(n.is_finite() and 0<=n<=Decimal('1e18'),'NUMBER_INVALID')
    return n

def inspect_candidate(*,load_fixture=None,synthetic=False,symbols=None,start_date=None,end_date=None):
    errors=[];plans=[];summary=[]
    def receive(method,kwargs):
        plan={'method':method,'kwargs':kwargs};plans.append(deepcopy(plan))
        try:return deepcopy(load_fixture(deepcopy(plan)))
        except Exception:raise CandidateError('FIXTURE_LOADER_FAILED') from None
    try:
        require(synthetic is True and callable(load_fixture),'CANDIDATE_DISABLED')
        start,end=day(start_date),day(end_date)
        require(0<=(end-start).days<=31,'RANGE_INVALID')
        require(type(symbols) is list and 0<len(symbols)<=20,'SYMBOL_BUDGET')
        require(all(isinstance(s,str) and re.fullmatch(r'(?:60[0135]\d{3}\.SH|00[0123]\d{3}\.SZ)',s) for s in symbols),'SYMBOL_OUT_OF_SCOPE')
        require(len(set(symbols))==len(symbols),'DUPLICATE_SYMBOL')
        times={'start_time':start.strftime('%Y%m%d'),'end_time':end.strftime('%Y%m%d')}
        calendars={}
        for market in sorted({s[-2:] for s in symbols}):
            rows=receive('get_trading_calendar',{'market':market,**times})
            # OUR projection uses ISO dates. Actual vendor element format unvalidated.
            require(type(rows) is list and 0<len(rows)<=32,'CALENDAR_MISSING')
            parsed=[day(d) for d in rows]
            require(parsed==sorted(set(parsed)) and all(start<=d<=end for d in parsed),'CALENDAR_INVALID')
            calendars[market]=set(rows)
        rows=receive('get_market_data',{'field_list':list(FIELDS),'stock_list':list(symbols),'period':'1d',**times,'count':-1,'dividend_type':'none','fill_data':False})
        require(type(rows) is list and len(rows)<=640,'BAR_BUDGET')
        seen=set()
        for row in rows:
            require(type(row) is dict and set(row)=={'symbol','date',*FIELDS},'BAR_FIELDS_INVALID')
            s=row['symbol'];d=row['date'];day(d)
            require(isinstance(s,str) and s in symbols and d in calendars[s[-2:]],'BAR_IDENTITY_INVALID')
            require((s,d) not in seen,'DUPLICATE_BAR');seen.add((s,d))
            flag=row['suspendFlag'];require(type(flag) is int and flag in (-1,0,1),'SUSPEND_FLAG_INVALID')
            values={k:number(row[k]) for k in FIELDS if k!='suspendFlag'}
            require(0<values['low']<=min(values['open'],values['close'])<=max(values['open'],values['close'])<=values['high'],'OHLC_INVALID')
            require((values['volume']==0)==(values['amount']==0),'VOLUME_AMOUNT_CONFLICT')
            require(flag!=1 or (values['volume']==0 and values['amount']==0),'SUSPENDED_ACTIVITY_CONFLICT')
            summary.append({'provider_symbol':s,'symbol':s[-2:]+'.'+s[:6],'date':d,'suspendFlag':flag,'available_at':None,'volume_unit':None,'amount_unit':None})
        require(seen=={(s,d) for s in symbols for d in calendars[s[-2:]]},'MISSING_BARS_NO_FILL')
        for s in symbols:
            factors=receive('get_divid_factors',{'stock_code':s,**times})
            require(type(factors) is list and len(factors)<=32,'FACTOR_BUDGET')
            dates=set()
            for f in factors:
                require(type(f) is dict and set(f)=={'date',*FACTORS},'FACTOR_FIELDS_INVALID')
                d=day(f['date']);require(start<=d<=end and d not in dates,'FACTOR_DATE_INVALID');dates.add(d)
                require(type(f['gugai']) is int and f['gugai'] in (0,1),'FACTOR_FLAG_INVALID')
                for k in FACTORS:
                    if k!='gugai':number(f[k])
                require(number(f['dr'])>0,'FACTOR_RATIO_INVALID')
    except (CandidateError,TypeError,KeyError,OverflowError) as exc:
        errors=[str(exc) if isinstance(exc,CandidateError) else 'PROJECTION_INVALID'];summary=[]
    return {'schema':'xtdata-synthetic-candidate-v1','fixture_checks_passed':not errors,'errors':errors,'plans':plans,
            'diagnostic_rows':summary,'blockers':list(BLOCKERS),'publishable_rows':[], 'license_authorized':False,
            'real_shadow_start':'BLOCKED','effective_day_increment':0,'live_enabled':False}
