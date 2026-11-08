"""Read-only field accounting of the retained 650-day rejected input.

No reservation/execution/registration/connection PRAGMAs; no database copy.
The report records duplicates, not permission to omit semantic validations.
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys

HERE = Path(__file__).resolve().parent
path = HERE.parent / 'committed-prestate-20261108/contract.py'
spec = importlib.util.spec_from_file_location('unchanged_650_contract', path)
p = importlib.util.module_from_spec(spec); spec.loader.exec_module(p)


def size(value):
    return len(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode())


def analyze(database, output):
    before = hashlib.sha256(database.read_bytes()).hexdigest()
    c = sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)
    c.execute('PRAGMA query_only=ON'); c.execute('BEGIN')
    try:
        p.base.schema(c)
        row, packet = p.request(c, 'reference-step-32')
        meta, frozen, rows, _, full = p.parent(c, packet, p.base.Work())
        projected = p.bridge.projection(full)
        body = {'frozen': frozen, 'previous': projected,
                'new_rows': [r for r in rows if r['date'] == packet['day']],
                'session_date': packet['day'], 'server_decision_at': packet['at'], 'mode': 'BACKFILL'}
        fields = {k: size(v) for k, v in body.items()}
        inner = {name: {k: size(v) for k, v in body[name].items()} for name in ('frozen', 'previous')}
        fills = projected['canonical_fills']; ledger = projected['canonical_ledger']
        identical = [x for x in fills if x in ledger]
        keys_fills = sorted({k for x in fills for k in x})
        keys_ledger = sorted({k for x in ledger for k in x})
        result = {'read_only': True, 'source_database': str(database), 'source_sha256_before': before,
                  'request_status': row['status'], 'blocked_session': 32, 'compact_bytes': size(body),
                  'limit_bytes': p.w.old.MAX_BYTES, 'over_limit': size(body) - p.w.old.MAX_BYTES,
                  'top_field_bytes': fields, 'nested_field_bytes': inner,
                  'fills': len(fills), 'ledger_events': len(ledger), 'identical_fill_objects_in_ledger': len(identical),
                  'fill_keys': keys_fills, 'ledger_keys': keys_ledger,
                  'same_value_common_previous_frozen_keys': [k for k in projected if k in frozen and projected[k] == frozen[k]],
                  'accepted_rows_unique_count': len({p.w.sha(p.w.canonical(x)) for x in projected['accepted_rows']}),
                  'accepted_rows_count': len(projected['accepted_rows']),
                  'production_eligible': False, 'real_forward_days': 0}
        c.rollback()
    finally: c.close()
    after = hashlib.sha256(database.read_bytes()).hexdigest()
    assert before == after
    result['source_sha256_after'] = after
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    analyze(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
