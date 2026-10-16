"""Explicit expired monotonic lease fixtures for pre-CONT33 regression cases.

These mutate test databases only. Wall-only lease timestamps no longer model
expiry; runtime behavior must not accept them as a substitute for clock proof.
"""
import hashlib
import json
from apps.api import queue_clock


def expire_lease(conn, job_id, *, attempt=None):
    job = conn.execute('SELECT fence,attempt FROM jobs WHERE id=?', (job_id,)).fetchone()
    row = conn.execute('SELECT payload FROM queue_lease_proofs WHERE job_id=? AND fence=?', (job_id, job['fence'])).fetchone()
    assert row, 'Expiry test must claim a real lease first'
    proof = json.loads(row['payload'])
    deadline = queue_clock.sample()['mono_ns'] - 1
    assert deadline > 2
    proof.update(issued_ns=max(0, deadline-45_000_000_000), renewed_ns=deadline-1, deadline_ns=deadline)
    if attempt is not None:
        proof['attempt'] = attempt
        conn.execute('UPDATE jobs SET attempt=? WHERE id=?', (attempt, job_id))
    payload = json.dumps(proof, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    conn.execute('UPDATE queue_lease_proofs SET payload=?,sha256=? WHERE job_id=? AND fence=?',
                 (payload, hashlib.sha256(payload.encode()).hexdigest(), job_id, job['fence']))
    conn.execute('UPDATE jobs SET lease_until=0 WHERE id=?', (job_id,))
