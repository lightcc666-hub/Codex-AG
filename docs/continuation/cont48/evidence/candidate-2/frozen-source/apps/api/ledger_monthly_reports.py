"""Immutable local account month-to-date evidence, never execution approval.

A single valuation cannot manufacture a monthly return series. The report keeps
that distinction, including unpriced residual shares and unresolved liabilities.
"""
from __future__ import annotations
import json
import sqlite3
from datetime import date, datetime
from decimal import Decimal, localcontext
from typing import Literal
from fastapi import APIRouter, Request
from pydantic import Field, field_validator, model_validator
from .core import account_coordinator, db, digest, now
from .ledger import Input, DB_NAME, cents, money, canonical_symbol, fail

router = APIRouter()
TABLES = {'ledger_monthly_reports', 'ledger_monthly_observations', 'ledger_monthly_commands'}
MAX_BUNDLE_BYTES = 16 * 1024 * 1024


def apply_schema(c):
    statements = [
        'CREATE TABLE IF NOT EXISTS ledger_monthly_reports(id TEXT PRIMARY KEY,account_id TEXT NOT NULL REFERENCES accounts(id),month TEXT NOT NULL,payload TEXT NOT NULL,sha256 TEXT NOT NULL,created_at TEXT NOT NULL)',
        'CREATE TABLE IF NOT EXISTS ledger_monthly_observations(sequence INTEGER PRIMARY KEY AUTOINCREMENT,account_id TEXT NOT NULL REFERENCES accounts(id),report_id TEXT NOT NULL REFERENCES ledger_monthly_reports(id),payload TEXT NOT NULL,previous_hash TEXT NOT NULL,event_hash TEXT NOT NULL)',
        'CREATE TABLE IF NOT EXISTS ledger_monthly_commands(account_id TEXT NOT NULL REFERENCES accounts(id),business_key TEXT NOT NULL,request_sha256 TEXT NOT NULL,response_json TEXT NOT NULL,PRIMARY KEY(account_id,business_key))',
    ]
    for sql in statements:
        c.execute(sql)
    for table in sorted(TABLES):
        for action in ('UPDATE', 'DELETE'):
            c.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_no_{action.lower()} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,'append-only account report evidence'); END")


def validate_schema(c):
    # Match the registered schema, including keys, foreign keys and trigger body.
    # A trigger with the expected name but no protection is not a migration.
    expected = sqlite3.connect(':memory:')
    try:
        apply_schema(expected)
        for kind, name, sql in expected.execute("SELECT type,name,sql FROM sqlite_master WHERE type IN ('table','trigger') AND name NOT LIKE 'sqlite_%'"):
            row = c.execute('SELECT sql FROM sqlite_master WHERE type=? AND name=?',(kind,name)).fetchone()
            if not row or ' '.join(row[0].split()) != ' '.join(sql.split()):
                fail('LEDGER_MONTHLY_SCHEMA_INVALID', '账户月度证据结构或追加保护不匹配')
    finally:
        expected.close()


class Command(Input):
    business_key: str = Field(min_length=1, max_length=128)
    expected_head_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')


class Valuation(Input):
    symbol: str
    price_cny: str
    valuation_time: str
    status: Literal['DECLARED_CURRENT','STALE']

    @field_validator('symbol')
    @classmethod
    def symbol_valid(cls, value): return canonical_symbol(value)

    @field_validator('price_cny')
    @classmethod
    def price_valid(cls, value): return money(cents(value, positive=True))

    @field_validator('valuation_time')
    @classmethod
    def time_valid(cls, value):
        t = datetime.fromisoformat(value.replace('Z','+00:00'))
        if t.tzinfo is None: raise ValueError('估值时间须包含时区')
        return t.isoformat()


class MonthlyInput(Command):
    month: str = Field(pattern=r'^\d{4}-\d{2}$')
    as_of: date
    valuations: list[Valuation] = Field(default_factory=list, max_length=10000)
    source_evidence_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    synthetic: Literal[True]
    previous_report_id: str | None = Field(default=None,min_length=1,max_length=80)

    @model_validator(mode='after')
    def validate_period(self):
        if self.as_of.strftime('%Y-%m') != self.month:
            raise ValueError('截止日必须属于报告月份')
        if len({v.symbol for v in self.valuations}) != len(self.valuations):
            raise ValueError('估值证券重复')
        for v in self.valuations:
            from zoneinfo import ZoneInfo
            if datetime.fromisoformat(v.valuation_time).astimezone(ZoneInfo('Asia/Shanghai')).date() > self.as_of:
                raise ValueError('估值时间晚于报告截止日')
        return self


class ObservationInput(Input):
    business_key: str = Field(min_length=1, max_length=128)
    expected_observation_head: str = Field(pattern=r'^(?:[0-9a-f]{64})?$')
    report_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    outcome: Literal['OBSERVED','NEEDS_REVIEW']
    notes: str = Field(min_length=2, max_length=2000)


def _check_size(value):
    if len(json.dumps(value,ensure_ascii=False,allow_nan=False).encode()) > MAX_BUNDLE_BYTES:
        fail('LEDGER_REPORT_BUNDLE_LIMIT', '账户历史超过16MiB，拒绝截断证据', 413)


def _head(c, account_id):
    row = c.execute('SELECT event_hash FROM ledger_events WHERE account_id=? ORDER BY sequence DESC LIMIT 1',(account_id,)).fetchone()
    if not row: fail('ACCOUNT_NOT_FOUND','账户不存在',404)
    return row[0]


def _stored(c, account_id, body, kind):
    request_sha = digest({'kind':kind,'input':body.model_dump(mode='json')})
    row = c.execute('SELECT * FROM ledger_monthly_commands WHERE account_id=? AND business_key=?',(account_id,body.business_key)).fetchone()
    if row:
        if row['request_sha256'] != request_sha: fail('LEDGER_REPORT_KEY_CONFLICT','相同业务键对应不同报告命令')
        return json.loads(row['response_json']),request_sha
    return None,request_sha


def _remember(c,account_id,body,request_sha,result):
    c.execute('INSERT INTO ledger_monthly_commands VALUES(?,?,?,?)',(account_id,body.business_key,request_sha,json.dumps(result,ensure_ascii=False,sort_keys=True)))
    return result


def calculate_valuation(snapshot, values):
    account = snapshot['account']
    prices = {v['symbol']:v for v in values}
    quantities = {}
    for p in account['positions']:
        quantities[p['symbol']] = quantities.get(p['symbol'],0) + p['quantity']
    for p in account['unsettled_positions']:
        quantities[p['symbol']] = quantities.get(p['symbol'],0) + p['quantity']
    missing = sorted(s for s,q in quantities.items() if q and s not in prices)
    market = None if missing else sum(q*cents(prices[s]['price_cny'],positive=True) for s,q in quantities.items() if q)
    cash = cents(account['cash']); receivable = cents(account['receivables_cny']); liability = cents(account['liabilities_cny'])
    stale = sorted(s for s,q in quantities.items() if q and s in prices and prices[s]['status']=='STALE')
    nav = None if market is None else money(cash+market+receivable-liability)
    return {'cash_cny':money(cash),'frozen_cash_included_cny':account['frozen_cash'],
            'cash_receivables_cny':money(receivable),'confirmed_liabilities_cny':money(liability),
            'shares_including_undelivered_rights':quantities,'market_value_cny':None if market is None else money(market),
            'net_asset_value_cny':nav,
            'qualified_net_asset_value_cny':None if missing or stale else nav,
            'valuation_status':'UNKNOWN' if missing else 'STALE_ESTIMATE_ONLY' if stale else 'SYNTHETIC_DECLARED_CURRENT',
            'missing_prices':missing,'stale_symbols':stale,
            'valuation_basis':'USER_DECLARED_SYNTHETIC_NOT_MARKET_AUTHORIZATION','formula':'V=C+sum((delivered_q+undelivered_share_rights_q)*p)+cash_A-L'}


def calculate_period(payload):
    """Recompute a bounded declared-calendar, no-external-flow return chain."""
    month=payload['month'];end=payload['as_of'];start=month+'-01'
    protocol=payload['ledger_bundle']['snapshot']['protocol'];sessions=protocol['session_dates']
    points=[];current=payload;reasons=[]
    while current is not None:
        if len(points)>=32:fail('LEDGER_REPORT_CHAIN_LIMIT','月度链超过32层，不能截断')
        if current['account_id']!=payload['account_id'] or current['ledger_bundle']['snapshot']['protocol']!=protocol:
            fail('LEDGER_REPORT_ACCOUNT_MISMATCH','相邻报告账户或固定协议不同')
        points.append(current)
        prev=current.get('previous_report')
        if prev is None:break
        before=prev['snapshot']
        if before['as_of'] not in sessions or current['as_of'] not in sessions or sessions.index(current['as_of'])!=sessions.index(before['as_of'])+1:
            fail('LEDGER_REPORT_SESSION_GAP','前驱必须为固定日历中的紧邻上一会话；缺会话只能生成未完整报告')
        old=before['ledger_bundle']['snapshot']['ledger_events'];new=current['ledger_bundle']['snapshot']['ledger_events']
        if new[:len(old)]!=old:fail('LEDGER_REPORT_HEAD_NOT_ANCESTOR','前报告账户事实不是当前账本历史前缀')
        if any(e['event_type'] in {'INITIAL_TRANSFER','DEPOSIT','WITHDRAWAL','EXTERNAL_CASH_FLOW'} for e in new[len(old):]):
            reasons.append('EXTERNAL_FLOW_VALUATION_REQUIRED')
        current=before
    points.reverse()
    month_days=[d for d in sessions if start<=d<=end]
    month_indices=[sessions.index(d) for d in month_days]
    prior_day=sessions[month_indices[0]-1] if month_indices and month_indices[0]>0 else None
    observed={p['as_of']:p for p in points}
    if not prior_day or prior_day>=start or prior_day not in observed:reasons.append('PRE_MONTH_BASELINE_MISSING')
    if any(d not in observed for d in month_days):reasons.append('DECLARED_SESSION_VALUATION_MISSING')
    relevant=[p for p in points if (prior_day and p['as_of']==prior_day) or start<=p['as_of']<=end]
    if any(p['valuation']['qualified_net_asset_value_cny'] is None for p in relevant):reasons.append('VALUATION_UNKNOWN_OR_STALE')
    if any(p['valuation']['qualified_net_asset_value_cny'] is not None and Decimal(p['valuation']['qualified_net_asset_value_cny'])<=0 for p in relevant):reasons.append('NONPOSITIVE_NAV')
    result={'start':start,'end':end,'declared_session_count':len(month_days),'observed_session_count':sum(d in observed for d in month_days),
            'calendar_authority':'USER_DECLARED_SYNTHETIC_NOT_EXCHANGE_CERTIFIED','daily_return_series_complete':False,
            'completeness':'POINT_IN_TIME_MONTH_TO_DATE_ACCOUNT_EVIDENCE','monthly_return':None,'unit_nav':None,'maximum_drawdown':None,
            'return_status':'UNKNOWN','unknown_reasons':sorted(set(reasons)),'daily_returns':[],
            'method':'DECLARED_ADJACENT_SESSION_NO_EXTERNAL_FLOW_CHAIN','causal_effect':'NOT_ESTIMATED'}
    if reasons:return result
    with localcontext() as context:
        context.prec=50;unit=peak=Decimal(1);maximum=Decimal(0);daily=[]
        for previous,current in zip(relevant,relevant[1:]):
            before=Decimal(previous['valuation']['qualified_net_asset_value_cny']);after=Decimal(current['valuation']['qualified_net_asset_value_cny'])
            ratio=after/before;unit*=ratio;peak=max(peak,unit);maximum=max(maximum,1-unit/peak)
            daily.append({'session':current['as_of'],'net_return':format(ratio-1,'.12f')})
        future=[d for d in sessions if d>end]
        complete_month=bool(future and future[0][:7]!=month)
        result.update(daily_return_series_complete=True,completeness='COMPLETE_DECLARED_MONTH' if complete_month else 'MONTH_TO_DATE_COMPLETE_DECLARED_SESSIONS',
                      monthly_return=format(unit-1,'.12f'),unit_nav=format(unit,'.12f'),maximum_drawdown=format(maximum,'.12f'),
                      return_status='KNOWN_SYNTHETIC_NO_EXTERNAL_FLOW',daily_returns=daily)
    return result


def verify_monthly_report(payload, expected_sha256, *, depth=0):
    if depth >= 32: fail('LEDGER_REPORT_CHAIN_LIMIT','月度报告链超过32层，不能截断历史')
    from .ledger_lifecycle_replay import verify_lifecycle_bundle
    _check_size(payload)
    if digest(payload) != expected_sha256: fail('LEDGER_REPORT_HASH_MISMATCH','历史报告摘要不匹配')
    if set(payload) != {'format_version','account_id','month','as_of','source_evidence_sha256','valuations','ledger_bundle','valuation','period','previous_report','created_at','created_by','authority'}:
        fail('LEDGER_REPORT_SCHEMA_INVALID','历史报告字段不匹配')
    if payload['format_version'] != 'local-account-month-v1': fail('LEDGER_REPORT_SCHEMA_INVALID','历史报告版本未知')
    bundle = payload['ledger_bundle']
    verified = verify_lifecycle_bundle(bundle['snapshot'],bundle['expected_sha256'])
    if verified['status'] != 'VERIFIED_HISTORICAL_ACCOUNTING':
        fail('LEDGER_REPORT_ACCOUNTING_INVALID','账户历史重放未通过')
    if bundle['canonical_snapshot_json'] != json.dumps(bundle['snapshot'],ensure_ascii=False,sort_keys=True,separators=(',',':')):
        fail('LEDGER_REPORT_CANONICAL_MISMATCH','账户历史规范化内容不匹配')
    if payload['account_id'] != bundle['snapshot']['account']['id']:
        fail('LEDGER_REPORT_ACCOUNT_MISMATCH','报告账户不匹配')
    parsed = MonthlyInput.model_validate({'business_key':'historical-verification','expected_head_sha256':bundle['snapshot']['event_head_sha256'],
        'month':payload['month'],'as_of':payload['as_of'],'valuations':payload['valuations'],'source_evidence_sha256':payload['source_evidence_sha256'],'synthetic':True})
    days = [e['trade_date'] for e in bundle['snapshot']['ledger_events'] if e.get('trade_date')]
    if payload['as_of'] not in bundle['snapshot']['protocol']['session_dates'] or (days and payload['as_of'] < max(days)):
        fail('LEDGER_REPORT_SESSION_INVALID','报告截止不能早于已包含的账户业务事实')
    previous=payload['previous_report']
    if previous is not None:
        if set(previous)!={'snapshot','expected_sha256'}:fail('LEDGER_REPORT_SCHEMA_INVALID','前报告封套错误')
        verify_monthly_report(previous['snapshot'],previous['expected_sha256'],depth=depth+1)
    if payload['period'] != calculate_period(payload):
        fail('LEDGER_REPORT_PERIOD_MISMATCH','期间、完整性或复利声明不能独立重算')
    if payload['created_by']!='owner':fail('LEDGER_REPORT_AUTHORITY_INVALID','报告来源角色不匹配')
    if payload['valuation'] != calculate_valuation(bundle['snapshot'],[v.model_dump() for v in parsed.valuations]):
        fail('LEDGER_REPORT_VALUATION_MISMATCH','报告估值不能独立重算')
    if payload['authority'] != {'current_authority_restored':False,'live_authorized':False,'promotion_approved':False,'benchmark_qualification':'UNKNOWN'}:
        fail('LEDGER_REPORT_AUTHORITY_INVALID','历史报告不能恢复批准')
    return {'status':'VERIFIED_HISTORICAL_ACCOUNT_REPORT','expected_sha256':expected_sha256,**payload['authority']}


class VerifyInput(Input):
    snapshot: dict
    expected_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')


@router.post('/accounts/monthly-reports/verify')
def verify_report_input(body: VerifyInput):
    try:
        if body.snapshot.get('format_version') == 'local-account-month-history-v1':
            return verify_monthly_history(body.snapshot, body.expected_sha256)
        return verify_monthly_report(body.snapshot, body.expected_sha256)
    except (KeyError,TypeError,ValueError,OverflowError):
        fail('LEDGER_REPORT_SCHEMA_INVALID','月度历史字段或数值无效',422)


@router.post('/accounts/{account_id}/monthly-reports',status_code=201)
def create_report(account_id: str, body: MonthlyInput, request: Request):
    from .ledger_lifecycle_replay import build_lifecycle_bundle
    with account_coordinator(request.app.state.var_dir), db(request,DB_NAME) as c:
        validate_schema(c)
        old,key = _stored(c,account_id,body,'CREATE_REPORT')
        if old is not None: return old
        if _head(c,account_id) != body.expected_head_sha256: fail('LEDGER_HEAD_CONFLICT','账户事实已变化，请重新查看')
        bundle = build_lifecycle_bundle(c,account_id)
        account = bundle['snapshot']['account']; as_of = body.as_of.isoformat()
        if account.get('last_trade_date') and as_of < account['last_trade_date']:
            fail('HISTORICAL_SNAPSHOT_UNAVAILABLE','当前账户不能伪装过去截止余额')
        days = [e['trade_date'] for e in bundle['snapshot']['ledger_events'] if e.get('trade_date')]
        if days and as_of < max(days):fail('HISTORICAL_SNAPSHOT_UNAVAILABLE','当前账户含有晚于报告截止的业务事实')
        sessions = bundle['snapshot']['protocol']['session_dates']
        if as_of not in sessions: fail('LEDGER_REPORT_SESSION_INVALID','报告截止日不在固定模拟会话内')
        values = [v.model_dump() for v in body.valuations]
        previous_report = _report(c,account_id,body.previous_report_id) if body.previous_report_id else None
        previous = None if previous_report is None else {k:previous_report[k] for k in ('snapshot','expected_sha256')}
        payload = {'format_version':'local-account-month-v1','account_id':account_id,'month':body.month,'as_of':as_of,
                   'source_evidence_sha256':body.source_evidence_sha256,'valuations':values,'ledger_bundle':bundle,
                   'valuation':calculate_valuation(bundle['snapshot'],values),
                   'previous_report':previous,
                   'created_at':now(),'created_by':request.state.actor,
                   'authority':{'current_authority_restored':False,'live_authorized':False,'promotion_approved':False,'benchmark_qualification':'UNKNOWN'}}
        payload['period']=calculate_period(payload)
        sha = digest(payload); _check_size(payload)
        verify_monthly_report(payload,sha)
        report_id = 'amr_'+sha[:32]
        c.execute('INSERT INTO ledger_monthly_reports VALUES(?,?,?,?,?,?)',(report_id,account_id,body.month,json.dumps(payload,ensure_ascii=False,sort_keys=True),sha,payload['created_at']))
        return _remember(c,account_id,body,key,{'id':report_id,'account_id':account_id,'snapshot':payload,'expected_sha256':sha,'simulation':True,'mode':'LOCAL_ASYNC_SIMULATOR'})


@router.get('/accounts/{account_id}/monthly-reports')
def list_reports(account_id: str, request: Request):
    with db(request,DB_NAME) as c:
        validate_schema(c)
        return {'items':[{'id':r['id'],'month':r['month'],'created_at':r['created_at'],'sha256':r['sha256']} for r in c.execute('SELECT * FROM ledger_monthly_reports WHERE account_id=? ORDER BY created_at,id',(account_id,))],'simulation':True,'current_authority_restored':False}


def _report(c,account_id,report_id):
    r=c.execute('SELECT * FROM ledger_monthly_reports WHERE id=? AND account_id=?',(report_id,account_id)).fetchone()
    if not r:fail('LEDGER_REPORT_NOT_FOUND','账户月度报告不存在',404)
    payload=json.loads(r['payload']);verify_monthly_report(payload,r['sha256'])
    if report_id != 'amr_'+r['sha256'][:32] or payload['account_id']!=account_id or payload['month']!=r['month'] or payload['created_at']!=r['created_at']:
        fail('LEDGER_REPORT_ACCOUNT_MISMATCH','报告身份或索引与不可变事实不匹配')
    return {'id':report_id,'account_id':account_id,'snapshot':payload,'expected_sha256':r['sha256'],'simulation':True,'current_authority_restored':False}


@router.get('/accounts/{account_id}/monthly-reports/{report_id}')
def get_report(account_id: str,report_id: str,request: Request):
    with db(request,DB_NAME) as c:
        validate_schema(c);return _report(c,account_id,report_id)


@router.post('/accounts/{account_id}/monthly-reports/{report_id}/observations',status_code=201)
def observe_report(account_id: str,report_id: str,body: ObservationInput,request: Request):
    with account_coordinator(request.app.state.var_dir),db(request,DB_NAME) as c:
        validate_schema(c);old,key=_stored(c,account_id,body,'OBSERVE:'+report_id)
        if old is not None:return old
        report=_report(c,account_id,report_id)
        if body.report_sha256!=report['expected_sha256']:fail('LEDGER_REPORT_HASH_MISMATCH','报告摘要已不匹配')
        previous=c.execute('SELECT event_hash FROM ledger_monthly_observations WHERE account_id=? ORDER BY sequence DESC LIMIT 1',(account_id,)).fetchone()
        head=previous[0] if previous else ''
        if head!=body.expected_observation_head:fail('LEDGER_OBSERVATION_HEAD_CONFLICT','观察记录已变化')
        payload={'account_id':account_id,'report_id':report_id,'report_sha256':body.report_sha256,'outcome':body.outcome,'notes':body.notes,'actor':request.state.actor,'at':now(),'authority':'OBSERVATION_ONLY_NO_APPROVAL_OR_EXECUTION','previous_hash':head}
        sha=digest(payload)
        c.execute('INSERT INTO ledger_monthly_observations(account_id,report_id,payload,previous_hash,event_hash) VALUES(?,?,?,?,?)',(account_id,report_id,json.dumps(payload,ensure_ascii=False,sort_keys=True),head,sha))
        return _remember(c,account_id,body,key,{'observation':payload,'observation_head':sha,'current_authority_restored':False,'live_authorized':False})


@router.get('/accounts/{account_id}/monthly-observations')
def list_observations(account_id: str,request: Request):
    with db(request,DB_NAME) as c:
        snapshot=build_monthly_history(c,account_id)['snapshot']
        return {'items':snapshot['observations'],'observation_head':snapshot['observation_head'],
                'current_authority_restored':False,'live_authorized':False}


def verify_monthly_history(snapshot, expected_sha256):
    _check_size(snapshot)
    if digest(snapshot) != expected_sha256:
        fail('LEDGER_REPORT_HASH_MISMATCH','月度历史摘要不匹配')
    if set(snapshot) != {'format_version','account_id','reports','observations','observation_head','authority'} or snapshot['format_version']!='local-account-month-history-v1':
        fail('LEDGER_REPORT_SCHEMA_INVALID','月度历史结构不匹配')
    reports={}
    for item in snapshot['reports']:
        verify_monthly_report(item['snapshot'],item['expected_sha256'])
        if item['account_id']!=snapshot['account_id'] or item['snapshot']['account_id']!=snapshot['account_id'] or item['id'] in reports or item['id']!='amr_'+item['expected_sha256'][:32]:
            fail('LEDGER_REPORT_ACCOUNT_MISMATCH','月度历史重复或账户不匹配')
        reports[item['id']]=item['expected_sha256']
    head=''
    for item in snapshot['observations']:
        p=item['payload']
        if p['account_id']!=snapshot['account_id'] or p['previous_hash']!=head or digest(p)!=item['sha256'] or reports.get(p['report_id'])!=p['report_sha256']:
            fail('LEDGER_OBSERVATION_CHAIN_INVALID','观察证据链或历史报告关联不匹配')
        if p['authority']!='OBSERVATION_ONLY_NO_APPROVAL_OR_EXECUTION' or p['outcome'] not in ('OBSERVED','NEEDS_REVIEW') or p['actor']!='owner':
            fail('LEDGER_REPORT_AUTHORITY_INVALID','月度观察权限语义不匹配')
        head=item['sha256']
    if head!=snapshot['observation_head'] or snapshot['authority']!={'current_authority_restored':False,'live_authorized':False,'promotion_approved':False}:
        fail('LEDGER_OBSERVATION_CHAIN_INVALID','月度历史头或权限不匹配')
    return {'status':'VERIFIED_HISTORICAL_ACCOUNT_MONTH_HISTORY','reports':len(reports),'observations':len(snapshot['observations']),**snapshot['authority']}


def build_monthly_history(c,account_id):
    validate_schema(c);_head(c,account_id)
    reports=[_report(c,account_id,r[0]) for r in c.execute('SELECT id FROM ledger_monthly_reports WHERE account_id=? ORDER BY created_at,id',(account_id,))]
    observations=[]
    for row in c.execute('SELECT * FROM ledger_monthly_observations WHERE account_id=? ORDER BY sequence',(account_id,)):
        payload=json.loads(row['payload'])
        if payload['account_id']!=row['account_id'] or payload['report_id']!=row['report_id'] or payload['previous_hash']!=row['previous_hash']:
            fail('LEDGER_OBSERVATION_CHAIN_INVALID','观察记录索引与不可变事实不匹配')
        observations.append({'payload':payload,'sha256':row['event_hash']})
    snapshot={'format_version':'local-account-month-history-v1','account_id':account_id,'reports':reports,'observations':observations,
              'observation_head':observations[-1]['sha256'] if observations else '',
              'authority':{'current_authority_restored':False,'live_authorized':False,'promotion_approved':False}}
    sha=digest(snapshot);verify_monthly_history(snapshot,sha)
    result={'snapshot':snapshot,'canonical_snapshot_json':json.dumps(snapshot,ensure_ascii=False,sort_keys=True,separators=(',',':')),'expected_sha256':sha}
    _check_size(result)
    return result


@router.get('/accounts/{account_id}/monthly-history/bundle')
def monthly_history(account_id: str,request: Request):
    with db(request,DB_NAME) as c:
        return build_monthly_history(c,account_id)
