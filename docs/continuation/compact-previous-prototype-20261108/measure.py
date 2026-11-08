"""Continue an already closed SELF_AUTHORED 37-session scene in RAM only.

No SQLite connection to the old path, no old WAL/SHM changes, no archive copy.
This is an engine oracle/projection experiment, never API admission or recovery.
Run under the task's external resource monitor, with a new /tmp output path.
"""
import argparse
import copy
from datetime import datetime, timedelta
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('prototype', HERE / 'prototype.py')
p = importlib.util.module_from_spec(spec); spec.loader.exec_module(p)
from fastapi import HTTPException
import pyarrow.parquet as pq
from apps.api import shadow_runtime as runtime


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def snapshot(scene):
    result = {}
    for path in scene.rglob('*'):
        if path.is_file():
            assert not path.is_symlink()
            before = path.stat(); content = path.read_bytes(); after = path.stat()
            assert (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) == (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
            result[str(path.relative_to(scene))] = {'dev': before.st_dev, 'ino': before.st_ino,
                'size': before.st_size, 'mtime_ns': before.st_mtime_ns, 'sha256': p.sha(content)}
    return result


def no_holders(scene):
    holders = []; unreadable = []
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit() or int(proc.name) == os.getpid(): continue
        try:
            fds = list((proc/'fd').iterdir())
        except FileNotFoundError: continue
        except PermissionError:
            unreadable.append(proc.name); continue
        for fd in fds:
            try: target = os.readlink(fd)
            except FileNotFoundError: continue
            except PermissionError:
                unreadable.append(proc.name); continue
            if target.startswith(str(scene)+'/'): holders.append([proc.name, target])
    assert not holders and not unreadable, {'holders': holders, 'unreadable_pids': unreadable}


def memory_connection(path):
    assert not path.is_symlink() and path.stat().st_size <= 64*1024*1024
    wal = Path(str(path)+'-wal'); assert not wal.exists() or wal.stat().st_size == 0
    raw = bytearray(path.read_bytes()); assert raw[:16] == b'SQLite format 3\x00'
    raw[18:20] = bytes([1, 1])  # ONLY the private RAM image; never written to disk.
    c = sqlite3.connect(':memory:'); c.deserialize(bytes(raw)); c.row_factory = sqlite3.Row
    c.execute('PRAGMA query_only=ON'); assert c.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    return c


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--measurement', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(); out = args.output.absolute()
    assert not out.exists() and out.parent.resolve().is_relative_to('/tmp')
    out.mkdir(mode=0o700); start = time.monotonic()
    measured = json.loads(args.measurement.read_text()); scene = Path(measured['source_scene'])
    no_holders(scene); before = snapshot(scene); assert before == measured['source_snapshot']
    initial = json.loads((scene/'initial.json').read_text())
    assert initial['scope'] == 'SELF_AUTHORED_WEEKDAY_CALENDAR_ROTATING_PRICES'
    assert initial['symbols'] == 3 and initial['prior_history'] == 500
    (out/'source-check.json').write_text(json.dumps({'snapshot_sha256': p.sha(canonical(before)),
        'files': len(before), 'holders': 0, 'database_access': 'PRIVATE_RAM_DESERIALIZE_QUERY_ONLY'}, indent=2))
    states = []; stop = None; archive = {}; source_sha = p.sha(canonical(before))
    try:
        with memory_connection(scene/'runtime/ledger_shadow.sqlite') as c:
            s = runtime.strategy(c, initial['strategy']); a = runtime.account(c, initial['account'])
            frozen, _ = runtime._frozen_state(s, a)
            previous = s['state']['engine_result']
            assert len(p.inputs.encode(previous)) == measured['full_previous_bytes']
            assert previous['effective_forward_days'] == 0 and previous['synthetic'] is True
            last = c.execute('SELECT * FROM shadow_daily_runs WHERE strategy_id=? AND trade_date=?',
                (s['id'], previous['business_date'])).fetchone()
            data = json.loads(last['content']); snapshot_id = data['snapshot_id']
            parent_scope = {'account_id': a['id'], 'strategy_id': s['id'], 'run_id': last['id'],
                            'fence': last['fence'], 'operation': 'advance'}
        # Ordinary immutable bytes from the known synthetic fixture. No catalog API,
        # authentication, publication or source-governance claims are made here.
        parquet = scene/'runtime/datasets'/f'{snapshot_id}.parquet'
        assert str(parquet.relative_to(scene)) in before
        rows = pq.read_table(parquet).to_pylist()
        for row in rows:
            for field in ('open', 'high', 'low', 'close', 'limit_up_price', 'limit_down_price', 'amount_cny'):
                if row.get(field) is not None: row[field] = str(row[field])
        days = s['content']['scheduled_sessions']; assert len(days) == 60 and days[36] == previous['business_date']
        original37 = p.inputs.encode(previous); archive[p.sha(original37)] = original37
        for number in range(38, 61):
            day = days[number-1]; tick = time.monotonic()
            raw_previous = p.inputs.encode(previous); parent = p.describe(raw_previous, parent_scope, source_sha)
            scope = {'account_id': a['id'], 'strategy_id': s['id'], 'run_id': f'isolated-projection-{number}',
                     'fence': 1, 'operation': 'advance'}
            payload = {'frozen': frozen, 'previous': previous, 'accepted_rows': previous['accepted_rows'],
                'accepted_batches': previous['accepted_batches'], 'new_rows': [r for r in rows if r['date'] == day],
                'session_date': day, 'server_decision_at': (datetime.fromisoformat(previous['server_observed_at']) + timedelta(seconds=1)).isoformat(), 'mode': 'BACKFILL'}
            assert len(payload['new_rows']) == 3
            item = {'session': number, 'previous_bytes': len(raw_previous),
                    'projection_bytes': len(p.inputs.encode(p.project(raw_previous))),
                    'legacy_arguments_bytes': len(canonical(payload))}
            stage = 'BUILD'
            try:
                packet = p.build(payload, scope, parent, source_sha); expected = p.expectation(packet)
                item['packet_bytes'] = len(packet); stage = 'ORIGINAL_ORACLE'
                oracle = p.engine.advance_shadow(**copy.deepcopy(payload))
                oracle_raw = canonical(oracle); item['full_output_bytes'] = len(oracle_raw)
                oracle_seconds = time.monotonic()-tick; stage = 'PROJECTED_EXECUTE'
                result, receipt = p.execute(packet, expected, lambda d: archive[d['raw_sha256']], lambda b, stage: b == expected)
                result_raw = p.inputs.encode(result); assert result_raw == oracle_raw
                assert result['canonical_ledger'][:len(previous['canonical_ledger'])] == previous['canonical_ledger']
                assert result['canonical_fills'][:len(previous['canonical_fills'])] == previous['canonical_fills']
                assert len({x['fill_id'] for x in result['canonical_fills']}) == len(result['canonical_fills'])
                assert result['reconciliation']['status'] == 'EXACT' and result['effective_forward_days'] == 0
                archive[p.sha(result_raw)] = result_raw
                descriptor = p.describe(result_raw, scope, source_sha)
                restored = p.restore_audit(descriptor, lambda d: archive[d['raw_sha256']],
                    lambda b, stage: b == {'authority':p.AUTHORITY, 'parent':descriptor})
                assert restored == oracle_raw
                item.update(status='EXACT', result_sha256=p.sha(result_raw), full_audit_restored=True,
                    full_result_byte_equal=True, ledger_events=len(result['canonical_ledger']), fills=len(result['canonical_fills']),
                    oracle_seconds=oracle_seconds, projection_seconds=time.monotonic()-tick-oracle_seconds,
                    receipt=receipt, raw_audit_retained_in_memory=sum(map(len,archive.values())))
                previous = result; parent_scope = scope
            except HTTPException as exc:
                item.update(status='REFUSED', stage=stage, error=exc.detail)
                stop = ('UNCHANGED_ENCODING_LIMIT' if exc.detail.get('code') == 'SHADOW_INPUT_BUDGET'
                        else 'ENGINE_OR_INPUT_REFUSAL'); states.append(item)
                with (out/'samples.jsonl').open('a') as h: h.write(json.dumps(item)+'\n')
                print(json.dumps(item), flush=True); break
            states.append(item)
            with (out/'samples.jsonl').open('a') as h: h.write(json.dumps(item)+'\n')
            print(json.dumps({k:item[k] for k in ('session','status','packet_bytes','full_output_bytes','oracle_seconds','projection_seconds')}), flush=True)
        # Check all retained original COMPLETE audit byte strings, not projection
        # reconstructions. No persistent/transaction/production archive metering.
        for raw in archive.values(): assert p.inputs.encode(p.full_state(raw)) == raw
    finally:
        unchanged = snapshot(scene) == before; assert unchanged
        (out/'old-scene-unchanged.json').write_text(json.dumps({'files':len(before),'unchanged':unchanged}))
    result = {'scope':'PURE_ENGINE_PROJECTION_FROM_CLOSED_SYNTHETIC_37_SCENE',
        'starting_verified_api_sessions':37, 'new_api_sessions':0,
        'additional_exact_engine_sessions':sum(x['status']=='EXACT' for x in states),
        'last':states[-1], 'stop_reason':stop or 'PLANNED_BOUND',
        'retained_full_audit_records':len(archive), 'retained_full_audit_bytes':sum(map(len,archive.values())),
        'source_scene_unchanged':unchanged, 'real_forward_days':0,
        'production_eligible':False, 'recovery_allowed':False,
        'elapsed_seconds':time.monotonic()-start}
    (out/'result.json').write_text(json.dumps(result, indent=2)+'\n'); print(json.dumps(result), flush=True)


if __name__ == '__main__': main()
