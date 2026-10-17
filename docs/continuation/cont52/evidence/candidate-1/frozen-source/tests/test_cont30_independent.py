"""Independent preregistered recovery integrity and permission goldens.

Mechanical package fixture is shared; assertions and injected contradictions are
independently selected. Actual candidate processes require a serial test window.
"""
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
import pytest
from scripts import application_releases as c
from scripts import release_recovery as recovery


@contextmanager
def closed_database(path):
    connection=sqlite3.connect(path)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def installation_after_rollback(tmp_path, before_rollback=None, before_upgrade=None):
    from tests.test_cont28_runtime import make_install
    install,_,_=make_install(tmp_path)
    if before_upgrade:before_upgrade(c._runtime(install,c.status(install)['activation']))
    check=c.precheck(install,release_id='fixture-b')
    upgraded=c.activate(install,release_id='fixture-b',precheck_id=check['precheck_id'],operation_id='upgrade',idempotency_key='upgrade',expected_generation=1)
    original=c._runtime(install,upgraded['activation'])
    if before_rollback:before_rollback(original)
    plan=c.plan_rollback(install,target_activation_id='upgrade')
    result=c.rollback(install,plan_id=plan['plan_id'],plan_sha256=plan['plan_sha256'],operation_id='rollback',idempotency_key='rollback',expected_generation=2)
    return install,result,original


def approve(install,preview,**changes):
    args=dict(preview_id=preview['preview_id'],preview_sha256=preview['preview_sha256'],expected_generation=preview['expected_generation'],operation_id='independent-recovery',idempotency_key='independent-recovery',actor='local-independent-review',reason='Preserve exact retained research facts while keeping business stopped',confirmation=recovery.CONFIRMATION)
    args.update(changes)
    return recovery.approve_recovery(install,**args)


def add_budget_limit(runtime):
    with closed_database(runtime/'business.sqlite') as db:
        db.execute("INSERT INTO budgets VALUES('independent',1000,0,0)")


def add_settled_cost(runtime):
    with closed_database(runtime/'business.sqlite') as db:
        db.execute("UPDATE budgets SET spent_cents=37 WHERE category='independent'")
        db.execute("INSERT INTO budget_reservations VALUES('independent-settled','independent',100,37,'SETTLED','2026-10-01T00:00:00+00:00')")


def test_recovery_exact_37_cent_facts_retained_new_generation_stopped_and_idempotent(tmp_path):
    install,rolled,original=installation_after_rollback(tmp_path,add_settled_cost,add_budget_limit)
    from scripts.release_recovery_facts import facts
    old_active=c._runtime(install,rolled['activation']);before=facts(old_active)['digest'];later=facts(original)['digest']
    preview=recovery.preview_recovery(install,release_id='fixture-b')
    assert preview['status']=='READY_FOR_EXPLICIT_APPROVAL',preview
    assert preview['source_branch']['runtime_generation']==original.name
    result=approve(install,preview);new=c._runtime(install,result['activation'])
    assert new!=old_active and new!=original
    assert result['activation']['mode']=='ACTIVE_RESEARCH'
    assert result['recovery']['automatic_start'] is False
    with closed_database(new/'business.sqlite') as db:
        assert db.execute("SELECT spent_cents,reserved_cents FROM budgets WHERE category='independent'").fetchone()==(37,0)
        assert db.execute("SELECT actual_cents FROM budget_reservations WHERE id='independent-settled'").fetchone()==(37,)
        assert db.execute('SELECT stopped FROM runtime_controls WHERE id=1').fetchone()==(1,)
        assert db.execute("SELECT COUNT(*) FROM audit_events WHERE action='RELEASE_RECOVERY_KEEP_STOPPED'").fetchone()==(1,)
    assert facts(old_active)['digest']==before and facts(original)['digest']==later
    assert not (new/'processes.json').exists()
    generations=set((install/'generations').iterdir())
    assert approve(install,preview)==result
    assert set((install/'generations').iterdir())==generations
    with pytest.raises(c.ReleaseError) as error:approve(install,preview,reason='Changed approval reason')
    assert error.value.code=='IDEMPOTENCY_CONFLICT'


def test_existing_global_stop_is_preserved_not_a_recovery_dead_end(tmp_path):
    def stop(runtime):
        with closed_database(runtime/'business.sqlite') as db:
            db.execute("UPDATE runtime_controls SET stopped=1,reason='original protective stop' WHERE id=1")
    install,_,_=installation_after_rollback(tmp_path,stop)
    preview=recovery.preview_recovery(install,release_id='fixture-b')
    assert preview['status']=='READY_FOR_EXPLICIT_APPROVAL',preview
    result=approve(install,preview)
    with closed_database(c._runtime(install,result['activation'])/'business.sqlite') as db:
        assert db.execute('SELECT stopped FROM runtime_controls WHERE id=1').fetchone()==(1,)
        detail=json.loads(db.execute("SELECT detail FROM audit_events WHERE action='RELEASE_RECOVERY_KEEP_STOPPED'").fetchone()[0])
        assert detail['before']['reason']=='original protective stop'


@pytest.mark.parametrize('mutation',['active_fact','retained_asset','credentials'])
def test_approval_rechecks_actual_facts_and_private_credential_binding(tmp_path,mutation):
    install,rolled,original=installation_after_rollback(tmp_path)
    preview=recovery.preview_recovery(install,release_id='fixture-b')
    assert preview['status']=='READY_FOR_EXPLICIT_APPROVAL',preview
    pointer=(install/'activation.json').read_bytes()
    if mutation=='active_fact':
        with closed_database(c._runtime(install,rolled['activation'])/'business.sqlite') as db:
            db.execute("UPDATE runtime_controls SET reason='unreviewed branch change' WHERE id=1")
    elif mutation=='retained_asset':
        branch=Path(rolled['retained_branch']['restored_copy']);(branch/'datasets').mkdir(exist_ok=True)
        (branch/'datasets/unreviewed.txt').write_text('new unreviewed asset')
    else:
        path=install/'controller/auth_tokens.json';tokens=json.loads(path.read_text());tokens['owner']='independent-replaced-controller-credential';path.write_text(json.dumps(tokens))
    with pytest.raises(c.ReleaseError) as error:approve(install,preview)
    assert error.value.code=='RECOVERY_STALE_PREVIEW'
    assert (install/'activation.json').read_bytes()==pointer


def test_unknown_125_cent_cost_cannot_be_approved_as_zero(tmp_path):
    def unknown(runtime):
        with closed_database(runtime/'business.sqlite') as db:
            db.execute("UPDATE budgets SET reserved_cents=125 WHERE category='independent'")
            db.execute("INSERT INTO budget_reservations VALUES('independent-pending','independent',125,NULL,'RESERVED','2026-10-01T00:00:00+00:00')")
    install,_,original=installation_after_rollback(tmp_path,unknown,add_budget_limit)
    preview=recovery.preview_recovery(install,release_id='fixture-b')
    assert preview['status']=='BLOCKED'
    assert any(x['code']=='RECOVERY_COST_UNKNOWN' for x in preview['blockers'])
    with pytest.raises(c.ReleaseError) as error:approve(install,preview)
    assert error.value.code=='RECOVERY_BLOCKED'
    with closed_database(original/'business.sqlite') as db:
        assert db.execute("SELECT actual_cents FROM budget_reservations WHERE id='independent-pending'").fetchone()==(None,)
        assert db.execute("SELECT reserved_cents FROM budgets WHERE category='independent'").fetchone()==(125,)


def test_preview_digest_does_not_expose_controller_credentials(tmp_path):
    install,_,_=installation_after_rollback(tmp_path)
    preview=recovery.preview_recovery(install,release_id='fixture-b')
    public=json.dumps(preview)
    tokens=json.loads((install/'controller/auth_tokens.json').read_text())
    assert 'credential_binding' not in public
    assert c._sha(tokens) not in public
    assert all(value not in public for value in tokens.values())
    assert recovery.read_preview(install,preview_id=preview['preview_id'])==preview


def test_candidate_failure_preserves_restricted_pointer_and_original_facts(tmp_path,monkeypatch):
    install,_,original=installation_after_rollback(tmp_path,add_settled_cost,add_budget_limit)
    preview=recovery.preview_recovery(install,release_id='fixture-b')
    pointer=(install/'activation.json').read_bytes()
    from scripts.release_recovery_facts import facts
    before=facts(original)['digest']
    def failed(*args):raise OSError('independent candidate probe failure')
    monkeypatch.setattr(c,'_candidate',failed)
    with pytest.raises(OSError):approve(install,preview)
    assert (install/'activation.json').read_bytes()==pointer
    assert facts(original)['digest']==before
    assert c.status(install)['activation']['mode']=='RECOVERY_REQUIRED'


def test_package_schema_compatibility_cannot_be_approved_away(tmp_path):
    install,_,_=installation_after_rollback(tmp_path)
    preview=recovery.preview_recovery(install,release_id='fixture-a')
    assert preview['status']=='BLOCKED'
    assert any(b['code']=='RECOVERY_COMPATIBILITY' for b in preview['blockers'])
    with pytest.raises(c.ReleaseError) as error:approve(install,preview)
    assert error.value.code=='RECOVERY_BLOCKED'


@pytest.mark.parametrize('change',['raise_limit','new_category'])
def test_recovery_budget_authority_change_requires_separate_decision(tmp_path,change):
    def changed(runtime):
        with closed_database(runtime/'business.sqlite') as db:
            if change=='raise_limit':db.execute("UPDATE budgets SET limit_cents=100000 WHERE category='independent'")
            else:db.execute("INSERT INTO budgets VALUES('new-authority',1000,0,0)")
    install,_,_=installation_after_rollback(tmp_path,changed,add_budget_limit)
    preview=recovery.preview_recovery(install,release_id='fixture-b')
    assert preview['status']=='BLOCKED'
    assert any(b['code']=='RECOVERY_POLICY_CHANGED' for b in preview['blockers'])
    with pytest.raises(c.ReleaseError) as error:approve(install,preview)
    assert error.value.code=='RECOVERY_BLOCKED'


def test_recovery_financial_replay_checks_lot_cost_not_only_cash_quantity(tmp_path):
    from types import SimpleNamespace
    from tests.test_cont30_facts import runtime
    from apps.api import ledger
    from scripts import release_recovery_facts as rf
    root=runtime(tmp_path)
    request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(var_dir=root)))
    account=ledger.create_account(ledger.AccountInput(name='independent golden',initial_cash='10000.00'),request)
    order=ledger.create_order(account['id'],ledger.OrderInput(symbol='600000.SH',side='BUY',quantity=100,price='10.00',trade_date='2026-10-08'),request)
    fill=ledger.FillInput(execution_id='unique-independent',quantity=100,price='10.00',trade_date='2026-10-08')
    ledger.fill_order(order['id'],fill,request)
    for _ in range(10):assert ledger.fill_order(order['id'],fill,request)['duplicate'] is True
    with closed_database(root/'ledger_shadow.sqlite') as db:
        assert db.execute('SELECT cash FROM accounts').fetchone()==(899500,)
        assert db.execute('SELECT quantity,cost FROM lots').fetchone()==(100,100500)
        assert db.execute('SELECT COUNT(*) FROM fills').fetchone()==(1,)
    assert rf.reconcile_ledger(root)['status']=='EXACT'
    with closed_database(root/'ledger_shadow.sqlite') as db:
        db.execute('UPDATE lots SET cost=cost-1')
    # One-cent basis loss affects future realized P&L despite unchanged balances.
    assert rf.reconcile_ledger(root)['status']=='MISMATCH'


def test_stopped_training_unknown_total_fee_is_not_settled_by_recovery(tmp_path):
    from tests.test_cont30_facts import runtime
    from apps.api.core import digest
    from scripts import release_recovery_facts as rf
    root=runtime(tmp_path)
    # Synthetic persisted process-absence proof, not an actual PID inspection.
    snapshot={'cost_basis':{'kind':'LOCAL_NO_EXTERNAL_CALLS','external_api_cost_cny':'0.00','total_cost_status':'KNOWN'}}
    binding={'job_id':'independent-training','attempt':3,'fence':7,'status':'CAPTURED_MANAGED_PROCESS','domain':{'boot_id':'synthetic-independent'},'process':{'pid':123,'created':1.0}}
    receipt={'job_id':'independent-training','request':{'expected_attempt':3,'expected_fence':7},'binding_sha256':digest(binding),'released':'CONCURRENCY_ONLY','attempts_refunded':0,'probe':{'status':'DEAD','stopped_confirmed':True},'total_cost_status':'UNKNOWN'}
    with closed_database(root/'business.sqlite') as db:
        db.execute("INSERT INTO jobs(id,kind,payload,status,created_at,updated_at,attempt,fence) VALUES('independent-training','model_train','{}','FAILED','now','now',3,7)")
        db.execute('INSERT INTO training_reservations VALUES(?,?,?,?,?)',('independent-training',json.dumps(snapshot),digest(snapshot),'STOP_CONFIRMED',None))
        db.execute('INSERT INTO training_attempts VALUES(?,?,?,?,?)',('independent-training',3,'STOP_CONFIRMED','now',None))
        db.execute('INSERT INTO training_process_bindings VALUES(?,?,?,?,?)',('independent-training',3,7,json.dumps(binding),digest(binding)))
        db.execute('INSERT INTO training_reconciliations VALUES(?,?,?)',('independent-training',json.dumps(receipt),digest(receipt)))
    before=rf.facts(root)['digest']
    result={item['code'] for item in rf.blockers(root)}
    assert 'RECOVERY_TRAINING_TOTAL_COST_UNKNOWN' in result
    assert 'RECOVERY_TRAINING_STOP_PROOF_MISSING' not in result
    assert rf.facts(root)['digest']==before
    with closed_database(root/'business.sqlite') as db:
        assert db.execute('SELECT actual_wall_seconds FROM training_reservations').fetchone()==(None,)
        assert json.loads(db.execute('SELECT payload FROM training_reconciliations').fetchone()[0])['total_cost_status']=='UNKNOWN'


def test_rollback_inventory_ignores_only_corresponding_sqlite_shm_cache(tmp_path):
    runtime=tmp_path/'runtime';runtime.mkdir()
    with closed_database(runtime/'business.sqlite') as db:
        db.execute('CREATE TABLE authoritative(id INTEGER PRIMARY KEY,value TEXT)')
        db.execute("INSERT INTO authoritative VALUES(1,'original fact')")
    # A cache sidecar without an active reader is disposable, unlike its database.
    cache=runtime/'business.sqlite-shm';cache.write_bytes(b'first cache representation')
    before=c._inventory(runtime)
    cache.write_bytes(b'another cache representation')
    assert c._inventory(runtime)==before
    orphan=runtime/'unbound.sqlite-shm';orphan.write_bytes(b'unclassified data')
    assert c._inventory(runtime)!=before
    assert 'unbound.sqlite-shm' in {v['path'] for v in c._inventory(runtime)['files']}


def test_rollback_inventory_still_binds_actual_committed_wal_changes(tmp_path):
    runtime=tmp_path/'runtime';runtime.mkdir()
    connection=sqlite3.connect(runtime/'business.sqlite')
    try:
        assert connection.execute('PRAGMA journal_mode=WAL').fetchone()[0]=='wal'
        connection.execute('PRAGMA wal_autocheckpoint=0')
        connection.execute('CREATE TABLE authoritative(id INTEGER PRIMARY KEY,value TEXT)');connection.commit()
        before=c._inventory(runtime)
        connection.execute("INSERT INTO authoritative VALUES(1,'committed after preview')");connection.commit()
        after=c._inventory(runtime)
        old={r['path']:r['sha256'] for r in before['files']};new={r['path']:r['sha256'] for r in after['files']}
        assert 'business.sqlite-wal' in old and 'business.sqlite-wal' in new
        assert old['business.sqlite-wal']!=new['business.sqlite-wal']
        assert before!=after
        assert connection.execute('SELECT value FROM authoritative').fetchone()==('committed after preview',)
    finally:connection.close()
