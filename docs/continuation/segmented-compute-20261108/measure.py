"""Bounded standalone compute experiment, not managed-session/API acceptance."""
import argparse
import copy
import importlib.util
import json
import os
from pathlib import Path
import resource
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from prototype import Coordinator, Rejected, canonical, sha, fingerprint
from apps.api.shadow_engine import advance_shadow
from apps.api.shadow_inputs import encode
from fastapi import HTTPException


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--case', choices=('rotate3_h62', 'rotate3_h500', 'rotate12_h252'), required=True)
    parser.add_argument('--sessions', type=int, choices=(3, 6, 12, 60), required=True)
    args = parser.parse_args(); out = args.output.absolute()
    bootstrap = Path(os.environ.get('ASHARE_VAR_DIR', '')).absolute()
    if not bootstrap.is_relative_to('/tmp') or bootstrap == Path('/tmp'):
        parser.error('explicit private ASHARE_VAR_DIR under /tmp required before imports')
    if out.exists() or out.is_symlink() or not out.parent.resolve().is_relative_to('/tmp'):
        parser.error('new /tmp case required')
    out.mkdir(mode=0o700)
    spec = importlib.util.spec_from_file_location('scale_fixture', ROOT / 'docs/continuation/packed-input-scale-20261108/measure_scale.py')
    fixture = importlib.util.module_from_spec(spec); spec.loader.exec_module(fixture)
    started = time.monotonic(); samples = []; coordinator = Coordinator(); previous = head = None
    try:
        frozen, rows, dates, strategy = fixture.prepare(out, fixture.CASES[args.case])
        for number, day in enumerate(dates[:args.sessions], 1):
            tick = time.monotonic()
            incoming = [r for r in rows if r['date'] <= day] if previous is None else [r for r in rows if r['date'] == day]
            payload = {'frozen': frozen, 'accepted_rows': previous['accepted_rows'] if previous else [],
                       'accepted_batches': previous['accepted_batches'] if previous else [], 'previous': previous,
                       'new_rows': incoming, 'session_date': day, 'server_decision_at': day + 'T16:01:00+08:00', 'mode': 'BACKFILL'}
            old_raw = canonical(payload); old_refused = False
            try: encode(payload)
            except HTTPException as exc:
                assert exc.detail['code'] == 'SHADOW_INPUT_BUDGET'; old_refused = True
            scope = {'account_id': frozen['account']['id'], 'strategy_id': strategy,
                     'run_id': 'prototype-session-' + str(number), 'fence': 1, 'operation': 'advance'}
            expected = {'expected_scope': scope, 'expected_parent': head, 'expected_legacy_sha256': sha(old_raw)}
            try:
                candidate = coordinator.prepare(scope=scope, parent=head, frozen=frozen, new_rows=incoming,
                                                session_date=day, observed_at=day + 'T16:01:00+08:00')
                result, new_head, facts = coordinator.execute(candidate, **expected)
            except Rejected as exc:
                sample = {'session': number, 'status': 'PROTOTYPE_BLOCKED', 'code': str(exc),
                          'old_expanded_bytes': len(old_raw), 'old_encoder_refused': old_refused,
                          'commits': len(coordinator.receipts)}
                samples.append(sample)
                with (out / 'samples.jsonl').open('a') as handle: handle.write(json.dumps(sample) + '\n')
                break
            golden = advance_shadow(**copy.deepcopy(payload))
            assert canonical(golden) == canonical(result) and result['effective_forward_days'] == 0
            assert len({f['fill_id'] for f in result['canonical_fills']}) == len(result['canonical_fills'])
            if previous:
                for key in ('canonical_ledger', 'canonical_fills', 'valuation_checkpoints', 'risk_observations'):
                    assert result[key][:len(previous[key])] == previous[key]
            # Exact byte comparison on first and last successful planned call;
            # every input fingerprint is verified by execute and all descendants.
            audited = False
            if number in (1, args.sessions):
                chunks, saved, _ = coordinator.audit(new_head, expected_scope=scope, expected_legacy_sha256=sha(old_raw))
                offset = 0
                for chunk in chunks:
                    assert old_raw[offset:offset + len(chunk)] == chunk; offset += len(chunk)
                assert offset == len(old_raw) and canonical(saved) == canonical(golden); audited = True
            sample = {'session': number, 'status': 'COMPUTED', **facts,
                      'full_result_equal': True, 'audit_bytes_equal': audited,
                      'old_encoder_refused': old_refused, 'fills': len(result['canonical_fills']),
                      'ledger_events': len(result['canonical_ledger']), 'real_forward_days': 0,
                      'seconds': time.monotonic() - tick,
                      'process_peak_rss_kib': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}
            samples.append(sample)
            with (out / 'samples.jsonl').open('a') as handle: handle.write(json.dumps(sample) + '\n')
            print(json.dumps(sample), flush=True)
            previous = golden; head = new_head
        result = {'case': args.case, 'requested': args.sessions, 'computed': len(coordinator.receipts),
                  'seconds': time.monotonic() - started, 'last': samples[-1],
                  'archive_bytes': sum(map(len, coordinator.blocks.values())) + sum(map(len, coordinator.receipts.values())),
                  'peak_rss_kib': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                  'scope': 'ISOLATED_IN_MEMORY_COORDINATOR_UNCHANGED_ENGINE_NOT_PRODUCTION',
                  'real_forward_days': 0, 'production_enabled': False}
        with (out / 'result.json').open('x') as handle: json.dump(result, handle, indent=2); handle.write('\n')
        print(json.dumps(result), flush=True)
    except BaseException as exc:
        with (out / 'failure.json').open('x') as handle:
            json.dump({'exception': type(exc).__name__, 'message': str(exc)[:1500],
                       'commits': len(coordinator.receipts), 'elapsed': time.monotonic() - started}, handle, indent=2)
        raise


if __name__ == '__main__': main()
