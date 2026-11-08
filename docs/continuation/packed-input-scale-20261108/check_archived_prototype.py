"""Read-only comparison against completed synthetic evidence, no runtime takeover."""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from apps.api import shadow_inputs as inputs, shadow_packed_inputs as packed
from apps.api.shadow_engine import advance_shadow, recover_missing_session
from dedup_prototype import pack_for_measurement, restore, Rejected, canonical


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--database', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(); path = args.database.resolve(strict=True); out = args.output.absolute()
    if out.exists() or out.is_symlink() or not out.parent.resolve(strict=True).is_relative_to('/tmp'):
        parser.error('new /tmp output file required')
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    c = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True); c.row_factory = sqlite3.Row
    c.execute('PRAGMA query_only=ON'); c.execute('BEGIN')
    runs = c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date').fetchall()
    assert len(runs) == 60
    results = []; start = time.monotonic()
    for number in (1, 21, 30, 60):
        row = runs[number - 1]
        bindings = c.execute(f'SELECT * FROM {packed.BINDINGS} WHERE run_id=? ORDER BY fence', (row['id'],)).fetchall()
        for binding in bindings:
            env = inputs.decode(binding['envelope']); scope = {k: env[k] for k in ('account_id', 'strategy_id', 'run_id', 'fence', 'operation')}
            payload, _ = packed.read(c, binding['ref'], scope); raw = inputs.encode(payload)
            compact = pack_for_measurement(payload, scope)
            restored = restore(compact, scope, env['payload_sha256'])
            assert inputs.encode(restored) == raw
            fn = advance_shadow if scope['operation'] == 'advance' else recover_missing_session
            expected = json.loads(row['content'])['result']; result = fn(**restored)
            assert inputs.public_result(result) == expected and result['effective_forward_days'] == 0
            for key, value in (('account_id', 'different-account'), ('fence', scope['fence'] + 1)):
                try: restore(compact, {**scope, key: value}, env['payload_sha256'])
                except Rejected: pass
                else: raise AssertionError('scope mismatch accepted')
            results.append({'day': number, 'fence': scope['fence'], 'operation': scope['operation'],
                            'original_bytes': len(raw), 'compact_bytes': len(compact),
                            'compact_body_bytes': len(canonical(json.loads(compact)['body'])),
                            'payload_sha256': env['payload_sha256'], 'exact_reconstruction': True,
                            'actual_engine_public_result_matches_saved_commit': True,
                            'scope_mismatches_rejected': True, 'real_forward_days': 0})
    c.close(); assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    value = {'results': results, 'elapsed_seconds': time.monotonic() - start,
             'source_database_sha256_unchanged': before, 'production_eligible': False,
             'restored_limit_bytes': inputs.MAX_BYTES,
             'notice': 'Representation prototype only; no larger input execution or recovery authorization.'}
    with out.open('x') as h: h.write(json.dumps(value, indent=2) + '\n')
    print(json.dumps(value))


if __name__ == '__main__': main()
