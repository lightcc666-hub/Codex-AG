"""Receipt-bound offline research recovery; never merges branches or starts work."""
from __future__ import annotations
import os
import sqlite3
import uuid
from pathlib import Path
from scripts import application_releases as c

CONFIRMATION = 'RESTORE_RETAINED_BRANCH_AND_KEEP_STOPPED'
# No recovery approval implicitly grants a changed configuration or policy.
SAFETY_TABLES = ('settings', 'budget_policy_versions', 'budget_policy_effective',
                 'model_config_versions', 'research_config_versions', 'shadow_strategies',
                 'promotion_decisions', 'research_adoptions')


def _inside(root, value, parent):
    path = c._root(value)
    if not path.is_relative_to(root / parent):
        c._fail('RECOVERY_INVALID_SNAPSHOT', 'Recovery source is outside its installation boundary')
    return path


def _backup_source(root, receipt):
    path = _inside(root, receipt['source'], 'generations')
    c._validate_backup(path)
    if c._sha((path / 'manifest.json').read_bytes()) != receipt['manifest_sha256']:
        c._fail('RECOVERY_INVALID_SNAPSHOT', 'Frozen backup manifest changed')
    return path


def _diff(left, right):
    changed = []
    for name in sorted(set(left['databases']) | set(right['databases'])):
        a, b = left['databases'].get(name), right['databases'].get(name)
        if a == b:
            continue
        tables = []
        for table in sorted(set((a or {}).get('tables', {})) | set((b or {}).get('tables', {}))):
            old, new = (a or {}).get('tables', {}).get(table), (b or {}).get('tables', {}).get(table)
            if old != new:
                tables.append({'table': table, 'before': old, 'retained': new})
        changed.append({'database': name, 'schema_changed': (a or {}).get('schema_sha256') != (b or {}).get('schema_sha256'), 'tables': tables})
    a, b = left['assets'], right['assets']
    return {'databases': changed, 'assets': {'added': sorted(set(b)-set(a)), 'missing': sorted(set(a)-set(b)),
            'changed': sorted(n for n in set(a)&set(b) if a[n] != b[n])}, 'sensitive_rows_exported': False}


def _safety_changes(baseline, branch, views):
    changed = []
    a = views['baseline']['databases']['business.sqlite']['tables']
    b = views['retained']['databases']['business.sqlite']['tables']
    for name in SAFETY_TABLES:
        if a.get(name) != b.get(name):
            changed.append(name)
    def limits(path):
        with sqlite3.connect((path / 'business.sqlite').as_uri() + '?mode=ro', uri=True) as conn:
            return conn.execute('SELECT category,limit_cents FROM budgets ORDER BY category').fetchall()
    if limits(baseline) != limits(branch):
        changed.append('budgets.limit_cents')
    return changed


def _safety_summary(runtime):
    with sqlite3.connect((runtime / 'business.sqlite').as_uri() + '?mode=ro', uri=True) as conn:
        budgets = [{'category': row[0], 'limit_cents': str(row[1]), 'spent_cents': str(row[2]), 'reserved_cents': str(row[3])}
                   for row in conn.execute('SELECT category,limit_cents,spent_cents,reserved_cents FROM budgets ORDER BY category')]
        stop = conn.execute('SELECT stopped FROM runtime_controls WHERE id=1').fetchone()
        return {'budgets': budgets, 'business_stopped': None if stop is None else bool(stop[0]), 'money_unit': 'INTEGER_CENTS',
                'raw_configuration_or_authorization_payload_exported': False}


def _collect(root, release_id, own_operation=None):
    from scripts.release_recovery_facts import facts, blockers
    c._ensure_no_pending(root, own_operation)
    current = c._active(root)
    if current['mode'] != 'RECOVERY_REQUIRED':
        c._fail('RECOVERY_NOT_ROLLBACK', 'A restricted completed rollback is required')
    operation = c._id(current['activation_id'])
    record = c._read(root / 'activations' / (operation + '.json'))
    request = c._read(root / 'operations' / operation / 'request.json')
    result = c._read(root / 'operations' / operation / 'result.json')
    if request.get('kind') != 'ROLLBACK' or not record.get('retained_branch') or result.get('state') != 'RECOVERY_REQUIRED':
        c._fail('RECOVERY_NOT_ROLLBACK', 'No completed receipt-bound rollback branch')
    for key in ('installation_id', 'generation', 'runtime_generation', 'release_id', 'manifest_sha256', 'fencing_epoch'):
        if record['activation'].get(key) != current.get(key):
            c._fail('RECOVERY_INVALID_SNAPSHOT', 'Activation does not match rollback receipt')
    runtime = c._runtime(root, current)
    retained = record['retained_branch']
    original = c._runtime(root, {'runtime_generation': retained['runtime_generation']})
    branch = _inside(root, retained['restored_copy'], 'retained_branches')
    if branch != root / 'retained_branches' / operation or retained['runtime_generation'] != record['previous_activation']['runtime_generation']:
        c._fail('RECOVERY_INVALID_SNAPSHOT', 'Retained branch identity mismatch')
    c._offline(runtime)
    c._offline(original)
    baseline = _backup_source(root, record['backup'])
    branch_backup = _backup_source(root, retained['verified_backup'])
    # Authoritative current credentials remain private and are never copied from history.
    credential_binding = c._sha(c._tokens(root))
    package = c._package(root, c._id(release_id))
    build_approval_binding = c._sha(c._read(root / 'controller' / 'approved-builds.json')['entries'][release_id])
    views = {name: facts(path) for name, path in [('active', runtime), ('baseline', baseline), ('retained', branch), ('retained_backup', branch_backup), ('original_retained', original)]}
    # Read-only SQLite can materialize WAL/SHM sidecars. Their existence is not
    # a business change; the coherent logical snapshots include committed WAL.
    # Freeze authoritative facts, not the incidental list of excluded files.
    for view in views.values():
        view.pop('excluded', None)
    issues = []
    if views['active']['digest'] != views['baseline']['digest']:
        issues.append({'code': 'RECOVERY_ACTIVE_DIVERGED', 'scope': 'active', 'message': '回滚后分支出现未解释业务变化；保留全部事实，禁止自动合并。'})
    if not (views['retained']['digest'] == views['retained_backup']['digest'] == views['original_retained']['digest']):
        issues.append({'code': 'RECOVERY_BRANCH_CHANGED', 'scope': 'retained', 'message': '保留分支、原分支或备份不一致；须调查差异，不能覆盖。'})
    try:
        schemas = c._compatibility(package, branch, target=True)
    except Exception as exc:
        schemas = None
        issues.append({'code': 'RECOVERY_COMPATIBILITY', 'scope': 'package', 'message': '目标可信包不能原样读写所选分支；恢复流程不会执行迁移。', 'cause_code': getattr(exc, 'code', type(exc).__name__)})
    issues.extend(blockers(branch))
    safety_changes = _safety_changes(baseline, branch, views)
    if safety_changes:
        issues.append({'code': 'RECOVERY_POLICY_CHANGED', 'scope': 'configuration_and_authority', 'tables': safety_changes,
                       'message': '所选分支的配置、预算限额或运行授权与回滚基线不同；当前恢复不能批准这些变更，保持受限等待单独裁决。'})
    snapshot = {'activation': current, 'rollback_operation_id': operation, 'rollback_record_sha256': c._sha(record),
                'source_branch': {'runtime_generation': retained['runtime_generation'], 'path': str(branch), 'backup': retained['verified_backup']},
                'baseline_backup': record['backup'], 'facts': views, 'release_id': release_id,
                'manifest_sha256': package['manifest_sha256'], 'environment_fingerprint': package['environment_fingerprint'],
                'config_sha256': c._config_digest(branch), 'schema': schemas, 'credential_binding': credential_binding,
                'build_approval_binding': build_approval_binding,
                'blockers': issues, 'safety_policy_changes': safety_changes,
                'safety_summary': {'baseline': _safety_summary(baseline), 'retained': _safety_summary(branch),
                                   'policy_tables_requiring_separate_decision': safety_changes},
                'planned_effects': {'business_stopped': True, 'automatic_start': False, 'automatic_merge': False,
                    'migration_executed': False, 'live_enabled': False, 'records_deleted': 0,
                    'declared_mutations': ['runtime_controls STOP', 'runtime object version increment', 'append recovery audit event']}}
    return snapshot, package


def _public(plan):
    snapshot = plan['snapshot']
    return {'preview_id': plan['preview_id'], 'preview_sha256': plan['preview_sha256'], 'created_at': plan['created_at'],
            'status': 'BLOCKED' if snapshot['blockers'] else 'READY_FOR_EXPLICIT_APPROVAL',
            'expected_generation': snapshot['activation']['generation'], 'release_id': snapshot['release_id'],
            'source_branch': {'rollback_operation_id': snapshot['rollback_operation_id'],
                              'runtime_generation': snapshot['source_branch']['runtime_generation'], 'selection': 'RECEIPT_BOUND_RETAINED_BRANCH'},
            'checks': {'active_matches_baseline': snapshot['facts']['active']['digest'] == snapshot['facts']['baseline']['digest'],
                       'retained_matches_backup': snapshot['facts']['retained']['digest'] == snapshot['facts']['retained_backup']['digest'],
                       'schema': snapshot['schema'], 'business_fact_digests': {k: v['digest'] for k, v in snapshot['facts'].items()},
                       'excluded_nonbusiness': ['worker_presence rows only; schema retained',
                           'explicit controller sidecars/logs/backups; no business asset exclusion',
                           'SQLite WAL/SHM filenames; committed WAL included in logical facts']},
            'differences': {**_diff(snapshot['facts']['baseline'], snapshot['facts']['retained']), 'safety_summary': snapshot['safety_summary']},
            'blockers': snapshot['blockers'], 'planned_effects': snapshot['planned_effects'],
            'operator_identity_scope': 'declared local operator; trusted local OS/controller boundary, not authenticated natural-person identity'}


def preview_recovery(install_root, *, release_id):
    root = c._root(install_root)
    with c._locks(root):
        snapshot, _ = _collect(root, release_id)
        plan = {'preview_id': 'recovery_' + uuid.uuid4().hex, 'created_at': c._now(), 'snapshot': snapshot, 'preview_sha256': c._sha(snapshot)}
        c._immutable(root / 'recovery_previews' / (plan['preview_id'] + '.json'), plan)
        return _public(plan)


def read_preview(install_root, *, preview_id):
    root = c._root(install_root)
    with c._locks(root):
        plan = c._read(root / 'recovery_previews' / (c._id(preview_id) + '.json'))
        if plan['preview_sha256'] != c._sha(plan['snapshot']):
            c._fail('RECOVERY_INVALID_SNAPSHOT', 'Stored preview integrity failed')
        return _public(plan)


def _stop_copy(runtime, *, operation_id, actor, reason, preview_id):
    from apps.api.versioning import current_version, advance_version
    with sqlite3.connect(runtime / 'business.sqlite') as conn:
        conn.row_factory = sqlite3.Row
        conn.execute('BEGIN IMMEDIATE')
        before = dict(conn.execute('SELECT * FROM runtime_controls WHERE id=1').fetchone())
        after = {'stopped': 1, 'reason': '回滚分支恢复后保持业务停止；请按恢复检查结果另行批准业务运行。', 'updated_at': c._now()}
        conn.execute('UPDATE runtime_controls SET stopped=1,reason=?,updated_at=? WHERE id=1', (after['reason'], after['updated_at']))
        version = advance_version(conn, 'runtime', current_version(conn, 'runtime'))
        detail = {'operation_id': operation_id, 'preview_id': preview_id, 'before': before, 'after': after,
                  'operator_reason': reason, 'local_uid': os.getuid(), 'identity_scope': 'LOCAL_OPERATOR_DECLARATION', 'runtime_version': version}
        import json
        conn.execute('INSERT INTO audit_events(id,at,actor,action,resource,detail) VALUES(?,?,?,?,?,?)',
                     ('recovery_' + uuid.uuid4().hex, c._now(), actor, 'RELEASE_RECOVERY_KEEP_STOPPED', operation_id, json.dumps(detail, ensure_ascii=False)))
    return {'before_stopped': bool(before['stopped']), 'after_stopped': True, 'runtime_version': version,
            'audit_action': 'RELEASE_RECOVERY_KEEP_STOPPED', 'original_reason_preserved_in_audit': True}


def approve_recovery(install_root, *, preview_id, preview_sha256, expected_generation, operation_id, idempotency_key, actor, reason, confirmation):
    from scripts.release_recovery_facts import facts, blockers
    root = c._root(install_root)
    if confirmation != CONFIRMATION:
        c._fail('RECOVERY_CONFIRMATION_REQUIRED', 'Explicit retained-branch STOP confirmation is required')
    if (not isinstance(actor, str) or not 1 <= len(actor.strip()) <= 120 or not isinstance(reason, str)
            or not 2 <= len(reason.strip()) <= 500 or type(expected_generation) is not int or expected_generation < 1):
        c._fail('RECOVERY_INVALID_APPROVAL', 'Bounded operator, reason and generation are required')
    request = {'kind': 'APPROVE_RECOVERY', 'preview_id': preview_id, 'preview_sha256': preview_sha256,
               'expected_generation': expected_generation, 'actor': actor, 'reason': reason, 'confirmation': confirmation,
               'local_uid': os.getuid()}
    with c._locks(root):
        prior = c._begin(root, operation_id, idempotency_key, request)
        if prior is not None:
            return prior
        plan = c._read(root / 'recovery_previews' / (c._id(preview_id) + '.json'))
        if plan['preview_sha256'] != preview_sha256 or c._sha(plan['snapshot']) != preview_sha256:
            c._fail('RECOVERY_STALE_PREVIEW', 'Approval does not match the frozen preview')
        snapshot, package = _collect(root, plan['snapshot']['release_id'], operation_id)
        if c._sha(snapshot) != preview_sha256 or snapshot['activation']['generation'] != expected_generation:
            c._fail('RECOVERY_STALE_PREVIEW', 'Recovery facts, safety state or approval changed; preview again')
        if snapshot['blockers']:
            c._fail('RECOVERY_BLOCKED', 'Unresolved facts cannot be approved away')
        current = snapshot['activation']
        # Preserve both sources. A fresh verified backup proves the selected whole branch is recoverable.
        backup = c._backup(Path(snapshot['source_branch']['path']))
        activation = c._next(root, package, current, operation_id, 'ACTIVE_RESEARCH')
        target = c._runtime(root, activation)
        c._restore(backup, target)
        if facts(target)['digest'] != snapshot['facts']['retained']['digest']:
            c._fail('RECOVERY_BRANCH_CHANGED', 'Restored facts do not match selected branch')
        if blockers(target):
            c._fail('RECOVERY_BLOCKED', 'Restored branch reconciliation did not pass')
        c._event(root, operation_id, 'RECOVERY_FACTS_VERIFIED', source_digest=snapshot['facts']['retained']['digest'], backup=backup)
        stop_audit = _stop_copy(target, operation_id=operation_id, actor=actor, reason=reason, preview_id=preview_id)
        c._compatibility(package, target, target=True)
        health = c._candidate(root, package, activation, target)
        c._event(root, operation_id, 'RECOVERY_CANDIDATE_HEALTHY', evidence=health, stop_audit=stop_audit)
        return c._publish(root, operation_id, activation, previous_activation=current, backup=backup, candidate_health=health,
                          recovery={'preview_id': preview_id, 'preview_sha256': preview_sha256,
                                    'selected_branch': snapshot['source_branch']['runtime_generation'],
                                    'source_digest': snapshot['facts']['retained']['digest'], 'stop_audit': stop_audit,
                                    'retained_sources': True, 'automatic_start': False, 'automatic_business_resume': False,
                                    'automatic_merge': False, 'live_enabled': False, 'actor': actor, 'reason': reason,
                                    'operator_identity_scope': 'LOCAL_OPERATOR_DECLARATION', 'local_uid': os.getuid()})


approve_recovery = c._record_failure(approve_recovery)
