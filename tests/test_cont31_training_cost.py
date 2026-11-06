"""Synthetic accounting evidence only; no provider bill or real model run."""
import copy
import json
import sqlite3
import pytest
from apps.api import training_cost_settlement as cost
from scripts import release_recovery_facts as facts
from scripts import release_training_cost as controller
from scripts.application_releases import ReleaseError
from tests.test_cont30_facts import runtime, write


def training_runtime(tmp_path, stopped=False):
    root = runtime(tmp_path)
    write(root, "INSERT INTO jobs(id,kind,payload,status,created_at,updated_at,attempt,fence) VALUES('j','model_train','{}','FAILED','now','now',1,2)")
    snapshot = {'cost_basis': {'kind': 'LOCAL_NO_EXTERNAL_CALLS', 'external_api_cost_cny': '0.00', 'total_cost_status': 'UNKNOWN'}}
    status = 'STOP_CONFIRMED' if stopped else 'FAILED'
    write(root, 'INSERT INTO training_reservations VALUES(?,?,?,?,?)', ('j', json.dumps(snapshot), cost.sha(snapshot), status, None))
    write(root, 'INSERT INTO training_attempts VALUES(?,?,?,?,?)', ('j', 1, 'STOP_CONFIRMED' if stopped else 'FINISHED', 'now', None))
    if stopped:
        binding = {'job_id': 'j', 'attempt': 1, 'fence': 2, 'status': 'CAPTURED_MANAGED_PROCESS', 'domain': {'boot_id': 'synthetic'}, 'process': {'pid': 123, 'created': 1.0}}
        proof = {'job_id': 'j', 'request': {'expected_attempt': 1, 'expected_fence': 2}, 'binding_sha256': cost.sha(binding), 'released': 'CONCURRENCY_ONLY', 'attempts_refunded': 0, 'probe': {'status': 'DEAD', 'stopped_confirmed': True}, 'total_cost_status': 'UNKNOWN'}
        write(root, 'INSERT INTO training_process_bindings VALUES(?,?,?,?,?)', ('j', 1, 2, json.dumps(binding), cost.sha(binding)))
        write(root, 'INSERT INTO training_reconciliations VALUES(?,?,?)', ('j', json.dumps(proof), cost.sha(proof)))
    return root


def declared():
    return cost.declaration({'local_compute': '0.37', 'energy': '0.00', 'other': '0.00'},
        {k: 'Synthetic accounting fixture; full historical scope, explicitly allocated amount.' for k in cost.COMPONENTS},
        'test-owner', 'Synthetic accounting evidence only', cost.CONFIRMATION)


def receipt_for(root):
    return cost.build_receipt(controller.read_context(root, 'j'), declared(),
        {'source_facts_sha256': facts.facts(root)['digest']}, '2026-10-13T00:00:00+00:00', 1000)



def assert_same_logical_facts(left, right):
    # WAL/SHM presence may change when the last connection closes. Their committed
    # contents are already represented by the exact databases snapshot/digest.
    assert {k:v for k,v in left.items() if k!='excluded'} == {k:v for k,v in right.items() if k!='excluded'}
    sidecars={name+suffix+' (logical SQLite snapshot includes committed WAL)'
              for name in left['databases'] for suffix in ('-wal','-shm')}
    assert set(left['excluded']) ^ set(right['excluded']) <= sidecars
    assert [v for v in left['excluded'] if v not in sidecars] == [v for v in right['excluded'] if v not in sidecars]

@pytest.mark.parametrize('stopped', [False, True])
def test_nonzero_settlement_closes_only_cost_gap_preserving_unknown_history(tmp_path, stopped):
    root = training_runtime(tmp_path, stopped)
    assert {x['code'] for x in facts.blockers(root)} == {'RECOVERY_TRAINING_TOTAL_COST_UNKNOWN'}
    before = facts.facts(root)
    receipt = receipt_for(root)
    assert receipt['payload']['declaration']['total_cost_cny'] == '0.37'
    assert facts.blockers(root, cost_settlements=[receipt]) == []
    assert_same_logical_facts(facts.facts(root), before)
    controller.apply_settlements(root, [receipt])
    assert facts.blockers(root) == []
    after = facts.facts(root)
    controller.apply_settlements(root, [receipt])
    assert_same_logical_facts(facts.facts(root), after)
    with sqlite3.connect(root / 'business.sqlite') as c:
        assert json.loads(c.execute('SELECT snapshot FROM training_reservations').fetchone()[0])['cost_basis']['total_cost_status'] == 'UNKNOWN'
        assert c.execute('SELECT actual_wall_seconds FROM training_reservations').fetchone()[0] is None
        if stopped:
            assert json.loads(c.execute('SELECT payload FROM training_reconciliations').fetchone()[0])['total_cost_status'] == 'UNKNOWN'
        assert c.execute("SELECT COUNT(*) FROM audit_events WHERE action=?", (cost.ACTION,)).fetchone()[0] == 1


@pytest.mark.parametrize('mutation', ['amount', 'digest', 'attempt', 'fence', 'source', 'evidence'])
def test_receipt_tampering_never_clears_blockers(tmp_path, mutation):
    root = training_runtime(tmp_path)
    receipt = receipt_for(root)
    if mutation == 'amount': receipt['payload']['declaration']['total_cost_cny'] = '0.00'
    if mutation == 'digest': receipt['sha256'] = '0' * 64
    if mutation in ('attempt', 'fence'): receipt['payload']['context'][mutation] += 1
    if mutation == 'source': receipt['payload']['source_binding']['source_facts_sha256'] = '0' * 64
    if mutation == 'evidence': receipt['payload']['declaration']['evidence']['energy'] = 'unverified zero'
    if mutation != 'digest': receipt['sha256'] = cost.sha(receipt['payload'])
    codes = {x['code'] for x in facts.blockers(root, cost_settlements=[receipt])}
    assert 'RECOVERY_TRAINING_COST_SETTLEMENT_INVALID' in codes


@pytest.mark.parametrize('value', [None, 0, 0.37, '0', '0.001', '-1.00', 'NaN', '1e2', '10000000.00'])
def test_missing_or_non_exact_amounts_rejected(value):
    d = declared()
    d['components_cny']['energy'] = value
    with pytest.raises(ValueError):
        cost.declaration(d['components_cny'], d['evidence'], d['actor'], d['reason'], cost.CONFIRMATION)


def test_conflict_and_batch_failure_are_atomic(tmp_path):
    root = training_runtime(tmp_path)
    first = receipt_for(root)
    bad = copy.deepcopy(first); bad['payload']['declaration']['total_cost_cny'] = '0.00'
    bad['sha256'] = cost.sha(bad['payload'])
    with pytest.raises(ReleaseError): controller.apply_settlements(root, [first, bad])
    with sqlite3.connect(root / 'business.sqlite') as c:
        assert c.execute('SELECT COUNT(*) FROM audit_events WHERE action=?', (cost.ACTION,)).fetchone()[0] == 0
    controller.apply_settlements(root, [first])
    other = copy.deepcopy(first); other['payload']['declaration']['reason'] = 'Different accounting rationale'
    other['sha256'] = cost.sha(other['payload'])
    with pytest.raises(ReleaseError, match='cannot be rewritten'): controller.apply_settlements(root, [other])


@pytest.mark.parametrize('mutation', ['running', 'missing_attempt', 'external', 'changed_snapshot'])
def test_unresolved_execution_and_external_costs_cannot_be_declared(tmp_path, mutation):
    root = training_runtime(tmp_path)
    if mutation == 'running': write(root, "UPDATE training_attempts SET status='OUTCOME_UNKNOWN'")
    if mutation == 'missing_attempt': write(root, "UPDATE jobs SET attempt=2")
    if mutation in ('external', 'changed_snapshot'):
        with sqlite3.connect(root / 'business.sqlite') as c:
            c.execute('DROP TRIGGER training_snapshot_no_update')
            snapshot = {'cost_basis': {'kind': 'EXTERNAL_UNKNOWN', 'external_api_cost_cny': None}}
            c.execute('UPDATE training_reservations SET snapshot=?,sha256=?', (json.dumps(snapshot), cost.sha(snapshot) if mutation == 'external' else '0'*64))
    with pytest.raises(ReleaseError): controller.read_context(root, 'j')


def test_duplicate_and_orphan_receipts_rejected(tmp_path):
    root = training_runtime(tmp_path); receipt = receipt_for(root)
    assert 'RECOVERY_TRAINING_COST_SETTLEMENT_INVALID' in {x['code'] for x in facts.blockers(root, cost_settlements=[receipt, receipt])}
    orphan = copy.deepcopy(receipt); orphan['payload']['context']['job_id'] = 'missing'; orphan['sha256'] = cost.sha(orphan['payload'])
    assert 'RECOVERY_TRAINING_COST_SETTLEMENT_ORPHAN' in {x['code'] for x in facts.blockers(root, cost_settlements=[orphan])}


@pytest.mark.parametrize('field', ['databases', 'assets', 'digest', 'excluded'])
def test_logical_facts_comparison_does_not_hide_business_or_other_exclusion_changes(tmp_path, field):
    before=facts.facts(training_runtime(tmp_path))
    changed=copy.deepcopy(before)
    if field=='databases':changed[field]['business.sqlite']['independent_change']='must not be ignored'
    elif field=='assets':changed[field]['new-evidence']='different bytes'
    elif field=='digest':changed[field]='0'*64
    else:changed[field].append('unexpected excluded business evidence')
    with pytest.raises(AssertionError):assert_same_logical_facts(changed,before)
