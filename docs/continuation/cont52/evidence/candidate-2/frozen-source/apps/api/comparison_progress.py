"""API-owned, append-only execution diagnostics; never published research results."""
from __future__ import annotations

import json
import time
import zlib
from fastapi import APIRouter, HTTPException, Request
from pydantic import ConfigDict
from .core import database, digest, now, require_running
from .jobs import Lease, validate_lease
from .comparison_engine import ARM_IDS
from .research_stress import CASES

router = APIRouter()
MAX_BYTES = 8 * 1024 * 1024
MAX_SNAPSHOTS = 160


def fail(code):
    raise HTTPException(409, {'code': code, 'message': '比较执行检查点不满足冻结身份、租约或资源约束；保留已有诊断'})


def init_db(var):
    from .comparison_progress_schema import apply_schema
    with database(var) as c:
        apply_schema(c)


class ProgressRequest(Lease):
    model_config = ConfigDict(extra='forbid')
    snapshot: dict | None = None


def _snapshot(value):
    if not isinstance(value, dict) or value.get('schema_version') != 'comparison-execution-progress-v1':
        fail('COMPARISON_PROGRESS_SCHEMA')
    slots = value.get('slots')
    if not isinstance(slots, list) or len(slots) != 35 or not all(isinstance(s, dict) for s in slots) or [(s.get('case'), s.get('arm_id')) for s in slots] != [(case, arm) for case in CASES for arm in ARM_IDS]:
        fail('COMPARISON_PROGRESS_SLOTS')
    allowed = {'NOT_EXECUTED', 'RUNNING_UNKNOWN', 'COMPLETED', 'FAILED', 'NOT_APPLICABLE'}
    if any(s.get('status') not in allowed for s in slots):
        fail('COMPARISON_PROGRESS_STATUS')
    if type(value.get('complete')) is not bool:
        fail('COMPARISON_PROGRESS_COMPLETE')
    if value['complete'] and any(s['status'] in {'NOT_EXECUTED', 'RUNNING_UNKNOWN'} for s in slots):
        fail('COMPARISON_PROGRESS_INCOMPLETE')
    try:
        raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    except (ValueError, TypeError, OverflowError):
        fail('COMPARISON_PROGRESS_SCHEMA')
    if len(raw) > MAX_BYTES:
        fail('COMPARISON_PROGRESS_SIZE')
    return raw



def _decode_snapshot(row):
    decoder = zlib.decompressobj()
    raw = decoder.decompress(row['snapshot'], MAX_BYTES + 1)
    if len(raw) > MAX_BYTES or not decoder.eof or decoder.unused_data or digest(raw) != row['snapshot_sha256']:
        fail('COMPARISON_PROGRESS_INTEGRITY')
    value = json.loads(raw)
    _snapshot(value)
    return value


def _transition(prior, current):
    if prior['complete'] and current != prior:
        fail('COMPARISON_PROGRESS_REGRESSION')
    for old, new in zip(prior['slots'], current['slots']):
        status = old['status']
        if status == 'RUNNING_UNKNOWN' and new['status'] not in {'RUNNING_UNKNOWN', 'COMPLETED', 'FAILED'}:
            fail('COMPARISON_PROGRESS_REGRESSION')
        if status in {'COMPLETED', 'FAILED', 'NOT_APPLICABLE'}:
            if new['status'] != status or old.get('error') != new.get('error'):
                fail('COMPARISON_PROGRESS_REGRESSION')
            # A completed simulation may gain independent metrics; its ledger cannot change.
            before, after = old.get('arm'), new.get('arm')
            if before is not None and (not isinstance(after, dict) or any(after.get(k) != v for k, v in before.items())):
                fail('COMPARISON_PROGRESS_FACT_CHANGED')


def readonly_checkpoint(var, payload, job_id, deadline):
    with database(var) as c:
        row = c.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        if not row or json.loads(row['payload']) != payload or not row['worker']:
            fail('COMPARISON_PROGRESS_PAYLOAD')
        lease = Lease(worker_id=row['worker'], fence=row['fence'])
    def check():
        require_running(var)
        if time.monotonic() > deadline:
            fail('COMPARISON_TIME_BUDGET')
        with database(var) as c:
            current = validate_lease(c, job_id, lease)
            if current['cancel_requested']:
                fail('COMPARISON_EXECUTION_CANCELLED')
    return check


def accept(var, job_id, body):
    """Only API calls this in real worker execution. Validate current fence in transaction."""
    from .portfolio_research import read_object
    require_running(var)
    with database(var) as c:
        row = validate_lease(c, job_id, body)
        if row['kind'] != 'portfolio_comparison':
            fail('COMPARISON_PROGRESS_JOB_KIND')
        if row['cancel_requested']:
            fail('COMPARISON_EXECUTION_CANCELLED')
        payload = json.loads(row['payload'])
        manifest = read_object(var, payload['comparison_id'], 'comparison')
        protocol = manifest['content']['config'].get('execution_stress')
        if protocol is None:
            fail('COMPARISON_PROGRESS_NOT_REGISTERED')
        if body.snapshot is None:
            return {'accepted': True, 'cancel_requested': False}
        raw = _snapshot(body.snapshot)
        current_sha = digest(raw)
        previous = c.execute('SELECT * FROM comparison_execution_progress WHERE job_id=? AND attempt=? AND fence=? ORDER BY sequence DESC LIMIT 1', (job_id, row['attempt'], row['fence'])).fetchone()
        if previous and previous['snapshot_sha256'] == current_sha:
            return {'accepted': True, 'sequence': previous['sequence'], 'snapshot_sha256': current_sha, 'replayed': True}
        if previous:
            _transition(_decode_snapshot(previous), body.snapshot)
        sequence = previous['sequence'] + 1 if previous else 1
        if sequence > MAX_SNAPSHOTS:
            fail('COMPARISON_PROGRESS_BUDGET')
        c.execute('INSERT INTO comparison_execution_progress VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                  (job_id, row['attempt'], row['fence'], sequence, manifest['id'], manifest['content_sha256'], digest(protocol), digest(payload), now(), previous['snapshot_sha256'] if previous else None, current_sha, zlib.compress(raw)))
        return {'accepted': True, 'sequence': sequence, 'snapshot_sha256': current_sha, 'replayed': False}


@router.post('/internal/jobs/{job_id}/comparison-progress')
def write_progress(job_id: str, body: ProgressRequest, request: Request):
    return accept(request.app.state.var_dir, job_id, body)


def callbacks(var, obj, payload, job_id, deadline, *, transport=None):
    with database(var) as c:
        row = c.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        if not row or json.loads(row['payload']) != payload:
            fail('COMPARISON_PROGRESS_PAYLOAD')
        lease = {'worker_id': row['worker'], 'fence': row['fence']}
    if not lease['worker_id']:
        fail('COMPARISON_PROGRESS_LEASE')

    def send(snapshot):
        if transport is not None:
            return transport(snapshot)
        return accept(var, job_id, ProgressRequest(**lease, snapshot=snapshot))

    def checkpoint():
        if time.monotonic() > deadline:
            fail('COMPARISON_TIME_BUDGET')
        send(None)

    def progress(snapshot):
        # Deadline checked before new work; completed facts may still be retained.
        send(snapshot)

    return checkpoint, progress


def read_progress(var, identifier):
    from .portfolio_research import read_object
    manifest = read_object(var, identifier, 'comparison')
    registered = manifest['content']['config'].get('execution_stress') is not None
    sessions = []
    with database(var) as c:
        keys = c.execute('SELECT job_id,attempt,fence,MAX(sequence) AS sequence FROM comparison_execution_progress WHERE comparison_id=? GROUP BY job_id,attempt,fence ORDER BY job_id,attempt,fence', (identifier,)).fetchall()
        for key in keys:
            rows = c.execute('SELECT * FROM comparison_execution_progress WHERE job_id=? AND attempt=? AND fence=? ORDER BY sequence', (key['job_id'], key['attempt'], key['fence'])).fetchall()
            job = c.execute('SELECT * FROM jobs WHERE id=?', (key['job_id'],)).fetchone()
            if not job or job['kind'] != 'portfolio_comparison' or job['attempt'] < key['attempt'] or job['fence'] < key['fence']:
                fail('COMPARISON_PROGRESS_JOB_IDENTITY')
            payload = json.loads(job['payload'])
            if payload.get('comparison_id') != identifier:
                fail('COMPARISON_PROGRESS_JOB_IDENTITY')
            previous = None
            snapshot = None
            for index, row in enumerate(rows, 1):
                if row['sequence'] != index or row['previous_sha256'] != previous or row['manifest_sha256'] != manifest['content_sha256'] or row['protocol_sha256'] != digest(manifest['content']['config']['execution_stress']) or row['payload_sha256'] != digest(payload):
                    fail('COMPARISON_PROGRESS_CHAIN')
                decoded = _decode_snapshot(row)
                if snapshot is not None:
                    _transition(snapshot, decoded)
                snapshot = decoded
                previous = row['snapshot_sha256']
            last = rows[-1]
            sessions.append({**{k: last[k] for k in last.keys() if k != 'snapshot'}, 'snapshot': snapshot,
                             'diagnostic_only': True, 'whole_experiment_reconstructed': False})
    return {'comparison_id': identifier, 'registered': registered, 'sessions': sessions,
            'limitations': ['INCOMPLETE_EXECUTION_DIAGNOSTICS_NOT_PUBLISHED_RESEARCH',
                            'RUNNING_UNKNOWN_REQUIRES_RECONCILIATION', 'NO_STRATEGY_OR_LIVE_PERMISSION']}


@router.get('/portfolio-comparisons/{identifier}/execution-progress')
def progress_detail(identifier: str, request: Request):
    return read_progress(request.app.state.var_dir, identifier)
