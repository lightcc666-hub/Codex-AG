"""Exact transaction-local coverage, no retained proof or external authority."""
import copy
import json
import sqlite3
from collections import Counter

import pytest
from fastapi import HTTPException

from apps.api import shadow_inputs as inputs, shadow_runtime as runtime
from apps.api import shadow_unique_inputs as unique, shadow_prestate_inputs as archive
from apps.api import shadow_parent_chain as chain, shadow_segmented_result as segments
from apps.api.core import database, digest
from tests.test_shadow_prestate_inputs import managed, base
from tests.test_shadow_runtime import daily
from tests.test_portfolio_research import ok, post


def completed(managed):
    client, app, f = managed
    for day in (62,63,64):
        reply=daily(client,f,day)
        assert reply.status_code==200,reply.text
    return client,app,f


def legacy_history(c,s):
    for row in c.execute("SELECT * FROM shadow_daily_runs WHERE strategy_id=? AND status IN ('COMPLETED','RECONCILED_MISSING') ORDER BY trade_date",(s['id'],)):
        inputs.verify_existing(c,s,row)


def test_complete_same_transaction_history_equals_legacy_without_repeated_nodes(managed,monkeypatch):
    client,app,f=completed(managed);visits=Counter();node=unique._verified_node
    def observed(c,s,row,*a,**kw):
        visits[row['id']]+=1
        return node(c,s,row,*a,**kw)
    monkeypatch.setattr(unique,'_verified_node',observed)
    with database(app.state.var_dir) as c:
        before=tuple(c.execute('SELECT id,content FROM shadow_daily_runs ORDER BY id').fetchall())
        with monkeypatch.context() as patch:
            patch.setattr(archive,'verify_history',legacy_history)
            old=runtime.check_history(c,f['account']['id'])
        assert sum(visits.values())==6
        visits.clear();current=runtime.check_history(c,f['account']['id'])
        assert current==old and sorted(visits.values())==[1,1,1]
        assert tuple(c.execute('SELECT id,content FROM shadow_daily_runs ORDER BY id').fetchall())==before


def test_valid_older_head_cannot_certify_all_terminal_rows(managed,monkeypatch):
    _,app,f=completed(managed);original=unique.for_run
    def older(c,s,row,**kw):
        if kw.get('_collect_verified'):
            row=c.execute('SELECT * FROM shadow_daily_runs WHERE strategy_id=? ORDER BY trade_date DESC LIMIT 1 OFFSET 1',(s['id'],)).fetchone()
        return original(c,s,row,**kw)
    monkeypatch.setattr(unique,'for_run',older)
    with database(app.state.var_dir) as c:
        with pytest.raises(HTTPException,match='HISTORY_COVERAGE'):
            archive.verify_history(c,runtime.strategy(c,f['strategy']['id']))


def test_detached_terminal_before_genesis_cannot_be_omitted(managed):
    client,app,f=completed(managed)
    with database(app.state.var_dir) as c:
        row=dict(c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date LIMIT 1').fetchone())
        row.update(id='self-authored-detached-terminal',trade_date='2000-01-01')
        c.execute('INSERT INTO shadow_daily_runs('+','.join(row)+') VALUES('+','.join('?' for _ in row)+')',tuple(row.values()))
        with pytest.raises(HTTPException,match='HISTORY_COVERAGE'):
            archive.verify_history(c,runtime.strategy(c,f['strategy']['id']))
    assert client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health').status_code==409
    assert daily(client,f,65).status_code==409


def test_referenced_day_identity_cannot_be_removed_by_update(managed):
    client,app,f=completed(managed)
    with database(app.state.var_dir) as c:
        row=c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date LIMIT 1 OFFSET 1').fetchone()
        with pytest.raises(sqlite3.IntegrityError,match='FOREIGN KEY'):
            c.execute('UPDATE shadow_daily_runs SET id=? WHERE id=?',('self-authored-missing-middle',row['id']))
        assert c.execute('SELECT id FROM shadow_daily_runs WHERE id=?',(row['id'],)).fetchone()
        archive.verify_history(c,runtime.strategy(c,f['strategy']['id']))
    assert client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health').status_code==200


@pytest.mark.parametrize('fault',['fence','foreign_account','foreign_strategy','status','content'])
def test_current_node_changes_and_missing_ancestor_are_rejected(managed,fault):
    client,app,f=completed(managed)
    with database(app.state.var_dir) as c:
        row=c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date LIMIT 1 OFFSET 1').fetchone()
        if fault=='fence':c.execute('UPDATE shadow_daily_runs SET fence=fence+1 WHERE id=?',(row['id'],))
        elif fault=='foreign_account':c.execute('UPDATE shadow_daily_runs SET account_id=? WHERE id=?',('foreign-synthetic-account',row['id']))
        elif fault=='foreign_strategy':c.execute('UPDATE shadow_daily_runs SET strategy_id=? WHERE id=?',('foreign-synthetic-strategy',row['id']))
        elif fault=='status':c.execute("UPDATE shadow_daily_runs SET status='FAILED' WHERE id=?",(row['id'],))
        else:
            data=json.loads(row['content']);data['execution_owner']={'untrusted':'synthetic alteration'}
            c.execute('UPDATE shadow_daily_runs SET content=? WHERE id=?',(json.dumps(data),row['id']))
        with pytest.raises(HTTPException):archive.verify_history(c,runtime.strategy(c,f['strategy']['id']))
    expected_status=404 if fault=='foreign_strategy' else 409
    assert client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health').status_code==expected_status
    assert daily(client,f,65).status_code==expected_status


def test_new_call_rechecks_receipt_and_archive_after_previous_success(managed):
    client,app,f=completed(managed)
    assert client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health').status_code==200
    with database(app.state.var_dir) as c:
        row=c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date LIMIT 1').fetchone()
        c.execute(f'DROP TRIGGER {archive.COMMITS}_no_update')
        c.execute(f'UPDATE {archive.COMMITS} SET content=? WHERE run_id=?',(b'self-authored corrupt receipt',row['id']))
        c.execute(archive.DDL[archive.COMMITS+'_no_update'])
    assert client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health').status_code==409
    assert daily(client,f,65).status_code==409


@pytest.mark.parametrize('limit',['nodes','bytes','references','final_deadline'])
def test_batch_remains_bounded_and_read_refusal_changes_no_persistent_state(managed,monkeypatch,limit):
    _,app,f=completed(managed)
    with database(app.state.var_dir) as c:
        before=digest([dict(r) for r in c.execute('SELECT * FROM shadow_daily_runs ORDER BY id')])
        if limit=='nodes':monkeypatch.setattr(chain,'MAX_NODES',2)
        elif limit=='bytes':monkeypatch.setattr(chain,'MAX_READ_BYTES',1)
        elif limit=='references':monkeypatch.setattr(chain,'MAX_REFERENCES',1)
        else:
            original=unique.for_run
            def expired(*a,**kw):
                result=original(*a,**kw);kw['_budget'].started-=chain.SECONDS+1
                return result
            monkeypatch.setattr(unique,'for_run',expired)
        with pytest.raises(HTTPException):archive.verify_history(c,runtime.strategy(c,f['strategy']['id']))
        assert digest([dict(r) for r in c.execute('SELECT * FROM shadow_daily_runs ORDER BY id')])==before


def test_zero_rows_and_mixed_legacy_strategy_still_follow_existing_rules(managed,monkeypatch):
    client,app,f=managed
    with database(app.state.var_dir) as c:
        assert runtime.check_history(c,f['account']['id'])['status']=='VERIFIED'
    # Independent accounts can coexist; a new archive mode never admits old
    # runs or a replacement legacy strategy into its already-used account.
    old_account=ok(client,'/shadow-accounts',{'name':'independent legacy synthetic','mode':'BACKFILL','initial_cash':'100000'})
    old_config=copy.deepcopy(f['config'])
    old_config.update(account_id=old_account['id'],name='independent legacy version',input_capture='NONE',compute_mode='IN_PROCESS',result_storage='INLINE_V1')
    old=ok(client,'/shadow-strategies',old_config)
    ok(client,'/shadow-observations',{'strategy_version':old['id'],'snapshot_id':f['data']['id']})
    assert daily(client,f,62).status_code==200
    old_f={**f,'strategy':old,'account':old_account}
    assert daily(client,old_f,62).status_code==200
    batch=archive.verify_history;legacy=inputs.verify_existing;calls=[]
    def batch_read(c,s):calls.append(('batch',s['id']));return batch(c,s)
    def legacy_read(c,s,row):calls.append(('legacy',s['id']));return legacy(c,s,row)
    monkeypatch.setattr(archive,'verify_history',batch_read);monkeypatch.setattr(inputs,'verify_existing',legacy_read)
    with database(app.state.var_dir) as c:
        assert runtime.check_history(c,f['account']['id'])['status']=='VERIFIED'
        assert runtime.check_history(c,old_account['id'])['status']=='VERIFIED'
    assert calls==[('batch',f['strategy']['id']),('legacy',old['id'])]
    mixed={**old_config,'account_id':f['account']['id']}
    refused=post(client,'/shadow-strategies',mixed)
    assert refused.status_code==409 and refused.json()['error']['code']=='SHADOW_INPUT_UNIQUE_NEW_ACCOUNT_REQUIRED'
