"""Linux offline recovery of one missing catalog constraint; no task restart."""
from __future__ import annotations
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import uuid

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from apps.api import library_index_health as health, queue_clock
from apps.api.core import digest, now
from apps.api import platform as backup
from scripts import application_releases as releases, queue_clock_recovery as clock_recovery
from scripts import release_recovery_facts as evidence

CONFIRMATION = 'RESTORE_REGISTERED_INDEX_KEEP_STOP_BUDGET_AND_TASKS'


def _fail(code, message):
    raise releases.ReleaseError(code, message)


def _catalog(runtime):
    conn = sqlite3.connect((runtime/'research_catalog.sqlite').as_uri()+'?mode=ro', uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def _check_catalog(conn):
    if conn.execute('PRAGMA user_version').fetchone()[0] != 2:
        _fail('LIBRARY_INDEX_MIGRATION_REQUIRED', 'Explicit catalog schema 2 migration is required')
    health.validate_schema(conn)
    health.validate_catalog_schema(conn, require_receipts=True)
    diagnosis = health.diagnose_connection(conn)
    if diagnosis['status'] != 'MISSING' or not diagnosis['repair_allowed']:
        _fail('LIBRARY_INDEX_NOT_REPAIRABLE', 'Only the registered missing constraint over healthy base rows is repairable')
    return diagnosis


def _snapshot(runtime, installation, binding, active):
    facts = evidence.facts(runtime)
    with closing(_catalog(runtime)) as conn:
        diagnosis = _check_catalog(conn)
    with clock_recovery._read_conn(runtime) as conn:
        queue_clock.validate_schema(conn)
        state = queue_clock.check(conn)['state']
        if conn.execute('SELECT COUNT(*) FROM worker_presence').fetchone()[0] > evidence.MAX_TABLE_ROWS:
            _fail('LIBRARY_INDEX_REVIEW_LIMIT', 'Worker presence exceeds fixed review bound')
        presence = [list(r) for r in conn.execute('SELECT * FROM worker_presence ORDER BY id')]
    controls = {}
    for name in evidence.CONTROL_FILES:
        path = runtime/name
        if path.exists():
            releases._root(path)
            controls[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    if installation:
        controls['installation-auth'] = hashlib.sha256((installation/'controller/auth_tokens.json').read_bytes()).hexdigest()
    repository = Path(__file__).resolve().parents[1]
    implementation_paths = sorted([*repository.glob('apps/api/*.py'), *repository.glob('scripts/*.py'),
                                   repository/'apps/api/library_catalog_schema.json'])
    return {'runtime':str(runtime), 'installation':str(installation) if installation else None,
            'binding_sha256':digest(binding), 'activation':active, 'clock':state,
            'facts_sha256':facts['digest'], 'worker_presence_sha256':digest(presence),
            'controls':controls, 'diagnosis':diagnosis,
            'implementation_sha256':{path.relative_to(repository).as_posix():hashlib.sha256(path.read_bytes()).hexdigest()
                                     for path in implementation_paths}}


def _directory(runtime):
    return runtime/'logs'/'library-index-recovery'


def _verified_backup(runtime, expected, backup_id=None):
    manifest = backup.create_backup(runtime) if backup_id is None else releases._read(runtime/'backups'/releases._id(backup_id)/'manifest.json')
    bid = manifest['id']
    if backup_id is not None and bid != backup_id:
        _fail('LIBRARY_INDEX_BACKUP_INTEGRITY', 'Backup identity mismatch')
    # This validator restores the entire backup, not merely its manifest.
    verified = backup.verify_migration_backup(runtime, bid)
    with tempfile.TemporaryDirectory(prefix='ashare-index-restore-') as temporary:
        restored = Path(temporary)/'restored'
        backup.restore_backup(runtime/'backups'/bid, restored)
        with closing(_catalog(restored)) as conn:
            diagnosis = _check_catalog(conn)
        restored_facts = evidence.facts(restored)
        if restored_facts['digest'] != expected:
            _fail('LIBRARY_INDEX_BACKUP_MISMATCH', 'Isolated restored snapshot does not match reviewed runtime')
    return {**verified, 'facts_sha256':expected, 'constraint_status':diagnosis['status'],
            'limitation':'BASE_DATA_VERIFIED_TARGET_UNIQUE_CONSTRAINT_MISSING'}


def _public(plan):
    return {'preview_id':plan['preview_id'], 'preview_sha256':plan['preview_sha256'],
            'status':'READY_FOR_EXPLICIT_APPROVAL', 'index_name':health.INDEX_NAME,
            'index_sql':health.INDEX_SQL, 'diagnosis':plan['snapshot']['diagnosis'],
            'facts_sha256':plan['snapshot']['facts_sha256'], 'backup':plan['backup'],
            'stop_evidence':plan['stop_evidence'], 'clock_epoch':plan['snapshot']['clock']['epoch'],
            'planned_effects':{'automatic_start':False,'automatic_resume':False,'stop_changed':False,
                'budget_reset':False,'attempts_reset':False,'fences_changed':False,'clock_changed':False,
                'unknown_costs_settled':False,'business_rows_deleted':False}}


def preview_recovery(runtime):
    with clock_recovery._locked(runtime) as (runtime, installation, binding, active):
        proof = clock_recovery._offline_evidence(runtime)
        snapshot = _snapshot(runtime, installation, binding, active)
        verified = _verified_backup(runtime, snapshot['facts_sha256'])
        if _snapshot(runtime, installation, binding, active) != snapshot:
            _fail('LIBRARY_INDEX_PREVIEW_STALE', 'Runtime changed during backup verification')
        sampled = clock_recovery._sample()
        clock_recovery._progress(proof['sample'], sampled)
        plan = {'preview_id':'index_'+uuid.uuid4().hex,'created_at':now(),'snapshot':snapshot,
                'backup':verified,'stop_evidence':proof,'sample':sampled}
        plan['preview_sha256'] = digest(plan)
        releases._immutable(_directory(runtime)/(plan['preview_id']+'.json'), plan)
        return _public(plan)


def _read_preview(runtime, preview_id):
    plan = releases._read(_directory(runtime)/(releases._id(preview_id)+'.json'))
    if plan.get('preview_sha256') != digest({k:v for k,v in plan.items() if k != 'preview_sha256'}):
        _fail('LIBRARY_INDEX_PREVIEW_INTEGRITY', 'Preview integrity failed')
    return plan


def read_preview(runtime, *, preview_id):
    with clock_recovery._locked(runtime) as (runtime, *_):
        return _public(_read_preview(runtime, preview_id))


def _receipt(conn, operation_id, request_sha256):
    health.validate_schema(conn)
    row = conn.execute('SELECT * FROM library_index_recovery_receipts WHERE operation_id=?',(operation_id,)).fetchone()
    if row is None:
        return None
    value = json.loads(row['payload'])
    if digest(value) != row['sha256'] or value.get('operation_id') != operation_id or value.get('request_sha256') != row['request_sha256']:
        _fail('LIBRARY_INDEX_RECEIPT_INTEGRITY', 'Recovery receipt integrity failed')
    if request_sha256 != row['request_sha256']:
        _fail('IDEMPOTENCY_CONFLICT', 'Operation belongs to another request')
    return value


def _create_index(conn):
    conn.execute(health.INDEX_SQL)


def _after_commit(result):
    """A response boundary for real process crash tests; no side effects."""
    return result


def approve_recovery(runtime, *, preview_id, preview_sha256, operation_id, actor, reason, confirmation):
    if confirmation != CONFIRMATION:
        _fail('LIBRARY_INDEX_CONFIRMATION_REQUIRED', 'Explicit registered-index approval required')
    if not isinstance(actor,str) or not 1 <= len(actor.strip()) <= 120 or not isinstance(reason,str) or not 3 <= len(reason.strip()) <= 500:
        _fail('LIBRARY_INDEX_APPROVAL_INVALID', 'Bounded operator and reason required')
    releases._id(operation_id)
    request = dict(preview_id=preview_id,preview_sha256=preview_sha256,operation_id=operation_id,
                   actor=actor,reason=reason,confirmation=confirmation,local_uid=os.getuid())
    request_sha = digest(request)
    with clock_recovery._locked(runtime) as (runtime, installation, binding, active):
        with closing(_catalog(runtime)) as reader:
            prior = _receipt(reader,operation_id,request_sha)
        if prior is not None:
            return prior
        proof = clock_recovery._offline_evidence(runtime)
        plan = _read_preview(runtime,preview_id)
        if preview_sha256 != plan['preview_sha256']:
            _fail('LIBRARY_INDEX_PREVIEW_STALE', 'Approval does not match preview')
        clock_recovery._progress(plan['sample'],proof['sample'])
        verified = _verified_backup(runtime,plan['snapshot']['facts_sha256'],plan['backup']['backup_id'])
        if verified != plan['backup']:
            _fail('LIBRARY_INDEX_BACKUP_INTEGRITY', 'Backup verification changed')
        from apps.api.workbench_writer import require_owner, owner_connection
        require_owner(runtime)
        with owner_connection(runtime/'research_catalog.sqlite',timeout=5) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute('BEGIN IMMEDIATE')
            prior = _receipt(conn,operation_id,request_sha)
            if prior is not None:
                return prior
            if _snapshot(runtime,installation,binding,active) != plan['snapshot']:
                _fail('LIBRARY_INDEX_PREVIEW_STALE', 'Schema, rows, assets, clock, controls or installation changed')
            clock_recovery._progress(plan['sample'],clock_recovery._sample())
            _check_catalog(conn)
            _create_index(conn)
            health.validate_catalog_schema(conn, require_receipts=True)
            if health.diagnose_connection(conn)['status'] != 'HEALTHY':
                _fail('LIBRARY_INDEX_POSTCHECK_FAILED', 'Registered constraint postcheck failed')
            result = {'operation_id':operation_id,'request_sha256':request_sha,'preview_sha256':preview_sha256,
                'status':'REGISTERED_INDEX_RESTORED','index_name':health.INDEX_NAME,'backup':verified,
                'actor':actor,'reason':reason,'local_uid':os.getuid(),
                'identity_scope':'LOCAL_OPERATOR_DECLARATION','automatic_start':False,'automatic_resume':False,
                'stop_changed':False,'budget_reset':False,'attempts_reset':False,'fences_changed':False,
                'clock_changed':False,'unknown_costs_settled':False}
            conn.execute('INSERT INTO library_index_recovery_receipts VALUES(?,?,?,?)',
                         (operation_id,request_sha,json.dumps(result,ensure_ascii=False,sort_keys=True),digest(result)))
        return _after_commit(result)


def main():
    parser = argparse.ArgumentParser(description='停机核对并恢复已登记资料唯一索引；不启动服务')
    parser.add_argument('--runtime',required=True)
    commands = parser.add_subparsers(dest='command',required=True)
    commands.add_parser('preview')
    show = commands.add_parser('show'); show.add_argument('--preview-id',required=True)
    approve = commands.add_parser('approve')
    for name in ('preview-id','preview-sha256','operation-id','actor','reason','confirmation'):
        approve.add_argument('--'+name,required=True)
    args = vars(parser.parse_args()); runtime = args.pop('runtime'); command = args.pop('command')
    try:
        result = preview_recovery(runtime) if command == 'preview' else read_preview(runtime,**args) if command == 'show' else approve_recovery(runtime,**args)
        print(json.dumps(result,ensure_ascii=False,sort_keys=True)); return 0
    except Exception as exc:
        print(json.dumps({'error':{'code':getattr(exc,'code',None) or getattr(exc,'reason',None) or 'LIBRARY_INDEX_RECOVERY_FAILED',
              'message':'恢复未完成；保留原事实，核对停止证据、时钟、备份和预览。'}},ensure_ascii=False)); return 1

if __name__ == '__main__':
    raise SystemExit(main())
