"""Explicit, bounded two-symbol synthetic virtual ledger. No broker transport.

Fixed entry and hold only: the mature portfolio kernel replays a checked prefix;
economic target and all stable ledger/fill/valuation prefixes must remain exact.
"""
import copy
from datetime import date, timedelta
import json
from pathlib import Path
import sys
from typing import Literal

from fastapi import APIRouter, Request

from . import paper_forward as paper
from .admission import coordinated_mutation
from .core import database, digest, after_commit
from .paper_daily import review_daily_materials
from .portfolio_engine import build_target, simulate_target, cents, money, aware, TZ, _context

router = APIRouter()
MAX_DAYS = 10
SCHEMA = {
    'paper_virtual_records': '''CREATE TABLE paper_virtual_records(
      id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('SESSION','DAY')),
      plan_id TEXT NOT NULL, session_id TEXT NOT NULL, business_date TEXT NOT NULL,
      previous_id TEXT, sha256 TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL,
      UNIQUE(session_id,business_date))''',
    'paper_virtual_no_update': "CREATE TRIGGER paper_virtual_no_update BEFORE UPDATE ON paper_virtual_records BEGIN SELECT RAISE(ABORT,'virtual ledger immutable'); END",
    'paper_virtual_no_delete': "CREATE TRIGGER paper_virtual_no_delete BEFORE DELETE ON paper_virtual_records BEGIN SELECT RAISE(ABORT,'virtual ledger immutable'); END"}
LIMITS = {'synthetic': True, 'real_runtime_enabled': False, 'effective_forward_days': 0,
          'broker_calls': 0, 'live_enabled': False, 'mode': 'LOCAL_SYNTHETIC_FIXED_ENTRY_HOLD'}


def require(ok, code, message='合成虚拟账本条件不满足，未提交', status=409):
    if not ok: paper.fail(code, message, status)


def schema(c):
    normalize = lambda value: ' '.join(value.lower().split())
    for name, sql in SCHEMA.items():
        row = c.execute('SELECT sql FROM sqlite_master WHERE name=?', (name,)).fetchone()
        require(row is not None and row[0] and normalize(row[0]) == normalize(sql), 'PAPER_VIRTUAL_SCHEMA', status=503)
    require({r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='paper_virtual_records'")} == set(SCHEMA) - {'paper_virtual_records'}, 'PAPER_VIRTUAL_SCHEMA', status=503)


def init_db(var):
    with database(var) as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE name='paper_virtual_records'").fetchone():
            for sql in SCHEMA.values(): c.execute(sql)
        schema(c)


def identity():
    return digest({name: digest(Path(__file__).with_name(name).read_bytes()) for name in (
        'paper_virtual.py', 'paper_daily.py', 'paper_forward.py', 'portfolio_engine.py',
        'portfolio_actions.py', 'core.py', 'reference_data.py', 'raw_normalization.py', 'data_continuity.py',
        'paper_ledger_commit.py', 'paper_engine_input.py')})


def get(c, identifier):
    schema(c)
    row = c.execute('SELECT * FROM paper_virtual_records WHERE id=?', (identifier,)).fetchone()
    require(row is not None, 'PAPER_VIRTUAL_NOT_FOUND', status=404)
    require(len(row['content']) <= paper.MAX_RECORD_BYTES, 'PAPER_VIRTUAL_INTEGRITY')
    try: content = json.loads(row['content'])
    except ValueError: paper.fail('PAPER_VIRTUAL_INTEGRITY', '虚拟账本内容损坏')
    require(isinstance(content, dict) and row['sha256'] == digest(content)
        and identifier == ('pvs_' if row['kind'] == 'SESSION' else 'pvd_') + row['sha256'][:24]
        and content.get('plan_id') == row['plan_id'], 'PAPER_VIRTUAL_INTEGRITY')
    if row['kind'] == 'DAY':
        require(content['session_id'] == row['session_id'] and content['business_date'] == row['business_date']
                and content['previous_id'] == row['previous_id'], 'PAPER_VIRTUAL_INTEGRITY')
    else:
        require(row['session_id'] == identifier and row['business_date'] == '' and row['previous_id'] is None, 'PAPER_VIRTUAL_INTEGRITY')
    return {**dict(row), 'content': content}


def store(c, kind, content):
    schema(c)
    sha = digest(content); identifier = ('pvs_' if kind == 'SESSION' else 'pvd_') + sha[:24]
    if c.execute('SELECT 1 FROM paper_virtual_records WHERE id=?', (identifier,)).fetchone():
        return {**get(c, identifier), 'duplicate': True}
    raw = json.dumps(content, ensure_ascii=True, allow_nan=False, sort_keys=True)
    count, size = paper.storage_usage(c)
    require(len(raw) <= paper.MAX_RECORD_BYTES and count < paper.MAX_RECORDS and size + len(raw) <= paper.MAX_TOTAL_BYTES,
            'PAPER_PREPARATION_CAPACITY', '准备及虚拟账本共用容量不足，未提交')
    c.execute('INSERT INTO paper_virtual_records VALUES(?,?,?,?,?,?,?,?,?)', (identifier, kind, content['plan_id'],
        identifier if kind == 'SESSION' else content['session_id'], content.get('business_date', ''),
        content.get('previous_id'), sha, raw, paper.clock()))
    return {**get(c, identifier), 'duplicate': False}


def history(c, plan_id, session_id):
    session = get(c, session_id)
    require(session['kind'] == 'SESSION' and session['plan_id'] == plan_id, 'PAPER_VIRTUAL_NOT_FOUND', status=404)
    ids = [r[0] for r in c.execute("SELECT id FROM paper_virtual_records WHERE session_id=? AND kind='DAY' ORDER BY business_date", (session_id,))]
    require(len(ids) <= MAX_DAYS, 'PAPER_VIRTUAL_INTEGRITY')
    records = [get(c, i) for i in ids]
    for i, record in enumerate(records):
        require(record['plan_id'] == plan_id and record['business_date'] == session['content']['sessions'][i]
            and record['previous_id'] == (records[i-1]['id'] if i else None), 'PAPER_VIRTUAL_PREFIX')
    return session, records


def synthetic_materials(var, plan):
    require(sys.platform == 'linux', 'PAPER_VIRTUAL_PLATFORM_UNVERIFIED', status=503)
    materials = paper.bound_materials(var, plan)
    require(materials['source']['spec']['synthetic'] is True and materials['reference']['synthetic'] is True
        and materials['source']['spec']['license'] == 'synthetic-engineering-only'
        and materials['rules'].get('provenance') == 'SYNTHETIC_ASSUMPTION',
        'PAPER_VIRTUAL_SYNTHETIC_ONLY', '真实材料不得进入此合成虚拟账本', 403)
    return materials


class SessionInput(paper.Strict):
    assertion: Literal['SELF_AUTHORED_SYNTHETIC_VIRTUAL_FUNDS_ONLY']
    end_date: date


@router.post('/paper-forward-plans/{plan_id}/simulations', status_code=201)
@coordinated_mutation
def create_session(plan_id: str, body: SessionInput, request: Request):
    paper.owner(request); var = request.app.state.var_dir
    with database(var) as c: plan = paper.read(c, plan_id, 'PLAN')
    materials = synthetic_materials(var, plan); spec = plan['content']['spec']
    start = date.fromisoformat(spec['planned_start_date']); end = body.end_date
    require(1 <= (end-start).days <= 31, 'PAPER_VIRTUAL_WINDOW')
    calendar = {(r['exchange'], r['date']): r for r in materials['reference']['calendar']}
    sessions = []; initial_cutoff = aware(str(start) + 'T18:00:00+08:00')
    for offset in range((end-start).days+1):
        day = str(start + timedelta(days=offset)); pair = [calendar.get((e, day)) for e in ('SH', 'SZ')]
        require(all(pair) and all(aware(r['available_at']) <= initial_cutoff for r in pair)
                and pair[0]['is_open'] == pair[1]['is_open'], 'PAPER_VIRTUAL_CALENDAR')
        if pair[0]['is_open']: sessions.append(day)
    require(2 <= len(sessions) <= MAX_DAYS and sessions[0] == str(start) and sessions[-1] == str(end), 'PAPER_VIRTUAL_WINDOW')
    _, _, _, rule_for, _ = _context(materials['reference'], materials['rules'], initial_cutoff)
    for day in sessions:
        for symbol in spec['symbols']: rule_for(symbol, day)
    content = {'plan_id': plan_id, 'request': body.model_dump(mode='json'), 'sessions': sessions,
        'code_sha256': identity(), 'bindings': materials['bindings'], 'strategy': 'FIXED_EQUAL_WEIGHT_ENTRY_THEN_HOLD_V1',
        'no_rebalance_or_exit_or_external_flows': True, **LIMITS}
    with database(var) as c: return store(c, 'SESSION', content)


def economic_target(target):
    value = copy.deepcopy(target); value.pop('portfolio_id')
    value['input_hashes'].pop('rows')
    for order in value['orders']: order.pop('order_id')
    return value


def canonical_report(report, target, session_id):
    """Map every engine reference, retaining an auditable original result hash."""
    mapping = {target['portfolio_id']: 'pv_target_' + digest([session_id, economic_target(target)])[:24]}
    for i, order in enumerate(target['orders']):
        mapping[order['order_id']] = 'pv_order_' + digest([session_id, i, {k:v for k,v in order.items() if k!='order_id'}])[:24]
    for i, event in enumerate(report['ledger']):
        payload = {k:v for k,v in event.items() if k!='event_id'}
        if payload['order_id'] is not None:
            require(payload['order_id'] in mapping, 'PAPER_ENGINE_REFERENCE')
            payload['order_id'] = mapping[payload['order_id']]
        mapping[event['event_id']] = 'pv_event_' + digest([session_id, i, payload])[:24]
    for fill in report['fills']:
        require(fill['ledger_event_id'] in mapping and fill['order_id'] in mapping, 'PAPER_ENGINE_REFERENCE')
        mapping[fill['fill_id']] = 'pv_fill_' + digest([session_id, mapping[fill['ledger_event_id']]])[:24]
    for lot in report.get('account_lots', []):
        require(any(lot['lot_id'] == order['order_id'] + '_' + lot['acquired_date'] for order in target['orders']), 'PAPER_ENGINE_REFERENCE')
        order = next(o for o in target['orders'] if lot['lot_id'] == o['order_id'] + '_' + lot['acquired_date'])
        mapping[lot['lot_id']] = 'pv_lot_' + digest([session_id, mapping[order['order_id']], lot['acquired_date']])[:24]
    def replace(value):
        if isinstance(value, dict): return {k:replace(v) for k,v in value.items()}
        if isinstance(value, list): return [replace(v) for v in value]
        if isinstance(value, str):
            if value in mapping: return mapping[value]
            require(not value.startswith(('target_', 'pe_', 'fill_pe_')), 'PAPER_ENGINE_REFERENCE')
        return value
    return replace(report), mapping


def bind_report_timing(report, target, reviewed, clocks):
    """Bind locally reviewed timing; a close-price estimate is not an execution."""
    days = []
    for materials, rows in reviewed:
        check = materials['daily_check']; day = check['request']['business_date']
        by_symbol = {row['symbol']:row for row in rows}
        days.append({'business_date':day, 'run_id':check['run']['id'],
            'published_dataset_id':check['run']['publication_dataset_id'],
            'material_proof_sha256':digest({'daily_check':check, 'rows_sha256':digest(rows)}),
            'source_review':check['source_review'], 'receipts':check['receipts'],
            'input_cutoff_at':check['decision_cutoff'], 'evaluation_requested_at':clocks[day],
            'use':'INITIAL_FIXED_SIGNAL' if not days else 'RETROSPECTIVE_FILL_AND_VALUATION_NO_NEW_SIGNAL',
            'rows':[{**value, 'canonical_row_sha256':digest(by_symbol[value['symbol']])}
                    for value in check['timing']['rows']]})
    decision = target['decision_time']; initial = days[0]
    report['timing_contract'] = {'schema':'paper-virtual-timing-v1', 'decision_asof':decision,
        'signal_day_evidence_sha256':digest(initial), 'strategy_decisions':1,
        'execution_time_kind':'DAILY_CLOSE_PRICE_REFERENCE_NOT_ACTUAL_EXECUTION',
        'recorded_at_cutoff_kind':'INPUT_ELIGIBILITY_CUTOFF_NOT_RECORDING_OR_COMMIT_TIME',
        'evaluation_requested_at_kind':'HANDLER_START_NOT_COMPLETION_OR_COMMIT',
        'provider_first_availability_verified':False, 'actual_execution_proven':False,
        'real_forward_day_credit':0,
        'disclosure_zh':'首日盘后冻结一次建仓目标；后续使用当日收盘价及全日成交量事后估算。'
            'execution_time 只是模拟收盘价归属时点，不是实际成交、报单或当时已可取得数据的证明。'
            'recorded_at_cutoff 是输入截止；evaluation_requested_at 是请求处理开始时刻，不是计算完成或提交时刻。'
            '声明可用时间未经供应商认证；本机接收回执不证明历史首次可用时间。合成测试不增加真实观察日。'}
    report['daily_input_timing'] = days
    for fill in report['fills']:
        matches = [value for value in days if value['business_date'] == fill['date']]
        require(len(matches) == 1, 'PAPER_TIMING_BINDING')
        evidence = matches[0]
        inputs = [value for value in evidence['rows'] if value['symbol'] == fill['symbol']]
        require(len(inputs) == 1, 'PAPER_TIMING_BINDING')
        row = inputs[0]; cutoff = aware(evidence['input_cutoff_at']); execution = aware(fill['execution_time'])
        require(aware(decision) < execution and aware(row['effective_available_at']) <= cutoff
            and cutoff <= aware(evidence['evaluation_requested_at'])
            and aware(fill['recorded_at_cutoff']) == cutoff, 'PAPER_TIMING_BINDING')
        fill['timing_evidence'] = {'kind':'DAILY_CLOSE_PRICE_REFERENCE_NOT_ACTUAL_EXECUTION',
            'modelled_execution_at':fill['execution_time'], 'actual_execution_at':None,
            'decision_asof':decision, 'input_cutoff_at':evidence['input_cutoff_at'],
            'evaluation_requested_at':evidence['evaluation_requested_at'],
            'input_row':row, 'day_evidence_sha256':digest(evidence),
            'input_available_after_modelled_execution':aware(row['effective_available_at']) > execution}


def compute(session, plan, reviewed, records, observed_at):
    from . import paper_engine_input as inputs
    frozen = inputs.freeze(session, plan, reviewed, records, observed_at)
    # Compute from the very bytes bound to DAY, never from the caller's mutable
    # originals after hashing. The old engine remains strictly synthetic-only.
    return {**_compute(**inputs.decode(frozen)), 'engine_input_binding': inputs.binding(frozen)}


def _compute(session, plan, reviewed, records, observed_at):
    require(all(m['source']['spec']['synthetic'] is True and m['reference']['synthetic'] is True
                and m['source']['spec']['license'] == 'synthetic-engineering-only'
                and m['rules'].get('provenance') == 'SYNTHETIC_ASSUMPTION' for m, _ in reviewed),
            'PAPER_VIRTUAL_SYNTHETIC_ONLY', '真实材料不得进入此合成虚拟账本', 403)
    spec = plan['content']['spec']; configuration = session['content']; sid = session['id']
    rows = [r for _, values in reviewed for r in values]
    rows = [dict(r, available_at=max(aware(r['available_at']), aware(r['ingested_at'])).isoformat()) for r in rows]
    first_at = records[0]['content']['observed_at'] if records else observed_at
    first_day = configuration['sessions'][0]; day = rows[-1]['date']
    materials = reviewed[0][0]
    batch = {'batch_id': sid + '-fixed-entry', 'synthetic': True, 'decision_time': first_at,
             'rows': [{'symbol': s, 'score': 0} for s in spec['symbols']]}
    account = {'id': sid, 'version': 1, 'as_of': first_at, 'cash_cny': spec['initial_cash'], 'frozen_cash_cny': '0.00', 'lots': []}
    target = build_target(batch, paper.policy(spec, configuration['request']['end_date']), account, rows,
                          materials['reference'], materials['rules'])
    economic = economic_target(target)
    if records: require(economic == records[0]['content']['economic_target'], 'PAPER_ECONOMIC_TARGET_CHANGED')
    clocks = {r['business_date']:r['content']['observed_at'] for r in records}; clocks[day] = observed_at
    if not records:
        cash = cents(spec['initial_cash'])
        event = {'event_type':'INITIAL_CASH','date':first_day,'symbol':None,'quantity_delta':0,
            'cash_delta_cents':cash,'cash_delta_cny':money(cash),'order_id':None,'fee_components_cents':{},
            'currency':'CNY','mode':'HISTORICAL_RESEARCH','receivable_cash_delta_cents':0,
            'receivable_share_delta':{},'external_flow_cents':0,'event_id':'pe_initial_placeholder'}
        checkpoint = {'checkpoint_type':'INITIAL','date':first_day,'as_of':aware(first_at).isoformat(),
            'ledger_event_count':1,'cash_cents':cash,'positions':[{'symbol':p['symbol'],'quantity':0,
                'mark_cents':cents(p['reference_price_cny'])} for p in target['positions']],
            'receivable_cash_cents':0,'receivable_shares':{},'nav_cents':cash,'valuation_status':'CURRENT','flow_id':None,'external_flow_cents':0}
        report = {'status':'AWAIT_NEXT_SESSION','target_id':target['portfolio_id'], 'ledger':[event],
            'fills':[], 'orders':[dict(o, filled_quantity=0, remaining_quantity=o['quantity'], status='PENDING', fee_cny='0.00', blocks=[]) for o in target['orders']],
            'valuation_checkpoints':[checkpoint], 'nav':[], 'account_lots':[],
            'metrics':{'initial_nav_cny':money(cash),'final_nav_cny':money(cash),'total_fees_cny':'0.00'},
            'strict_valuation_eligible':False,'warnings':['INITIAL_INTENT_ONLY_NO_FILL','SYNTHETIC_UNVERIFIED_ACTION_COVERAGE']}
    else:
        report = simulate_target(target, rows, materials['reference'], materials['rules'], day, observation_clock_overrides=clocks)
    original_sha = digest(report); report, mapping = canonical_report(report, target, sid)
    bind_report_timing(report, target, reviewed, clocks)
    if records:
        prior = records[-1]['content']['report']
        for key in ('ledger','fills','valuation_checkpoints','nav','account_lots','daily_input_timing'):
            require(report[key][:len(prior[key])] == prior[key], 'PAPER_HISTORICAL_PREFIX_CHANGED')
    cash = sum(e['cash_delta_cents'] for e in report['ledger']); quantities = {s:0 for s in spec['symbols']}
    for event in report['ledger']:
        if event['symbol']: quantities[event['symbol']] += event['quantity_delta']
    latest = report['valuation_checkpoints'][-1]
    require(cash == latest['cash_cents'] and quantities == {p['symbol']:p['quantity'] for p in latest['positions']}
        and cash + sum(p['quantity']*p['mark_cents'] for p in latest['positions']) == latest['nav_cents'], 'PAPER_RECONCILIATION_FAILED')
    return {'report':report, 'report_sha256':digest(report), 'engine_report_sha256':original_sha,
        'engine_identity_mapping':mapping, 'economic_target':economic,
        'reconciliation':{'status':'EXACT_CENTS_AND_SHARES','cash_cents':cash,'quantities':quantities,'nav_cents':latest['nav_cents']}}


class DayInput(paper.DailyCheckInput):
    purpose: Literal['DAILY_REVIEW'] = 'DAILY_REVIEW'
    expected_previous_id: str | None = None


def material_prefix(var, plan, requests, checked_at):
    materials = synthetic_materials(var, plan); result = []
    for body in requests:
        daily_request = {k:body[k] for k in ('run_id','business_date','purpose')}
        check, rows = review_daily_materials(var, plan, daily_request, checked_at)
        require(check['material_checks'] == 'ENGINEERING_CHECKS_PASSED', 'PAPER_VIRTUAL_DAILY_BLOCKED',
                '每日材料未通过：' + ','.join(check['issues']))
        require(check['run']['status'] == 'PUBLISHED', 'PAPER_VIRTUAL_PUBLISHED_DAY_REQUIRED',
                '逐日账本仅消费已完成发表的日快照；待发布材料仍可独立审查')
        result.append(({**materials, 'daily_check':check}, rows))
    return result


def proof(reviewed):
    return [{'daily_check':m['daily_check'], 'rows_sha256':digest(rows)} for m,rows in reviewed]


def _fault(stage):
    """Test-only process fault seam; never configured through API or environment."""


@router.post('/paper-forward-plans/{plan_id}/simulations/{session_id}/days', status_code=201)
@coordinated_mutation
def advance(plan_id: str, session_id: str, body: DayInput, request: Request):
    paper.owner(request); var = request.app.state.var_dir; checked_at = paper.clock(); submitted = body.model_dump(mode='json')
    with database(var) as c:
        plan = paper.read(c, plan_id, 'PLAN'); session, records = history(c, plan_id, session_id)
    require(session['content']['code_sha256'] == identity(), 'PAPER_VIRTUAL_CODE_CHANGED')
    old = next((r for r in records if r['business_date'] == submitted['business_date']), None)
    if old:
        require(old['content']['request'] == submitted, 'PAPER_VIRTUAL_DAY_CONFLICT')
        reviewed = material_prefix(var, plan, [r['content']['request'] for r in records], checked_at)
        require(proof(reviewed) == [r['content']['material_proof'] for r in records], 'PAPER_VIRTUAL_MATERIAL_CHANGED')
        return {**old, 'duplicate':True, 'historical_result_not_new_run':True, **LIMITS}
    require(len(records) < len(session['content']['sessions'])
        and submitted['business_date'] == session['content']['sessions'][len(records)], 'PAPER_VIRTUAL_MISSING_OR_OUT_OF_ORDER_DAY')
    require(submitted['expected_previous_id'] == (records[-1]['id'] if records else None), 'PAPER_VIRTUAL_HEAD_CONFLICT')
    require(submitted['business_date'] == aware(checked_at).astimezone(TZ).date().isoformat(), 'PAPER_VIRTUAL_SAME_DAY_ONLY')
    requests = [r['content']['request'] for r in records] + [submitted]
    reviewed = material_prefix(var, plan, requests, checked_at); evidence = proof(reviewed)
    require(evidence[:-1] == [r['content']['material_proof'] for r in records], 'PAPER_VIRTUAL_MATERIAL_CHANGED')
    computed = compute(session, plan, reviewed, records, checked_at)
    content = {'plan_id':plan_id,'session_id':session_id,'business_date':submitted['business_date'],
        'previous_id':submitted['expected_previous_id'],'request':submitted,'observed_at':checked_at,
        'material_proof':evidence[-1], 'code_sha256':identity(), **computed, **LIMITS}
    from .paper_ledger_commit import append_day
    with database(var) as c:
        result = append_day(c, var, plan, session, records, requests, evidence, content, checked_at)
        _fault('before_commit')
        after_commit(var, lambda: _fault('after_commit'))
    return {**result, **LIMITS}


@router.get('/paper-forward-plans/{plan_id}/simulations/{session_id}')
def report(plan_id: str, session_id: str, request: Request):
    with database(request.app.state.var_dir) as c:
        session, records = history(c, plan_id, session_id)
    return {'session':session, 'days':records, 'latest':records[-1] if records else None,
        'history_not_current_permission':True, 'retry_semantics':'SAME_KEY_REPLAYS_HISTORY_NEW_KEY_REVALIDATES', **LIMITS}
