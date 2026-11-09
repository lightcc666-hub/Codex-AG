"""Explicit isolated witness experiment, not production pytest discovery."""
from pathlib import Path
import importlib.util
import json
import sqlite3
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

sys.path[:0]=[str(Path(__file__).resolve().parents[3]),str(Path(__file__).resolve().parents[3]/'tests')]
import pytest
from fastapi import HTTPException
from apps.api import shadow_runtime as rt,shadow_prestate_inputs as archive,shadow_unique_inputs as unique
from apps.api import shadow_segmented_result as segments,shadow_parent_chain as chain
from apps.api.core import database,digest
from tests.test_shadow_direct_handoff import completed_case, managed, base
from tests.test_shadow_parent_handoff import stored,fingerprint,rollback_damage
from tests.test_shadow_runtime import daily
from tests import test_shadow_prestate_inputs as api_tests
from tests import test_shadow_publication_readback as publication

spec=importlib.util.spec_from_file_location('witness_prototype',Path(__file__).with_name('prototype.py'))
prototype=importlib.util.module_from_spec(spec);spec.loader.exec_module(prototype)
spec=importlib.util.spec_from_file_location('witness_meter',Path(__file__).parents[1]/'stream-audit-20261109/work_meter.py')
measure=importlib.util.module_from_spec(spec);spec.loader.exec_module(measure)
pytestmark=pytest.mark.skipif(sys.platform!='linux',reason='isolated managed synthetic only')


def test_same_result_fewer_actual_decodes_one_original_budget(completed_case,monkeypatch):
    with stored(completed_case) as (c,s,rows):
        before=fingerprint(c);budgets=[];init=chain.Budget.__init__
        def created(self):init(self);budgets.append(self)
        monkeypatch.setattr(chain.Budget,'__init__',created)
        old=measure.Meter()
        with old.observe():expected=rt.check_history(c,s['account_id'])
        original=budgets[-1];assert len(budgets)==1
        new=measure.Meter()
        with prototype.installed(),new.observe():actual=rt.check_history(c,s['account_id'])
        current=budgets[-1];assert len(budgets)==2
        assert actual==expected and fingerprint(c)==before and prototype._active==0
        assert current.nodes==original.nodes==3 and current.references==original.references
        assert current.bytes>original.bytes  # Actual new witness serialization is charged.
        assert new.counts['zlib_output_bytes']<old.counts['zlib_output_bytes']
        assert new.counts['json_loads_bytes']<old.counts['json_loads_bytes']
        assert rt.check_history is prototype.OLD_HISTORY and unique._verified_node is prototype.OLD_NODE


@pytest.mark.parametrize('fault',['missing','duplicate','change_row','change_strategy','schema','exception'])
def test_witness_not_reusable_or_partial(completed_case,monkeypatch,fault):
    with stored(completed_case) as (c,s,rows):
        original=prototype._Scope.capture;seen=[];scopes=[]
        def capture(self,connection,strategy,row,budget,value):
            scopes.append(self)
            if fault=='missing' and not seen:seen.append(True);return
            original(self,connection,strategy,row,budget,value)
            if seen:return
            seen.append(True)
            if fault=='duplicate':original(self,connection,strategy,row,budget,value)
            elif fault=='change_row':connection.execute('UPDATE shadow_daily_runs SET fence=fence WHERE id=?',(row['id'],))
            elif fault=='change_strategy':
                connection.execute('DROP TRIGGER shadow_strategy_identity')
                connection.execute('UPDATE shadow_strategies SET sha=? WHERE id=?',('f'*64,strategy['id']))
                connection.execute("CREATE TRIGGER shadow_strategy_identity BEFORE UPDATE OF content,sha,account_id ON shadow_strategies BEGIN SELECT RAISE(ABORT,'shadow strategy immutable'); END")
            elif fault=='schema':connection.execute('CREATE TABLE self_authored_witness_fault(x)')
            elif fault=='exception':raise RuntimeError('self authored interruption')
        monkeypatch.setattr(prototype._Scope,'capture',capture)
        with rollback_damage(c),prototype.installed(),pytest.raises((HTTPException,RuntimeError)):
            rt.check_history(c,s['account_id'])
        assert seen and scopes and all(x.closed and not x.pending for x in scopes)
        assert getattr(prototype._local,'scope',None) is None and prototype._active==0
    assert rt.check_history is prototype.OLD_HISTORY


@pytest.mark.parametrize('fault',['early_block','truncated','receipt','event','provenance','state','orphan'])
def test_damage_old_and_prototype_both_reject(completed_case,fault):
    with stored(completed_case) as (c,s,rows),rollback_damage(c):
        if fault=='early_block':
            m=json.loads(c.execute(f'SELECT manifest FROM {segments.RECORDS} WHERE run_id=?',(rows[0]['id'],)).fetchone()[0])
            c.execute(f'DROP TRIGGER {segments.BLOCKS}_no_delete')
            c.execute(f'DELETE FROM {segments.BLOCKS} WHERE account=? AND sha=?',(s['account_id'],m['chunks'][0]['sha256']))
            c.execute(segments.DDL[segments.BLOCKS+'_no_delete'])
        elif fault=='truncated':
            sha=c.execute(f'SELECT doc_sha FROM {archive.BINDINGS} WHERE run_id=?',(rows[0]['id'],)).fetchone()[0]
            c.execute(f'DROP TRIGGER {archive.DOCS}_no_update');c.execute(f'UPDATE {archive.DOCS} SET packed=substr(packed,1,length(packed)-1) WHERE sha=?',(sha,));c.execute(archive.DDL[archive.DOCS+'_no_update'])
        elif fault=='receipt':
            c.execute(f'DROP TRIGGER {archive.COMMITS}_no_update');c.execute(f'UPDATE {archive.COMMITS} SET content=? WHERE run_id=?',(b'{}',rows[0]['id']));c.execute(archive.DDL[archive.COMMITS+'_no_update'])
        elif fault=='event':
            rt.event(c,s['account_id'],'DAILY_RUN_COMMITTED',{'run_id':'self-authored-orphan','fence':1,'result_sha256':'f'*64})
        elif fault=='provenance':
            data=json.loads(rows[0]['content']);data['synthetic']=False
            c.execute('UPDATE shadow_daily_runs SET content=? WHERE id=?',(json.dumps(data),rows[0]['id']))
        elif fault=='state':
            state=json.loads(c.execute('SELECT state FROM shadow_strategies WHERE id=?',(s['id'],)).fetchone()[0]);state['session_date']='1900-01-01'
            c.execute('UPDATE shadow_strategies SET state=? WHERE id=?',(json.dumps(state),s['id']))
        else:
            c.execute('INSERT INTO shadow_daily_runs(id,account_id,strategy_id,trade_date,status,content) VALUES(?,?,?,?,?,?)',('self-authored-orphan',s['account_id'],s['id'],'2099-01-01','COMPLETED','{}'))
        with pytest.raises((HTTPException,KeyError)):prototype.OLD_HISTORY(c,s['account_id'])
        with prototype.installed(),pytest.raises((HTTPException,KeyError)):rt.check_history(c,s['account_id'])
        assert prototype._active==0


@pytest.mark.parametrize('fault',['bytes','time','nodes','references'])
def test_budget_and_cleanup_unchanged(completed_case,monkeypatch,fault):
    init=chain.Budget.__init__
    def limited(b):
        init(b)
        if fault=='bytes':b.bytes=chain.MAX_READ_BYTES
        elif fault=='time':b.started-=chain.SECONDS+1
        elif fault=='nodes':b.nodes=chain.MAX_NODES
        else:b.references=chain.MAX_REFERENCES
    monkeypatch.setattr(chain.Budget,'__init__',limited)
    with stored(completed_case) as (c,s,rows),prototype.installed(),pytest.raises(HTTPException):rt.check_history(c,s['account_id'])
    assert prototype._active==0 and getattr(prototype._local,'scope',None) is None


def test_two_threads_new_transactions_fresh_scopes(completed_case):
    _,app,f=completed_case
    def read(_):
        with database(app.state.var_dir) as c:return rt.check_history(c,f['account']['id'])
    with prototype.installed(),ThreadPoolExecutor(max_workers=2) as pool:
        values=list(pool.map(read,range(2)))
        assert values[0]==values[1] and prototype._active==0
    assert rt.check_history is prototype.OLD_HISTORY


def test_bad_concurrent_uninstall_restores_functions(completed_case,monkeypatch):
    _,app,f=completed_case;entered=threading.Event();release=threading.Event();seen=[]
    capture=prototype._Scope.capture
    def paused(self,*a):
        capture(self,*a)
        if not seen:seen.append(True);entered.set();assert release.wait(10)
    monkeypatch.setattr(prototype._Scope,'capture',paused)
    def run():
        try:
            with database(app.state.var_dir) as c:rt.check_history(c,f['account']['id'])
        except HTTPException:return 'BLOCKED'
        return 'VERIFIED'
    with ThreadPoolExecutor(max_workers=1) as pool:
        context=prototype.installed();context.__enter__();future=pool.submit(run)
        try:
            assert entered.wait(10)
            with pytest.raises(HTTPException,match='ACTIVE_ON_RESTORE'):context.__exit__(None,None,None)
            assert rt.check_history is prototype.OLD_HISTORY and unique._verified_node is prototype.OLD_NODE
        finally:release.set()
        assert future.result(timeout=15)=='BLOCKED'
    assert prototype._active==0


def test_actual_large_results_concurrency_reports_restart(managed,monkeypatch,tmp_path):
    with prototype.installed():api_tests.test_two_large_results_actual_worker_bytes_reports_restart(managed,monkeypatch,tmp_path)


def test_actual_gap_response_loss_old_process_restore(managed,monkeypatch,tmp_path):
    with prototype.installed():api_tests.test_gap_duplicate_lost_response_and_shared_capacity(managed,monkeypatch,tmp_path)


def test_actual_withdrawal_after_worker_before_publish(managed,monkeypatch,tmp_path):
    with prototype.installed():api_tests.test_actual_worker_faults_preserve_prior_and_unknown_running(managed,monkeypatch,'withdraw',tmp_path)


@pytest.mark.parametrize('operation',['advance','gap'])
def test_atomic_publication_refusal_preserved(managed,monkeypatch,tmp_path,operation):
    with prototype.installed():publication.test_terminal_readback_failure_rolls_back_publication(managed,monkeypatch,tmp_path,operation,'missing_block')


@pytest.mark.parametrize('restore',[False,True])
def test_concurrent_guarded_handler_withdrawal_and_no_automatic_recovery(managed,monkeypatch,tmp_path,restore):
    from apps.api import shadow_compute as compute
    from apps.api.data import get_dataset_manifest
    from apps.api.data_withdrawals import withdraw,Withdrawal
    from types import SimpleNamespace
    from tests.test_portfolio_research import post
    client,app,f=managed;entered=threading.Event();release=threading.Event();execute=compute.execute;order=[]
    with prototype.installed():
        assert daily(client,f,62).status_code==200
        with database(app.state.var_dir) as c:before=rt.strategy(c,f['strategy']['id'])['state']
        meta=get_dataset_manifest(app.state.var_dir,f['data']['id'])
        def held(*a,**kw):
            result=execute(*a,**kw);assert result[1]['root_exited']
            order.append('worker_returned');entered.set();assert release.wait(20)
            order.append('released_after_withdrawal');return result
        monkeypatch.setattr(compute,'execute',held)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(daily,client,f,63)
            try:
                assert entered.wait(20)
                # Same-app POST commands deliberately serialize. Exercise the
                # actual guarded domain handler under the existing managed
                # owner on this other thread, not an invented HTTP concurrency.
                revoked=withdraw(f['data']['id'],Withdrawal(reason='self authored concurrent withdrawal',expected_sha256=meta['sha256']),
                    SimpleNamespace(app=app,state=SimpleNamespace(actor='owner')))
                assert revoked['state']=='REVOKED'
                order.append('withdrawal_committed')
            finally:release.set()
            response=future.result(timeout=25)
        assert response.status_code==409,response.text
        assert order==['worker_returned','withdrawal_committed','released_after_withdrawal']
        with database(app.state.var_dir) as c:
            assert rt.strategy(c,f['strategy']['id'])['state']==before
            row=c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date DESC LIMIT 1').fetchone()
            assert row['status']=='RUNNING'
            assert c.execute(f'SELECT count(*) FROM {archive.COMMITS}').fetchone()[0]==1
            assert c.execute(f'SELECT count(*) FROM {segments.RECORDS}').fetchone()[0]==1
        if restore:
            restored=post(client,'/data/snapshots/'+f['data']['id']+'/restore',{'reason':'self authored restoration requires reassessment','expected_sha256':meta['sha256'],'expected_event_id':revoked['id']})
            assert restored.status_code==201 and restored.json()['automatic_resume'] is False
            # Same unresolved day is a status read: HTTP200 RUNNING is the
            # existing contract, not permission to execute another attempt.
            repeated=daily(client,f,63)
            assert repeated.status_code==200 and repeated.json()['status']=='RUNNING'
            assert repeated.json()['id']==row['id'] and repeated.json()['fence']==row['fence']
            assert 'result' not in repeated.json() and len(order)==3
            with database(app.state.var_dir) as c:
                assert rt.strategy(c,f['strategy']['id'])['state']==before
                assert c.execute(f'SELECT count(*) FROM {archive.COMMITS}').fetchone()[0]==1
                assert c.execute(f'SELECT count(*) FROM {segments.RECORDS}').fetchone()[0]==1
        preview=client.get('/api/v1/shadow-runs/'+row['id']+'/recovery-preview')
        assert preview.status_code==409 or preview.json().get('status')!='READY_FOR_EXPLICIT_RETRY'
        (tmp_path/'concurrent-withdrawal.json').write_text(json.dumps({'order':order,'withdrawal_committed':True,'publication_status':response.status_code,'restore':restore,'no_auto_recovery':True,'real_days':0}))
    assert prototype._active==0


def test_same_app_http_withdrawal_waits_for_current_write(managed,monkeypatch,tmp_path):
    from apps.api import shadow_compute as compute
    from apps.api.data import get_dataset_manifest
    from tests.test_portfolio_research import post
    client,app,f=managed;ready=threading.Event();release=threading.Event();submitted=threading.Event();execute=compute.execute;calls=[]
    with prototype.installed():
        assert daily(client,f,62).status_code==200
        meta=get_dataset_manifest(app.state.var_dir,f['data']['id'])
        def held(*a,**kw):
            result=execute(*a,**kw);calls.append('worker_returned');ready.set();assert release.wait(10);return result
        def revoked():
            submitted.set()
            return post(client,'/data/snapshots/'+f['data']['id']+'/withdraw',{'reason':'self authored queued HTTP withdrawal','expected_sha256':meta['sha256']})
        monkeypatch.setattr(compute,'execute',held)
        with ThreadPoolExecutor(max_workers=2) as pool:
            run=pool.submit(daily,client,f,63)
            try:
                assert ready.wait(15)
                withdrawal=pool.submit(revoked);assert submitted.wait(5)
                # A bounded scheduling observation, supported by the unchanged
                # SecurityMiddleware mutation_lock, not a timing proof alone.
                with pytest.raises(TimeoutError):withdrawal.result(timeout=.3)
            finally:release.set()
            response=run.result(timeout=25);revocation=withdrawal.result(timeout=25)
        assert response.status_code==200 and response.json()['status']=='COMPLETED'
        assert revocation.status_code==201 and revocation.json()['state']=='REVOKED'
        with database(app.state.var_dir) as c:
            assert c.execute(f'SELECT count(*) FROM {archive.COMMITS}').fetchone()[0]==2
            assert c.execute(f'SELECT count(*) FROM {segments.RECORDS}').fetchone()[0]==2
        assert daily(client,f,64).status_code==409 and calls==['worker_returned']
        (tmp_path/'queued-withdrawal.json').write_text(json.dumps({'same_app_write_lock_preserved':True,'current_run_completed_before_withdrawal':True,'new_day_blocked':True,'real_days':0}))
