"""Pure-data recovery evidence: no TestClient, service processes or providers."""
import json
import sqlite3
import shutil
from pathlib import Path
import pytest
from scripts import release_recovery_facts as rf
from scripts.application_releases import ReleaseError


def runtime(tmp_path):
    from apps.api.core import init_core
    from apps.api.jobs import init_jobs
    from apps.api.budgets import init_db as budgets
    from apps.api.training_recovery import init_db as training
    from apps.api.shadow_runtime import init_db as shadow
    from apps.api.artifact_publication import init_artifacts
    from apps.api import ledger
    root=tmp_path/'runtime';root.mkdir()
    init_core(root);init_jobs(root);budgets(root);training(root);shadow(root);init_artifacts(root)
    with sqlite3.connect(root/'research_catalog.sqlite') as c:
        c.execute('CREATE TABLE research_item(id TEXT PRIMARY KEY)');c.execute('CREATE TABLE research_version(id TEXT PRIMARY KEY)')
    with sqlite3.connect(root/'ledger_shadow.sqlite') as c:ledger.schema(c)
    return root


def write(root,sql,args=(),db='business.sqlite'):
    with sqlite3.connect(root/db) as c:c.execute(sql,args)


def codes(root):return {r['code'] for r in rf.blockers(root)}


def test_facts_ignore_only_heartbeat_rows_not_schema_or_sequence(tmp_path):
    root=runtime(tmp_path);before=rf.facts(root)
    write(root,'INSERT INTO worker_presence VALUES(?,?)',('worker',123))
    assert rf.facts(root)['digest']==before['digest']
    write(root,'INSERT INTO audit_events VALUES(?,?,?,?,?,?)',('a','now','owner','action','x','secret-row-value'))
    after=rf.facts(root)
    assert after['digest']!=before['digest'] and 'secret-row-value' not in json.dumps(after)
    write(root,'ALTER TABLE worker_presence ADD COLUMN evidence TEXT')
    assert rf.facts(root)['databases']['business.sqlite']['schema_sha256']!=after['databases']['business.sqlite']['schema_sha256']


def test_sqlite_sequence_is_business_fact_even_when_table_empty(tmp_path):
    root=runtime(tmp_path)
    write(root,'CREATE TABLE sequence_golden(id INTEGER PRIMARY KEY AUTOINCREMENT,value TEXT)')
    before=rf.facts(root)
    write(root,"INSERT INTO sequence_golden(value) VALUES('one')")
    write(root,'DELETE FROM sequence_golden')
    after=rf.facts(root)
    assert before['databases']['business.sqlite']['tables']['sequence_golden']==after['databases']['business.sqlite']['tables']['sequence_golden']
    assert before['digest']!=after['digest']


def test_log_sidecar_exclusions_do_not_change_digest_but_asset_does(tmp_path):
    root=runtime(tmp_path);before=rf.facts(root)
    (root/'auth_tokens.json').write_text('{"secret":"not-exported"}')
    (root/'logs').mkdir();(root/'logs/runtime.log').write_text('secret runtime log')
    assert rf.facts(root)['digest']==before['digest']
    assert 'auth_tokens.json' in rf.facts(root)['excluded']
    (root/'raw_inputs').mkdir();(root/'raw_inputs/data.csv').write_text('data')
    assert rf.facts(root)['digest']!=before['digest']


def test_unknown_root_pending_and_symlink_in_excluded_backup_refused(tmp_path):
    root=runtime(tmp_path);(root/'unknown.pending').write_text('x')
    with pytest.raises(ReleaseError,match='Unclassified'):rf.facts(root)
    (root/'unknown.pending').unlink();(root/'backups').mkdir();(root/'backups/escape').symlink_to(tmp_path)
    with pytest.raises(ReleaseError,match='Symlink'):rf.facts(root)


def test_committed_wal_is_hashed_logically(tmp_path):
    root=runtime(tmp_path);before=rf.facts(root)
    c=sqlite3.connect(root/'business.sqlite');c.execute('PRAGMA journal_mode=WAL')
    try:
        c.execute("INSERT INTO audit_events VALUES('wal','now','owner','action','x','committed')");c.commit()
        assert (root/'business.sqlite-wal').exists()
        assert rf.facts(root)['digest']!=before['digest']
        assert rf.facts(root)['databases']['business.sqlite']['tables']['audit_events']['count']==1
    finally:c.close()


def test_integrity_and_foreign_key_fail_closed(tmp_path):
    root=runtime(tmp_path)
    write(root,"INSERT INTO job_events(job_id,at,event,detail) VALUES('missing','now','x','{}')")
    with pytest.raises(ReleaseError) as exc:rf.facts(root)
    assert exc.value.code=='RECOVERY_FOREIGN_KEY'
    assert 'RECOVERY_FOREIGN_KEY' in codes(root)


def test_row_and_file_limits_have_explicit_code(tmp_path,monkeypatch):
    root=runtime(tmp_path);monkeypatch.setattr(rf,'MAX_TABLE_ROWS',0)
    with pytest.raises(ReleaseError) as exc:rf.facts(root)
    assert exc.value.code=='RECOVERY_REVIEW_LIMIT'
    monkeypatch.setattr(rf,'MAX_TABLE_ROWS',100000);monkeypatch.setattr(rf,'MAX_FILE_BYTES',1)
    with pytest.raises(ReleaseError) as exc:rf.facts(root)
    assert exc.value.code=='RECOVERY_REVIEW_LIMIT'


def test_unknown_database_hashed_and_blocks_recovery(tmp_path):
    root=runtime(tmp_path);write(root,'CREATE TABLE external_execution(id TEXT)',db='unrecognized.sqlite')
    assert 'unrecognized.sqlite' in rf.facts(root)['databases']
    assert 'RECOVERY_UNKNOWN_DATABASE' in codes(root)


def test_all_nonterminal_jobs_and_unknown_request_block(tmp_path):
    root=runtime(tmp_path)
    for i,state in enumerate(('QUEUED','RUNNING','BUDGET_BLOCKED','CANCEL_REQUESTED','ALIEN')):
        write(root,'INSERT INTO jobs(id,kind,payload,status,created_at,updated_at) VALUES(?,?,?,?,?,?)',(str(i),'document_translate','{}',state,'now','now'))
    write(root,"INSERT INTO api_idempotency VALUES('key','hash',0,'{}','now')")
    result=rf.blockers(root)
    assert next(r for r in result if r['code']=='RECOVERY_JOBS_NONTERMINAL')['count']==5
    assert 'RECOVERY_REQUEST_OUTCOME_UNKNOWN' in {r['code'] for r in result}


def test_unknown_cost_and_budget_imbalance_not_zero(tmp_path):
    root=runtime(tmp_path)
    write(root,"INSERT INTO budgets VALUES('translation',1000,37,125)")
    write(root,"INSERT INTO budget_reservations VALUES('r','translation',125,NULL,'RESERVED','now')")
    assert {'RECOVERY_COST_UNKNOWN','RECOVERY_BUDGET_TOTAL_MISMATCH'}<=codes(root)


def test_clean_account_replays_and_cash_tampering_blocks(tmp_path):
    from apps.api import ledger
    root=runtime(tmp_path)
    with sqlite3.connect(root/'ledger_shadow.sqlite') as c:
        c.row_factory=sqlite3.Row
        c.execute("INSERT INTO accounts(id,name,environment,initial_cash,cash,created_at) VALUES('a','synthetic','shadow',10000,10000,'now')")
        ledger.event(c,'a','ACCOUNT_OPENED',cash_delta=10000,details={'environment':'shadow'})
    assert rf.reconcile_ledger(root)['status']=='EXACT'
    assert codes(root)==set()
    write(root,"UPDATE accounts SET cash=9999 WHERE id='a'",db='ledger_shadow.sqlite')
    assert rf.reconcile_ledger(root)['status']=='MISMATCH'
    assert 'CASH_REPLAY_MISMATCH' in codes(root)


def test_hash_chain_and_unknown_event_types_block(tmp_path):
    from apps.api import ledger
    root=runtime(tmp_path)
    with sqlite3.connect(root/'ledger_shadow.sqlite') as c:
        c.row_factory=sqlite3.Row;c.execute("INSERT INTO accounts(id,name,environment,initial_cash,cash,created_at) VALUES('a','synthetic','shadow',100,100,'now')")
        ledger.event(c,'a','ACCOUNT_OPENED',cash_delta=100)
        ledger.event(c,'a','UNKNOWN_EXECUTION')
    assert 'UNKNOWN_EVENT_TYPE' in codes(root)
    write(root,'DROP TRIGGER ledger_no_update',db='ledger_shadow.sqlite')
    write(root,"UPDATE ledger_events SET previous_hash='tampered' WHERE event_type='UNKNOWN_EXECUTION'",db='ledger_shadow.sqlite')
    assert 'EVENT_HASH_CHAIN_MISMATCH' in codes(root)


def test_missing_required_schema_and_unresolved_publication_are_blockers(tmp_path):
    root=runtime(tmp_path)
    write(root,"INSERT INTO artifact_publications VALUES('p','unknown','x','t','VERIFIED','now','now',NULL,NULL,NULL)",db='artifact_publication.sqlite')
    assert 'RECOVERY_ARTIFACT_UNRESOLVED' in codes(root)
    write(root,'DROP TABLE training_attempts')
    assert 'RECOVERY_REQUIRED_TABLE_MISSING' in codes(root)


def test_preserved_global_stop_is_safe_but_missing_stop_row_is_not(tmp_path):
    root=runtime(tmp_path);before=rf.facts(root)['digest']
    write(root,"UPDATE runtime_controls SET stopped=1,reason='retain previous stop'")
    assert codes(root)==set()
    assert rf.facts(root)['digest']!=before
    write(root,'DELETE FROM runtime_controls')
    assert 'RECOVERY_GLOBAL_STOP_STATE_INVALID' in codes(root)


def test_actual_backup_digest_matches_source_without_control_metadata(tmp_path):
    from apps.api.platform import create_backup
    root=runtime(tmp_path);(root/'auth_tokens.json').write_text('{}')
    before=rf.facts(root)['digest'];manifest=create_backup(root)
    backup=root/'backups'/manifest['id']
    assert rf.facts(backup)['digest']==before
    assert rf.facts(root)['digest']==before
    assert 'manifest.json' in rf.facts(backup)['excluded']


@pytest.mark.parametrize('tamper',['cost','realized_pnl'])
def test_fifo_partial_sale_cost_and_realized_pnl_replay(tmp_path,tamper):
    from types import SimpleNamespace
    from apps.api import ledger
    root=runtime(tmp_path)
    request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(var_dir=root)))
    account=ledger.create_account(ledger.AccountInput(name='synthetic FIFO golden',initial_cash='10000.00'),request)
    def trade(side,qty,price,date,execution):
        order=ledger.create_order(account['id'],ledger.OrderInput(symbol='600000.SH',side=side,quantity=qty,price=price,trade_date=date),request)
        ledger.fill_order(order['id'],ledger.FillInput(execution_id=execution,quantity=qty,price=price,trade_date=date),request)
    trade('BUY',300,'10.00','2026-10-08','buy')
    trade('SELL',100,'11.00','2026-10-09','sell')
    with sqlite3.connect(root/'ledger_shadow.sqlite') as db:
        # HALF_UP(300500 *100/300) =100167 basis consumed; remaining200333.
        assert db.execute('SELECT quantity,cost FROM lots').fetchone()==(200,200333)
        assert db.execute("SELECT realized_pnl FROM fills WHERE execution_id='sell'").fetchone()==(9278,)
    assert rf.reconcile_ledger(root)['status']=='EXACT'
    if tamper=='cost':write(root,'UPDATE lots SET cost=cost-1',db='ledger_shadow.sqlite')
    else:write(root,"UPDATE fills SET realized_pnl=realized_pnl+1 WHERE execution_id='sell'",db='ledger_shadow.sqlite')
    assert rf.reconcile_ledger(root)['status']=='MISMATCH'


@pytest.mark.parametrize('mutation',['none','fence','truthy','probe','attempt'])
def test_training_stop_proof_is_bound_and_unknown_total_cost_never_cleared(tmp_path,mutation):
    root=runtime(tmp_path)
    write(root,"INSERT INTO jobs(id,kind,payload,status,created_at,updated_at,attempt,fence) VALUES('j','model_train','{}','FAILED','now','now',1,2)")
    snapshot={'cost_basis':{'kind':'LOCAL_NO_EXTERNAL_CALLS','external_api_cost_cny':'0.00','total_cost_status':'UNKNOWN'}}
    write(root,'INSERT INTO training_reservations VALUES(?,?,?,?,?)',('j',json.dumps(snapshot),rf._sha(snapshot),'STOP_CONFIRMED',1))
    write(root,'INSERT INTO training_attempts VALUES(?,?,?,?,?)',('j',1,'STOP_CONFIRMED','now',1))
    binding={'job_id':'j','attempt':1,'fence':2,'status':'CAPTURED_MANAGED_PROCESS','domain':{'boot_id':'synthetic'},'process':{'pid':123,'created':1.0}}
    proof={'job_id':'j','request':{'expected_attempt':1,'expected_fence':2},'binding_sha256':rf._sha(binding),'released':'CONCURRENCY_ONLY','attempts_refunded':0,'probe':{'status':'DEAD','stopped_confirmed':True},'total_cost_status':'UNKNOWN'}
    if mutation=='fence':proof['request']['expected_fence']=1
    if mutation=='truthy':proof['probe']['stopped_confirmed']='true'
    if mutation=='probe':proof['probe']['status']='RUNNING'
    if mutation=='attempt':proof['request']['expected_attempt']=2
    write(root,'INSERT INTO training_process_bindings VALUES(?,?,?,?,?)',('j',1,2,json.dumps(binding),rf._sha(binding)))
    write(root,'INSERT INTO training_reconciliations VALUES(?,?,?)',('j',json.dumps(proof),rf._sha(proof)))
    result=codes(root)
    assert 'RECOVERY_TRAINING_TOTAL_COST_UNKNOWN' in result
    assert ('RECOVERY_TRAINING_STOP_PROOF_MISSING' in result)==(mutation!='none')
