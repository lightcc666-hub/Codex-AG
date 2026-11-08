import copy
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

import pytest

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parents[2]/'tests')]
import optimized as p
from tests import test_shadow_engine as gold


@pytest.fixture
def case(tmp_path):
    c=p.connect(tmp_path/'new.cas.sqlite',create=True)
    frozen,rows=gold.fixture();account=frozen['account']['id']
    p.register_context(c,frozen,rows,'strategy-fixture','1'*64,start_date='2025-01-06')
    yield c,tmp_path/'new.cas.sqlite',frozen,rows,account
    c.close()


def reserve(case, day='2025-01-06', run='one', operation='advance'):
    c,_,_,_,account=case
    return p.reserve(c,account,run,day,day+'T16:01:00+08:00',operation=operation)


def committed_counts(c):
    return tuple(c.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('chunks','refs','commits','ledger','heads'))


def test_reference_only_request_exact_results_gap_and_replay(case):
    c,_,frozen,rows,account=case;previous=None
    for n,day in enumerate(('2025-01-06','2025-01-07'),1):
        packet=reserve(case,day,str(n));obj=json.loads(packet)
        assert not {'previous','result_sha256','frozen','new_rows','accepted_rows'} & obj.keys()
        assert c.execute('SELECT count(*) FROM tasks').fetchone()[0]==n-1
        assert p.usage(c)['requests']==n and p.usage(c)['reserved_request_bytes']>0
        golden=gold.step(frozen,rows,day,previous)
        raw,value,receipt,stats=p.execute(c,str(n),supplied_packet=packet)
        assert raw==p.w.canonical(golden) and value==golden
        assert stats['wire_bytes']==len(packet)<2048
        assert p.usage(c)['reserved_request_bytes']==0
        assert p.base.old.ledger_rows(c,account)==value['canonical_ledger']
        before=committed_counts(c);assert p.execute(c,str(n))[3]['replayed'] and committed_counts(c)==before
        previous=golden
    day='2025-01-08';reserve(case,day,'gap',operation='gap')
    expected=p.w.shadow_engine.recover_missing_session(frozen,previous['accepted_rows'],previous['accepted_batches'],
        session_date=day,recovered_at=day+'T16:01:00+08:00',previous=previous)
    raw,value,_,_=p.execute(c,'gap');assert raw==p.w.canonical(expected)
    assert value['canonical_fills']==previous['canonical_fills'] and value['effective_forward_days']==0


@pytest.mark.parametrize('field',['scope','context_ref','parent_ref','day','at','previous','expected_result_sha256'])
def test_caller_cannot_supply_identity_history_or_result(case,field):
    c,*_=case;raw=reserve(case);packet=json.loads(raw);packet[field]='forged'
    with pytest.raises(p.w.Rejected,match='CALLER_PACKET_CHANGED'):
        p.execute(c,'one',supplied_packet=p.w.old.encode(packet))
    assert c.execute('SELECT status FROM '+p.REQUESTS).fetchone()[0]=='READY'
    assert committed_counts(c)==(0,0,0,0,0)


@pytest.mark.parametrize('stage',['before_compute','after_compute','after_chunks','after_refs','after_ledger','after_head_receipt','before_commit'])
def test_interruption_never_creates_partial_commit_or_automatic_takeover(case,stage):
    c,*_=case;reserve(case)
    def stop(where,conn):
        if where==stage:raise RuntimeError('self authored injected failure')
    with pytest.raises(RuntimeError):p.execute(c,'one',fault=stop)
    assert committed_counts(c)==(0,0,0,0,0)
    assert c.execute('SELECT status FROM '+p.REQUESTS).fetchone()[0]=='RUNNING'
    with pytest.raises(p.w.Rejected,match='UNKNOWN_RUN_BLOCKED'):p.execute(c,'one')
    assert p.usage(c)['requests']==1


@pytest.mark.parametrize('change',[{'active':False},{'source_sha256':'2'*64},{'owner_sha256':'2'*64}])
def test_live_registry_control_rechecked_after_computation(case,change):
    c,_,_,_,account=case;reserve(case)
    def changed(stage,conn):
        if stage=='after_compute':p.base.control(conn,account,**change)
    with pytest.raises(p.w.Rejected,match='CONTROL_CHANGED'):p.execute(c,'one',fault=changed)
    assert committed_counts(c)==(0,0,0,0,0)


def test_committed_parent_must_be_current_intact_and_not_foreign(case):
    c,_,_,_,account=case;reserve(case);p.execute(c,'one')
    packet=reserve(case,'2025-01-07','two');assert json.loads(packet)['parent_ref'] is not None
    trigger='chunks_no_update';c.execute('DROP TRIGGER '+trigger)
    c.execute('UPDATE chunks SET packed=?',(b'bad',));c.execute(p.base.DDL[trigger])
    with pytest.raises(p.w.Rejected):p.execute(c,'two')
    assert c.execute('SELECT status FROM '+p.REQUESTS+' WHERE run="two"').fetchone()[0]=='READY'
    assert c.execute('SELECT count(*) FROM commits').fetchone()[0]==1


def test_request_quota_and_result_quota_share_existing_pool(case,monkeypatch):
    c,*_=case;reserve(case)
    before=p.usage(c);assert before['charged_bytes']>before['reserved_request_bytes']>0
    monkeypatch.setattr(p.base,'MAX_BYTES',before['charged_bytes'])
    with pytest.raises(p.w.Rejected):p.execute(c,'one')
    assert c.execute('SELECT count(*) FROM commits').fetchone()[0]==0
    assert p.usage(c)['requests']==1


def test_response_loss_is_a_replay_not_a_second_execution(case,monkeypatch):
    c,*_=case;reserve(case)
    def lost(stage,conn):
        if stage=='after_commit':raise RuntimeError('response lost after actual commit')
    with pytest.raises(RuntimeError):p.execute(c,'one',fault=lost)
    before=committed_counts(c)
    monkeypatch.setattr(p.w.shadow_engine,'advance_shadow',lambda **kw:pytest.fail('must not recompute'))
    assert p.execute(c,'one')[3]['replayed'] is True and committed_counts(c)==before


def test_concurrent_request_has_one_executor_and_one_commit(case):
    c,path,*_=case;reserve(case);c.close();entered=threading.Event();release=threading.Event()
    def worker():
        local=p.connect(path)
        try:
            def hold(stage,conn):
                if stage=='before_compute':entered.set();assert release.wait(10)
            return p.execute(local,'one',fault=hold)
        finally:local.close()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(worker);assert entered.wait(10)
        other=p.connect(path)
        try:
            with pytest.raises(p.w.Rejected,match='UNKNOWN_RUN_BLOCKED'):p.execute(other,'one')
        finally:other.close();release.set()
        assert future.result()[3]['replayed'] is False
    with p.connect(path) as reopened:
        assert reopened.execute('SELECT count(*) FROM commits').fetchone()[0]==1
        assert p.execute(reopened,'one')[3]['replayed'] is True
    reopened.close()


def test_process_exit_inside_publication_rolls_back_and_stays_unresolved(case,tmp_path):
    c,path,*_=case;reserve(case);c.close()
    code='''import os,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1]);import optimized as p
c=p.connect(Path(sys.argv[2]))
def stop(stage,conn):
 if stage=='after_chunks':os._exit(73)
p.execute(c,'one',fault=stop)
'''
    child=subprocess.run([sys.executable,'-B','-c',code,str(HERE),str(path)],capture_output=True,text=True,timeout=30)
    (tmp_path/'crash.log').write_text(child.stdout+child.stderr);assert child.returncode==73,child.stderr
    reopened=p.connect(path)
    try:
        assert committed_counts(reopened)==(0,0,0,0,0)
        with pytest.raises(p.w.Rejected,match='UNKNOWN_RUN_BLOCKED'):p.execute(reopened,'one')
    finally:reopened.close()


def test_direct_executed_sources_belong_to_context_identity(case,monkeypatch):
    c,*_=case;reserve(case)
    for suffix in ('cas-result-store-20261108/store.py','segmented-previous-bridge-20261108/bridge.py'):
        key=next(k for k in p._loaded_sources if k.endswith(suffix))
        with monkeypatch.context() as patch:
            patch.setitem(p._loaded_sources,key,'0'*64)
            with pytest.raises(p.w.Rejected,match='CODE_LOADED_CHANGED'):p.execute(c,'one')
    assert c.execute('SELECT status FROM '+p.REQUESTS).fetchone()[0]=='READY'


def test_current_head_changed_while_computing_never_publishes(case):
    c,path,_,_,account=case;reserve(case);p.execute(c,'one');reserve(case,'2025-01-07','two')
    before=committed_counts(c)
    def changed(stage,conn):
        if stage=='after_compute':
            other=p.connect(path)
            try:
                body=p.base.old.head(other,account);body['commit_sha256']='2'*64
                other.execute('UPDATE heads SET body=? WHERE account=?',(p.w.old.encode(body),account))
            finally:other.close()
    with pytest.raises(p.w.Rejected,match='PARENT_CHANGED'):p.execute(c,'two',fault=changed)
    assert committed_counts(c)==before
    assert c.execute('SELECT status FROM '+p.REQUESTS+' WHERE run="two"').fetchone()[0]=='RUNNING'


def test_token_changed_between_registration_and_publication(case,monkeypatch):
    c,path,*_=case;reserve(case);register=p.base.register
    def changed(*args,**kwargs):
        value=register(*args,**kwargs)
        other=p.connect(path)
        try:other.execute('UPDATE '+p.REQUESTS+' SET token=? WHERE run="one"',('f'*64,))
        finally:other.close()
        return value
    monkeypatch.setattr(p.base,'register',changed)
    with pytest.raises(p.w.Rejected,match='EXECUTION_FENCE'):p.execute(c,'one')
    assert committed_counts(c)==(0,0,0,0,0)
    assert c.execute('SELECT status FROM '+p.REQUESTS).fetchone()[0]=='RUNNING'
