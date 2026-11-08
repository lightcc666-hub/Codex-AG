"""Bounded component scaling from actual synthetic API preparation; no publishing.

Use a NEW private /tmp output and the external resource monitor. The API creates
the dataset/model/protocol; subsequent calls measure the unchanged engine and
production input encoder in memory, not a managed-session or broker run.
"""
import argparse
import copy
from datetime import date, timedelta
from decimal import Decimal
import hashlib
import json
import math
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from apps.api.core import database, digest
from apps.api.data import DatasetImport, load_rows
from apps.api.main import create_app
from apps.api import shadow_runtime as runtime, shadow_inputs as inputs
from apps.api.shadow_engine import advance_shadow
from apps.api.workbench_writer import RuntimeWriter
from tests import test_walkforward_portfolio_research as prep
from tests.test_shadow_runtime import prepare_shadow
from tests.test_portfolio_research import ok

CASES = {
    'flat3_h62': (3, 62, False),
    'rotate3_h62': (3, 62, True),
    'rotate6_h62': (6, 62, True),
    'rotate12_h62': (12, 62, True),
    'flat3_h252': (3, 252, False),
    'rotate3_h252': (3, 252, True),
    'rotate3_h500': (3, 500, True),
    'rotate12_h252': (12, 252, True),
}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode()


def describe(payload):
    raw = canonical(payload)
    assert len(raw) <= 8 * 1024 * 1024, 'measurement allocation stop'
    nodes = 0
    maximum = 0
    stack = [(payload, 0)]
    while stack:
        obj, depth = stack.pop(); nodes += 1; maximum = max(maximum, depth)
        if isinstance(obj, dict): stack.extend((v, depth + 1) for v in obj.values())
        elif isinstance(obj, list): stack.extend((v, depth + 1) for v in obj)
    sizes = {k: len(canonical(v)) for k, v in payload.items()}
    previous = payload.get('previous')
    nested = {k: len(canonical(v)) for k, v in previous.items()} if previous else {}
    return {'bytes': len(raw), 'nodes': nodes, 'depth': maximum,
            'fields': sizes, 'previous_fields': nested,
            'previous_report_fields': {k: len(canonical(v)) for k, v in (previous.get('report') or {}).items()} if previous else {},
            'sha256': hashlib.sha256(raw).hexdigest()}


def generated(original, symbols, history, rotating):
    value = original().model_dump(mode='json')
    template = value['rows'][0]
    day = date(2024, 1, 2); dates = []
    while len(dates) < history + 60:
        if day.weekday() < 5: dates.append(str(day))
        day += timedelta(days=1)
    names = ['SH.' + str(600000 + n) for n in range(symbols)]
    rows = []
    previous = {s: 10.0 + n * .01 for n, s in enumerate(names)}
    for i, day in enumerate(dates):
        for n, symbol in enumerate(names):
            price = round(10.0 + n * .01 +
                          (.08 * math.sin(2 * math.pi * (i / 8 + n / symbols)) if rotating else 0), 2)
            row = copy.deepcopy(template)
            row.update(symbol=symbol, date=day, open=price, close=price,
                       high=round(price + .05, 2), low=round(price - .05, 2),
                       volume=1000000, available_at=day + 'T15:05:00+08:00',
                       price_type='raw', company_action='NONE', trade_status='TRADING',
                       limit_up_price=str(round(previous[symbol] * 1.1, 2)),
                       limit_down_price=str(round(previous[symbol] * .9, 2)))
            if row.get('event_time') is not None: row['event_time'] = day + 'T15:00:00+08:00'
            rows.append(row); previous[symbol] = price
    value.update(name='SELF_AUTHORED_CAPACITY_FIXTURE', source='SELF_AUTHORED_SCALE_ONLY',
                 license='SELF_AUTHORED_SYNTHETIC_ONLY', synthetic=True, rows=rows)
    return DatasetImport.model_validate(value)


def prepare(out, spec, *, probe=None):
    with RuntimeWriter(out / 'runtime'), pytest.MonkeyPatch.context() as patch:
        app = create_app(out / 'runtime')
        with TestClient(app) as client:
            client.headers['Authorization'] = 'Bearer ' + app.state.tokens['owner']
            original = prep.demo_payload
            patch.setattr(prep, 'demo_payload', lambda: generated(original, *spec))
            f = prepare_shadow(client, app, patch)
            with database(app.state.var_dir) as c:
                s = runtime.strategy(c, f['strategy']['id'])
                policy = copy.deepcopy(s['content']['policy'])
            policy.update(id='scale-top-one', top_n=1, max_weight='1', cash_buffer='0.1')
            policy = ok(client, '/portfolio-policies', policy)
            history = spec[1]
            config = {**f['config'], 'policy_id': policy['id'],
                      'input_capture': 'FROZEN_PACKED_V2', 'compute_mode': 'SESSION_SYNTHETIC',
                      'daily_schedule': {**f['config']['daily_schedule'],
                                         'start_date': f['dates'][history],
                                         'end_date': f['dates'][history + 59], 'max_sessions': 60}}
            strategy = ok(client, '/shadow-strategies', config)
            with database(app.state.var_dir) as c:
                s = runtime.strategy(c, strategy['id']); a = runtime.account(c, f['account']['id'])
                frozen, _ = runtime._frozen_state(s, a, f['dates'][history] + 'T16:00:00+08:00')
            rows = load_rows(app.state.var_dir, f['data']['id'], include_revisions=False)
            if probe is not None:
                probe(client, app, f, config, strategy, frozen, rows)
            return frozen, rows, f['dates'][history:history + 60], strategy['id']


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--case', choices=CASES, required=True)
    parser.add_argument('--sessions', type=int, choices=(10, 60), required=True)
    parser.add_argument('--confirm-synthetic', action='store_true', required=True)
    args = parser.parse_args(); out = args.output.absolute()
    if out.exists() or out.is_symlink() or not out.is_relative_to('/tmp') or not out.parent.resolve().is_relative_to('/tmp'):
        parser.error('new private /tmp output required')
    out.mkdir(mode=0o700); start = time.monotonic(); observations = []
    try:
        frozen, rows, dates, strategy = prepare(out, CASES[args.case])
        previous = None
        for number, day in enumerate(dates[:args.sessions], 1):
            incoming = [r for r in rows if r['date'] <= day] if previous is None else [r for r in rows if r['date'] == day]
            payload = {'frozen': frozen, 'accepted_rows': previous['accepted_rows'] if previous else [],
                       'accepted_batches': previous['accepted_batches'] if previous else [],
                       'new_rows': incoming, 'session_date': day, 'server_decision_at': day + 'T16:01:00+08:00',
                       'mode': 'BACKFILL', 'previous': previous}
            facts = describe(payload); tick = time.monotonic()
            try:
                inputs.encode(payload)
            except HTTPException as exc:
                facts.update(session=number, status='ENCODER_BLOCKED', code=exc.detail['code'])
                observations.append(facts)
                with (out / 'samples.jsonl').open('a') as h: h.write(json.dumps(facts) + '\n')
                break
            result = advance_shadow(**payload)
            assert result['reconciliation']['status'] == 'EXACT' and result['effective_forward_days'] == 0
            if previous:
                assert result['canonical_ledger'][:len(previous['canonical_ledger'])] == previous['canonical_ledger']
                assert result['canonical_fills'][:len(previous['canonical_fills'])] == previous['canonical_fills']
            assert len({x['fill_id'] for x in result['canonical_fills']}) == len(result['canonical_fills'])
            notional = sum((Decimal(x['notional_cny']) for x in result['canonical_fills']), Decimal('0'))
            facts.update(session=number, status='COMPUTED', seconds=time.monotonic() - tick,
                         fills=len(result['canonical_fills']), ledger_events=len(result['canonical_ledger']),
                         cumulative_buy_plus_sell_notional_cny=str(notional),
                         gross_notional_over_initial_cash=str(notional / Decimal(frozen['account']['cash_cny'])),
                         result_bytes=len(canonical(result)), result_sha256=digest(result), real_forward_days=0)
            observations.append(facts); previous = result
            with (out / 'samples.jsonl').open('a') as h: h.write(json.dumps(facts) + '\n')
            print(json.dumps({k: facts[k] for k in ('session', 'status', 'bytes', 'nodes', 'fills', 'seconds')}), flush=True)
        summary = {'case': args.case, 'symbols': CASES[args.case][0], 'initial_history': CASES[args.case][1],
                   'rotating_prices': CASES[args.case][2], 'planned_sessions': args.sessions,
                   'computed_sessions': sum(x['status'] == 'COMPUTED' for x in observations),
                   'last': observations[-1], 'elapsed_seconds': time.monotonic() - start,
                   'actual_api_preparation': True, 'daily_scope': 'UNCHANGED_ENGINE_AND_ENCODER_COMPONENT_ONLY',
                   'managed_daily_runs_started': 0, 'real_forward_days': 0, 'production_limits_changed': False}
        (out / 'result.json').write_text(json.dumps(summary, indent=2) + '\n'); print(json.dumps(summary), flush=True)
    except BaseException as exc:
        (out / 'failure.json').write_text(json.dumps({'exception': type(exc).__name__, 'message': str(exc)[:1000],
                                                    'computed_sessions': len(observations), 'elapsed_seconds': time.monotonic() - start}, indent=2) + '\n')
        raise


if __name__ == '__main__': main()
