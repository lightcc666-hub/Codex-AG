"""Offline, receipt-bound cost declarations for preserved rollback branches.

Never edits the preserved runtime. The recovery controller applies approved receipts
as audit events only to its newly restored generation under the installation lock.
"""
from __future__ import annotations
import json
import os
import sqlite3
import uuid
from pathlib import Path
from apps.api import training_cost_settlement as cost
from scripts import application_releases as c

CONFIRMATION = cost.CONFIRMATION


def _public_receipt(receipt):
    p = receipt['payload']
    return {'receipt_sha256': receipt['sha256'], 'context': p['context'],
            'declaration': p['declaration'], 'at': p['at'],
            'total_cost_status': p['total_cost_status'], 'historical_snapshots_modified': False}


def source_binding(snapshot):
    return {'installation_id': snapshot['activation']['installation_id'],
            'activation_generation': snapshot['activation']['generation'],
            'rollback_operation_id': snapshot['rollback_operation_id'],
            'rollback_record_sha256': snapshot['rollback_record_sha256'],
            'runtime_generation': snapshot['source_branch']['runtime_generation'],
            'source_facts_sha256': snapshot['facts']['retained']['digest'],
            'release_id': snapshot['release_id'], 'manifest_sha256': snapshot['manifest_sha256'],
            'build_approval_binding': snapshot['build_approval_binding'],
            'credential_binding': snapshot['credential_binding']}


def read_context(runtime, job_id):
    with sqlite3.connect((Path(runtime) / 'business.sqlite').as_uri() + '?mode=ro', uri=True) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute('BEGIN')
        job = conn.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        reservation = conn.execute('SELECT * FROM training_reservations WHERE job_id=?', (job_id,)).fetchone()
        attempts = conn.execute('SELECT * FROM training_attempts WHERE job_id=? ORDER BY attempt', (job_id,)).fetchall()
        proof = conn.execute('SELECT * FROM training_reconciliations WHERE job_id=?', (job_id,)).fetchone()
        if job is None or reservation is None:
            c._fail('TRAINING_COST_JOB_MISSING', 'Training job and original reservation are required')
        try:
            return cost.context(job, reservation, attempts, proof)
        except (ValueError, KeyError, TypeError) as exc:
            c._fail('TRAINING_COST_UNRESOLVED', str(exc))


def _eligible(snapshot):
    other = [b for b in snapshot['blockers'] if b['code'] != 'RECOVERY_TRAINING_TOTAL_COST_UNKNOWN']
    if other:
        c._fail('TRAINING_COST_RECOVERY_BLOCKED', 'Resolve non-cost recovery blockers first: ' + ','.join(sorted({b['code'] for b in other})))


def _path(root, binding, job_id):
    return root / 'training_cost_settlements' / c._id(binding['rollback_operation_id']) / (c._id(job_id) + '.json')


def preview_training_cost(install_root, *, release_id, job_id):
    from scripts.release_recovery import _collect
    root = c._root(install_root)
    with c._locks(root):
        snapshot, _ = _collect(root, c._id(release_id))
        _eligible(snapshot)
        frozen = read_context(snapshot['source_branch']['path'], c._id(job_id))
        payload = {'context': frozen, 'source_binding': source_binding(snapshot)}
        plan = {'preview_id': 'training_cost_' + uuid.uuid4().hex, 'created_at': c._now(),
                'payload': payload, 'preview_sha256': cost.sha(payload)}
        c._immutable(root / 'training_cost_previews' / (plan['preview_id'] + '.json'), plan)
        return {'preview_id': plan['preview_id'], 'preview_sha256': plan['preview_sha256'],
                'created_at': plan['created_at'], 'context': frozen,
                'required_components': list(cost.COMPONENTS), 'confirmation': CONFIRMATION,
                'cost_status': 'UNKNOWN_UNTIL_EXPLICIT_DECLARATION',
                'evidence_scope': 'LOCAL_OPERATOR_ACCOUNTING_DECLARATION', 'provider_invoice_verified': False}


def settle_training_cost(install_root, *, preview_id, preview_sha256, components, evidence, actor, reason, confirmation):
    from scripts.release_recovery import _collect
    root = c._root(install_root)
    try:
        declared = cost.declaration(components, evidence, actor, reason, confirmation)
    except (ValueError, KeyError, TypeError) as exc:
        c._fail('TRAINING_COST_INVALID_DECLARATION', str(exc))
    with c._locks(root):
        plan = c._read(root / 'training_cost_previews' / (c._id(preview_id) + '.json'))
        payload = plan['payload']
        if plan['preview_sha256'] != preview_sha256 or cost.sha(payload) != preview_sha256:
            c._fail('TRAINING_COST_STALE_PREVIEW', 'Training cost approval does not match the frozen preview')
        snapshot, _ = _collect(root, payload['source_binding']['release_id'])
        _eligible(snapshot)
        current = {'context': read_context(snapshot['source_branch']['path'], payload['context']['job_id']),
                   'source_binding': source_binding(snapshot)}
        if current != payload:
            c._fail('TRAINING_COST_STALE_PREVIEW', 'Training facts, activation or approval changed')
        path = _path(root, current['source_binding'], current['context']['job_id'])
        if path.exists():
            receipt = c._read(path)
            try:
                checked = cost.validate_receipt(receipt, current['context'], current['source_binding'])
            except (ValueError, KeyError, TypeError) as exc:
                c._fail('TRAINING_COST_INVALID_RECEIPT', str(exc))
            if checked['declaration'] != declared or checked['local_uid'] != os.getuid():
                c._fail('TRAINING_COST_SETTLEMENT_CONFLICT', 'Existing job settlement cannot be rewritten')
            return _public_receipt(receipt)
        receipt = cost.build_receipt(current['context'], declared, current['source_binding'], c._now(), os.getuid())
        c._immutable(path, receipt)
        return _public_receipt(receipt)


def load_settlements(root, snapshot):
    """Caller holds controller lock. Reject stale/tampered evidence, never ignore it."""
    binding = source_binding(snapshot)
    directory = Path(root) / 'training_cost_settlements' / c._id(binding['rollback_operation_id'])
    c._root(directory)
    if not directory.exists():
        return []
    receipts = []
    paths = sorted(directory.iterdir())
    if len(paths) > 10000:
        c._fail('TRAINING_COST_REVIEW_LIMIT', 'Too many settlement receipts')
    for path in paths:
        if path.suffix != '.json' or path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1 or path.stat().st_size > 65536:
            c._fail('TRAINING_COST_INVALID_RECEIPT', 'Unsafe settlement file')
        receipt = c._read(path)
        frozen = read_context(snapshot['source_branch']['path'], c._id(path.stem))
        try:
            cost.validate_receipt(receipt, frozen, binding)
        except (ValueError, KeyError, TypeError) as exc:
            c._fail('TRAINING_COST_INVALID_RECEIPT', str(exc))
        receipts.append(receipt)
    return receipts


def apply_settlements(runtime, receipts):
    """Atomic append-only audit application to a fresh generation; no cost rewrites."""
    from apps.api.workbench_writer import require_owner, owner_connection
    require_owner(runtime)
    with owner_connection(Path(runtime) / 'business.sqlite') as conn:
        conn.row_factory = sqlite3.Row
        conn.execute('BEGIN IMMEDIATE')
        for receipt in receipts:
            job_id = receipt['payload']['context']['job_id']
            job = conn.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            reservation = conn.execute('SELECT * FROM training_reservations WHERE job_id=?', (job_id,)).fetchone()
            attempts = conn.execute('SELECT * FROM training_attempts WHERE job_id=? ORDER BY attempt', (job_id,)).fetchall()
            proof = conn.execute('SELECT * FROM training_reconciliations WHERE job_id=?', (job_id,)).fetchone()
            try:
                cost.validate_receipt(receipt, cost.context(job, reservation, attempts, proof))
            except (ValueError, KeyError, TypeError) as exc:
                c._fail('TRAINING_COST_INVALID_RECEIPT', str(exc))
            existing = conn.execute('SELECT detail FROM audit_events WHERE action=? AND resource=?', (cost.ACTION, job_id)).fetchall()
            if existing:
                if len(existing) != 1 or json.loads(existing[0]['detail']) != receipt:
                    c._fail('TRAINING_COST_SETTLEMENT_CONFLICT', 'Existing audit settlement cannot be rewritten')
                continue
            p = receipt['payload']
            conn.execute('INSERT INTO audit_events(id,at,actor,action,resource,detail) VALUES(?,?,?,?,?,?)',
                         ('training_cost_' + receipt['sha256'], p['at'], p['declaration']['actor'], cost.ACTION,
                          job_id, json.dumps(receipt, ensure_ascii=False)))
