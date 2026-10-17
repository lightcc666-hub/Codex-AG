"""Derive synthetic account valuations from independently verified event prefixes.

No user supplied balances or NAV are accepted. Session-only events retain that
timing limitation; declared prices are never certified market observations.
"""
import json
from datetime import datetime, time as clock_time
from zoneinfo import ZoneInfo
from .core import digest
from . import ledger as l
from .ledger_lifecycle_replay import verify_lifecycle_bundle
from .ledger_period_returns import evaluate_checkpoint_series

TZ = ZoneInfo('Asia/Shanghai')
FLOW_TYPES = {'DEPOSIT','WITHDRAWAL','INITIAL_TRANSFER'}


def bad(code):
    l.fail(code,'账户收益估值声明与已验证历史不一致',422)


def time(value):
    if not isinstance(value,str) or len(value)>64: bad('PERIOD_TIME_INVALID')
    try: result=datetime.fromisoformat(value.replace('Z','+00:00'))
    except ValueError: bad('PERIOD_TIME_INVALID')
    if result.tzinfo is None: bad('PERIOD_TIME_INVALID')
    return result


def prefix_assets(events, count):
    cash=0;positions={};obligations={}
    for event in events[:count]:
        cash+=event['cash_delta'];symbol=event['symbol']
        if symbol:positions[symbol]=positions.get(symbol,0)+event['quantity_delta']
        kind=event['event_type'];details=json.loads(event['details']);body=details.get('command',{})
        if kind=='LIABILITY_CONFIRMED':
            obligations[details['liability_id']]=['LIABILITY',l.cents(body['amount_cny']),None]
        elif kind in {'LIABILITY_SETTLED','LIABILITY_REVERSED'}:
            obligations[details['liability_id']][1]-=l.cents(body['amount_cny'])
        elif kind=='CORPORATE_ACTION_RECORDED':
            identifier=details['action_id']
            if body['kind']=='BONUS_SHARES':obligations[identifier]=['SHARES',body['share_quantity'],symbol]
            else:
                obligations[identifier]=['CASH',l.cents(body['gross_cash_cny']),None]
                obligations[identifier+'_tax']=['LIABILITY',l.cents(body['tax_cny']),None]
        elif kind=='CORPORATE_ACTION_CREDITED':
            identifier=details['action_id'];obligations[identifier][1]=0
            if identifier+'_tax' in obligations:obligations[identifier+'_tax'][1]=0
    rights={}
    for kind,amount,symbol in obligations.values():
        if kind=='SHARES':rights[symbol]=rights.get(symbol,0)+amount
    return {'cash_cents':cash,'quantities':{s:q for s,q in positions.items() if q},
            'rights':{s:q for s,q in rights.items() if q},
            'cash_receivables_cents':sum(v for k,v,_ in obligations.values() if k=='CASH'),
            'liabilities_cents':sum(v for k,v,_ in obligations.values() if k=='LIABILITY')}


def derive_period_report(ledger_bundle, points, approximation_policy='NONE'):
    if approximation_policy not in {'NONE','APPROXIMATE_PREVIOUS_CLOSE'}:bad('PERIOD_APPROXIMATION_POLICY')
    snapshot=ledger_bundle['snapshot']
    verify_lifecycle_bundle(snapshot,ledger_bundle['expected_sha256'])
    protocol=snapshot['protocol'];sessions=protocol['session_dates'];events=snapshot['ledger_events']
    if protocol.get('synthetic') is not True or protocol.get('transport')!='LOCAL_ASYNC_SIMULATOR':bad('PERIOD_LOCAL_SIM_ONLY')
    if not isinstance(points,list) or not 2<=len(points)<=4096:bad('PERIOD_POINT_LIMIT')
    # Bound prefix reconstruction work before inspecting any valuations.
    if len(points)*len(events)>2000000:bad('PERIOD_REPLAY_WORK_LIMIT')
    index={e['id']:i for i,e in enumerate(events)};heads={e['event_hash']:i+1 for i,e in enumerate(events)}
    derived=[];covered=[];reasons=set();start_count=None;last_count=0;baseline=None;last_time=None
    total_marks=0
    for n,point in enumerate(points):
        if not isinstance(point,dict) or set(point)!={'kind','session','business_time','event_head_sha256','flow_event_id','valuations'}:
            bad('PERIOD_POINT_FIELDS')
        kind=point['kind'];day=point['session'];stamp=time(point['business_time'])
        if not isinstance(kind,str) or not isinstance(day,str):bad('PERIOD_POINT_FIELDS')
        if (point['event_head_sha256'] is not None and not isinstance(point['event_head_sha256'],str)
                or point['flow_event_id'] is not None and not isinstance(point['flow_event_id'],str)):
            bad('PERIOD_POINT_FIELDS')
        if kind in {'INITIAL','SESSION_END'} and stamp.astimezone(TZ).time()!=clock_time(15):
            bad('PERIOD_SESSION_CUTOFF_REQUIRED')
        if day not in sessions or stamp.astimezone(TZ).date().isoformat()!=day:bad('PERIOD_SESSION')
        if kind not in {'INITIAL','FLOW','SESSION_END'} or (n==0)!=(kind=='INITIAL'):bad('PERIOD_POINT_ORDER')
        if last_time is not None and stamp<last_time:bad('PERIOD_POINT_ORDER')
        last_time=stamp
        if kind=='FLOW':
            if point['event_head_sha256'] is not None or point['flow_event_id'] not in index:bad('PERIOD_FLOW_IDENTITY')
            ei=index[point['flow_event_id']];event=events[ei]
            if event['event_type'] not in FLOW_TYPES or event['trade_date']!=day or ei==0:bad('PERIOD_FLOW_IDENTITY')
            command=json.loads(event['details']).get('command',{})
            if event['event_type'] in {'DEPOSIT','WITHDRAWAL'} and time(command['business_time'])!=stamp:bad('PERIOD_FLOW_TIME')
            counts=[ei,ei+1]
            if event['id'] in covered:bad('PERIOD_FLOW_DUPLICATE')
            covered.append(event['id'])
        else:
            if point['flow_event_id'] is not None or point['event_head_sha256'] not in heads:bad('PERIOD_HEAD')
            count=heads[point['event_head_sha256']]
            expected=max(i+1 for i,e in enumerate(events) if e['trade_date'] is None or e['trade_date']<=day)
            if count!=expected:bad('PERIOD_SESSION_PREFIX_INCOMPLETE')
            counts=[count]
            if kind=='INITIAL':start_count=count;baseline=day
        if counts[0]<last_count:bad('PERIOD_PREFIX_ORDER')
        last_count=counts[-1]
        if any(e['trade_date'] and e['trade_date']>day for e in events[:last_count]):bad('PERIOD_FUTURE_EVENTS')
        for e in events[:last_count]:
            business=json.loads(e['details']).get('command',{}).get('business_time')
            if business and time(business)>stamp:bad('PERIOD_FUTURE_EVENTS')
        values=point['valuations']
        if not isinstance(values,list):bad('PERIOD_MARKS')
        total_marks+=len(values)
        if total_marks>20000:bad('PERIOD_MARK_LIMIT')
        marks={};stale=False;forbidden=False
        for value in values:
            if not isinstance(value,dict) or set(value)!={'symbol','price_cny','valuation_time','available_at','status','source_evidence_sha256'}:bad('PERIOD_MARK_FIELDS')
            if not isinstance(value['symbol'],str) or not isinstance(value['status'],str):bad('PERIOD_MARK_FIELDS')
            try:
                symbol=l.canonical_symbol(value['symbol'])
                price=l.cents(value['price_cny'],positive=True)
            except (ValueError,TypeError):bad('PERIOD_MARK_VALUE')
            if symbol in marks:bad('PERIOD_DUPLICATE_MARK')
            marked=time(value['valuation_time']);available=time(value['available_at'])
            sha=value['source_evidence_sha256']
            if not isinstance(sha,str) or len(sha)!=64 or any(c not in '0123456789abcdef' for c in sha):bad('PERIOD_MARK_EVIDENCE')
            if value['status'] not in {'DECLARED_CURRENT','STALE'}:bad('PERIOD_MARK_STATUS')
            if marked>stamp or available>stamp:bad('PERIOD_MARK_LOOKAHEAD')
            is_stale=marked!=stamp or value['status']=='STALE'
            if is_stale:
                previous=sessions[sessions.index(day)-1] if sessions.index(day)>0 else None
                # This bounded approximation is a declared previous-session
                # 15:00 mark only, not arbitrary old or future prices.
                local=marked.astimezone(TZ)
                if not previous or local.date().isoformat()!=previous or local.time()!=clock_time(15):forbidden=True
            stale |= is_stale;marks[symbol]=price
        if forbidden:reasons.add('UNSUPPORTED_STALE_MARK')
        mark_hash=digest(sorted(values,key=lambda v:v['symbol']))
        pair=[]
        for j,count in enumerate(counts):
            assets=prefix_assets(events,count)
            missing=any(s not in marks for s in set(assets['quantities'])|set(assets['rights']))
            frame={'id':f'cp-{n}-{j}','account_id':snapshot['account']['id'],'protocol_sha256':digest(protocol),
                   'kind':('FLOW_PRE' if j==0 else 'FLOW_POST') if kind=='FLOW' else kind,
                   'session':day,'business_time':point['business_time'],'event_sequence':events[count-1]['sequence'],
                   'event_head':events[count-1]['event_hash'],'mark_set_hash':mark_hash,
                   'cash_cents':assets['cash_cents'],'cash_receivables_cents':assets['cash_receivables_cents'],
                   'liabilities_cents':assets['liabilities_cents'],
                   'positions':[{'symbol':s,'quantity':q,'price_cents':marks.get(s)} for s,q in sorted(assets['quantities'].items())],
                   'share_rights':[{'symbol':s,'quantity':q,'price_cents':marks.get(s)} for s,q in sorted(assets['rights'].items())],
                   'valuation_status':'MISSING' if missing else 'STALE' if stale else 'CURRENT',
                   'flow_event_id':point['flow_event_id'],'external_flow_cents':0,'flow_kind':None}
            if kind=='FLOW':
                frame['flow_kind']='IN_KIND' if event['event_type']=='INITIAL_TRANSFER' else 'CASH'
                if j:
                    if frame['flow_kind']=='CASH':frame['external_flow_cents']=event['cash_delta']
                    elif event['symbol'] in marks:frame['external_flow_cents']=event['quantity_delta']*marks[event['symbol']]
                    else:reasons.add('IN_KIND_FLOW_VALUATION_MISSING')
            pair.append(frame)
        if kind=='FLOW' and any(f['valuation_status']=='MISSING' for f in pair):
            for frame in pair:frame['valuation_status']='MISSING'
        derived.extend(pair)
    if points[-1]['kind']!='SESSION_END':bad('PERIOD_SESSION_END_REQUIRED')
    expected_flows=[e['id'] for e in events[start_count:last_count] if e['event_type'] in FLOW_TYPES]
    if covered!=expected_flows:reasons.add('FLOW_CHECKPOINT_COVERAGE_INCOMPLETE')
    calculation_protocol={'account_id':snapshot['account']['id'],'protocol_sha256':digest(protocol),
                          'session_dates':sessions,'baseline_session':baseline,'timezone':'Asia/Shanghai',
                          'drawdown_sampling':'SESSION_END','approximation_policy':approximation_policy,
                          'flow_completeness':'COMPLETE'}
    if reasons:
        calculation={'evaluator_version':'local-account-period-arithmetic-v1','authority':'VERIFIED_SYNTHETIC_LEDGER_COMPONENTS',
                     'accounting_verified':True,'calculation_status':'UNAVAILABLE','strict_drawdown_input_eligible':False,
                     'market_qualification':'UNKNOWN','promotion_approved':False,'current_authority_restored':False,
                     'total_return':None,'maximum_drawdown':None,'daily':[],'periods':{'weekly':[],'monthly':[]},
                     'unknown_reasons':sorted(reasons),'observed_flow_count':len(covered),'drawdown_sampling':'SESSION_END'}
    else:
        try:calculation=evaluate_checkpoint_series(calculation_protocol,derived)
        except (ValueError,KeyError,TypeError):bad('PERIOD_CALCULATION_INVALID')
        calculation.update(authority='VERIFIED_SYNTHETIC_LEDGER_COMPONENTS',accounting_verified=True)
        # Source authenticity/market qualification remain unknown; no automatic
        # strict risk or promotion authorization follows synthetic arithmetic.
    return {'derived_checkpoints':derived,'calculation':calculation,
            'coverage':{'expected_flow_ids':expected_flows,'observed_flow_ids':covered,'baseline_head':events[start_count-1]['event_hash'],
                        'final_head':events[last_count-1]['event_hash'],'ledger_bundle_sha256':ledger_bundle['expected_sha256']},
            'warnings':['USER_DECLARED_SYNTHETIC_PRICES_NOT_MARKET_CERTIFICATION','SESSION_LEVEL_EVENT_ORDER_NOT_REAL_INTRADAY_PROOF',
                        'PERIOD_BUCKETS_ARE_OBSERVED_DECLARED_SESSIONS','NO_CAUSAL_EFFECT_OR_PROMOTION_APPROVAL']}
