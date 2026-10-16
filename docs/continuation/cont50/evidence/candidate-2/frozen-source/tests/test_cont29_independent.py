"""Independent offline-minute goldens. Synthetic fixtures never imply live data."""
import sqlite3

import pytest


def migration_package(from_version):
    return {'manifest':{'migrations':[{'registered_id':'offline-minute-metadata-v1','database':'business.sqlite','from_version':from_version,'to_version':2,'reversible':True}]}}


@pytest.mark.parametrize('old_version',[0,1])
def test_minute_registered_migration_preserves_original_business_rows(tmp_path,old_version):
    from scripts import application_releases as controller
    runtime=tmp_path/'runtime';runtime.mkdir()
    with sqlite3.connect(runtime/'business.sqlite') as db:
        db.execute('CREATE TABLE preserved(id INTEGER PRIMARY KEY,value TEXT)')
        db.execute("INSERT INTO preserved VALUES(17,'old research record')")
        db.execute('PRAGMA user_version='+str(old_version))
    controller._migration(migration_package(old_version),runtime,{})
    with sqlite3.connect(runtime/'business.sqlite') as db:
        assert db.execute('PRAGMA user_version').fetchone()==(2,)
        assert db.execute('SELECT * FROM preserved').fetchall()==[(17,'old research record')]
        for name in ('minute_snapshots','minute_runs','minute_reports'):
            assert db.execute('SELECT name FROM sqlite_master WHERE type=? AND name=?',('table',name)).fetchone()==(name,)
        db.execute("INSERT INTO minute_snapshots VALUES('snapshot','hash','2026-10-10','{}')")
        with pytest.raises(sqlite3.IntegrityError):db.execute("DELETE FROM minute_snapshots WHERE id='snapshot'")
        db.execute("INSERT INTO minute_runs VALUES('manifest',1,'job','2026-10-10')")
        with pytest.raises(sqlite3.IntegrityError):db.execute("UPDATE minute_runs SET job_id='other' WHERE job_id='job'")
        db.execute("INSERT INTO minute_reports VALUES('job','manifest','report')")
        with pytest.raises(sqlite3.IntegrityError):db.execute("DELETE FROM minute_reports WHERE job_id='job'")


@pytest.mark.parametrize('old_version',[0,1,2])
def test_minute_malformed_existing_tables_do_not_pass_schema_version(tmp_path,old_version):
    from scripts import application_releases as controller
    runtime=tmp_path/'runtime';runtime.mkdir()
    with sqlite3.connect(runtime/'business.sqlite') as db:
        # Matching names alone must never certify a usable immutable metadata schema.
        for name in ('minute_snapshots','minute_runs','minute_reports'):
            db.execute('CREATE TABLE '+name+'(unrelated TEXT)')
        db.execute('PRAGMA user_version='+str(old_version))
    with pytest.raises(Exception):controller._migration(migration_package(1 if old_version==2 else old_version),runtime,{})
    with sqlite3.connect(runtime/'business.sqlite') as db:
        assert db.execute('PRAGMA user_version').fetchone()==(old_version,)
        assert db.execute('PRAGMA table_info(minute_snapshots)').fetchall()[0][1]=='unrelated'


def test_minute_migration_failure_rolls_back_schema_and_old_version(tmp_path,monkeypatch):
    from scripts import application_releases as controller
    from apps.api import minute_schema
    runtime=tmp_path/'runtime';runtime.mkdir()
    with sqlite3.connect(runtime/'business.sqlite') as db:
        db.execute('CREATE TABLE preserved(value INTEGER)')
        db.execute('INSERT INTO preserved VALUES(37)')
        db.execute('PRAGMA user_version=1')
    original=minute_schema.apply_schema
    def fail_after_schema(db):
        original(db)
        raise OSError('independent injected migration failure')
    monkeypatch.setattr(minute_schema,'apply_schema',fail_after_schema)
    with pytest.raises(OSError):controller._migration(migration_package(1),runtime,{})
    with sqlite3.connect(runtime/'business.sqlite') as db:
        assert db.execute('PRAGMA user_version').fetchone()==(1,)
        assert db.execute('SELECT value FROM preserved').fetchall()==[(37,)]
        assert db.execute("SELECT name FROM sqlite_master WHERE name LIKE 'minute_%'").fetchall()==[]


@pytest.mark.parametrize('target',[False,True])
def test_minute_compatibility_rejects_version_two_with_missing_immutable_trigger(tmp_path,target):
    from scripts import application_releases as controller,release_packages
    from apps.api.minute_schema import apply_schema
    runtime=tmp_path/'runtime';runtime.mkdir()
    contracts=[]
    for name in sorted(release_packages.DATABASES):
        with sqlite3.connect(runtime/name) as db:
            if name=='business.sqlite':
                db.execute('CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT)')
                apply_schema(db)
                db.execute('DROP TRIGGER minute_snapshot_delete')
                db.execute('PRAGMA user_version=2')
        version=2 if name=='business.sqlite' else 0
        contracts.append({'database':name,'read_versions':[version],'write_version':version})
    package={'manifest':{'config_contract':{'required_keys':[],'forbidden_keys':[]},'schema_contract':contracts,'migrations':[]}}
    with pytest.raises(Exception):controller._compatibility(package,runtime,target=target)
    with sqlite3.connect(runtime/'business.sqlite') as db:
        assert db.execute("SELECT 1 FROM sqlite_master WHERE name='minute_snapshot_delete'").fetchone() is None
        assert db.execute('PRAGMA user_version').fetchone()==(2,)


def minute_inputs():
    from packages.quant.minute_research import demo_tape,demo_config,demo_account
    return demo_tape(),demo_config(),demo_account()


def test_minute_cash_nav_and_t1_manual_golden():
    from packages.quant.minute_research import replay_minute
    tape,config,account=minute_inputs()
    result=replay_minute(tape,config,account)
    assert len(result['fills'])==1
    fill=result['fills'][0]
    assert (fill['side'],fill['quantity'],fill['price_cents'],fill['cash_delta_cents'])==('BUY',100,'1000','-100500')
    assert fill['fees']['total_cents']=='500'
    assert result['account_end']['cash_cents']=='899500'
    assert result['valuation']['nav_cents']=='1001500'
    assert result['account_end']['positions']['SYNTH_A']['confirmed_sellable']==0
    assert any(d.get('intent_block_reason')=='T1_OR_SELLABLE_ZERO' for d in result['decisions'])
    assert result['effective_forward_days']==0 and result['strategy_evidence_decision']=='INCONCLUSIVE'


def test_minute_unfinished_future_high_low_cannot_change_earlier_decisions():
    from copy import deepcopy
    from packages.quant.minute_research import replay_minute
    tape,config,account=minute_inputs()
    event=tape['events'][1];event['is_final']=False;event['bar_finalized_at']=None
    event['received_at']='2026-10-08T09:31:30+08:00';event['source_timestamp']=event['received_at']
    changed=deepcopy(tape);changed['events'][1].update(high='1000.00',low='0.01')
    a=replay_minute(tape,config,account);b=replay_minute(changed,config,account)
    assert a['decisions']==b['decisions'] and a['fills']==b['fills']
    assert a['observations'][1]['reason']=='BAR_NOT_FINAL'
    assert all(d['observation_id']!=a['observations'][1]['id'] for d in a['decisions'])


def test_minute_duplicate_delivery_charges_and_fills_only_once():
    from copy import deepcopy
    from packages.quant.minute_research import replay_minute
    tape,config,account=minute_inputs();baseline=replay_minute(tape,config,account)
    tape['events'].insert(3,deepcopy(tape['events'][2]))
    repeated=replay_minute(tape,config,account)
    assert repeated['fills']==baseline['fills'] and repeated['ledger_events']==baseline['ledger_events']
    assert repeated['account_end']==baseline['account_end']
    assert any(q['code']=='DUPLICATE_OBSERVATION' for q in repeated['quality_events'])


def test_minute_received_late_order_cannot_fill_already_started_interval():
    from packages.quant.minute_research import replay_minute
    tape,config,account=minute_inputs()
    tape['events'][1]['received_at']='2026-10-08T09:32:05+08:00'
    result=replay_minute(tape,config,account)
    assert result['fills'][0]['execution_bar_start']=='2026-10-08T09:33:00+08:00'
    assert result['fills'][0]['observed_at']=='2026-10-08T09:34:00+08:00'


def test_minute_ioc_capacity_and_minimum_commission_manual_golden():
    from packages.quant.minute_research import replay_minute
    tape,config,account=minute_inputs();config['order_quantity']=200
    tape['events'][2]['volume_shares']=1000
    result=replay_minute(tape,config,account)
    assert len(result['fills'])==1 and result['fills'][0]['quantity']==100
    assert result['fills'][0]['fees']['total_cents']=='500'
    intent=next(i for i in result['intents'] if i['id']==result['fills'][0]['intent_id'])
    assert intent['status']=='PARTIALLY_FILLED_CANCELLED' and intent['cancelled_quantity']==100


@pytest.mark.parametrize('status,volume',[('NO_TRADES',0),('SUSPENDED',None),('FEED_GAP',None)])
def test_minute_nontrading_state_never_fabricates_executable_bar(status,volume):
    from packages.quant.minute_research import replay_minute
    tape,config,account=minute_inputs()
    tape['events'][2].update(trade_status=status,volume_shares=volume,trade_range=None,open=None,high=None,low=None,close=None)
    result=replay_minute(tape,config,account)
    assert result['fills']==[]
    assert any(q['code']==status for q in result['quality_events'])
    assert result['intents'][0]['reason']==status


def test_minute_stale_morning_revision_does_not_cancel_afternoon_intent():
    from copy import deepcopy
    from datetime import datetime,timedelta
    from packages.quant.minute_research import replay_minute
    tape,config,account=minute_inputs()
    morning=deepcopy(tape['events'][:3]);afternoon=deepcopy(morning)
    for i,event in enumerate(afternoon):
        for field in ('bar_start','bar_end','bar_finalized_at','source_timestamp','received_at'):
            event[field]=(datetime.fromisoformat(event[field])+timedelta(hours=3,minutes=30)).isoformat()
        for field in ('start','end'):
            event['trade_range'][field]=(datetime.fromisoformat(event['trade_range'][field])+timedelta(hours=3,minutes=30)).isoformat()
        event['sequence']=4+i
    tape['calendar']['sessions'][0]['segments']=[{'start':'2026-10-08T09:30:00+08:00','end':'2026-10-08T09:33:00+08:00'},{'start':'2026-10-08T13:00:00+08:00','end':'2026-10-08T13:03:00+08:00'}]
    tape['events']=morning+afternoon
    baseline=replay_minute(tape,config,account)
    assert len(baseline['fills'])==2
    corrected=deepcopy(tape);revision=deepcopy(morning[0]);revision.update(revision=1,sequence=6,received_at='2026-10-08T13:02:01+08:00')
    corrected['events'].insert(5,revision);corrected['events'][-1]['sequence']=7
    result=replay_minute(corrected,config,account)
    assert len(result['corrections'])==1
    assert [(f['side'],f['quantity'],f['price_cents']) for f in result['fills']]==[(f['side'],f['quantity'],f['price_cents']) for f in baseline['fills']]
    assert result['account_end']==baseline['account_end']


def test_minute_snapshot_summary_provenance_cannot_drift_from_frozen_tape(client,app):
    import json
    tape,_,_=minute_inputs()
    response=client.post('/api/v1/minute-snapshots',json=tape,headers={'Idempotency-Key':'independent-minute-provenance'})
    assert response.status_code==201,response.text
    identifier=response.json()['id']
    with sqlite3.connect(app.state.var_dir/'business.sqlite') as db:
        raw=json.loads(db.execute('SELECT data FROM minute_snapshots WHERE id=?',(identifier,)).fetchone()[0])
        raw['synthetic']=False
        raw['source']={**raw['source'],'provenance':'MANUAL_AUTHORIZED','authorization_ref':'forged summary declaration'}
        db.execute('UPDATE minute_snapshots SET data=? WHERE id=?',(json.dumps(raw),identifier))
    # A summary is evidence too: it must not silently relabel synthetic data.
    response=client.get('/api/v1/minute-snapshots/'+identifier)
    assert response.status_code==409,response.text


def test_minute_late_first_window_revision_only_adds_counterfactual_evidence():
    from copy import deepcopy
    from packages.quant.minute_research import replay_minute
    tape,config,account=minute_inputs();baseline=replay_minute(tape,config,account)
    revision=deepcopy(tape['events'][0]);revision.update(revision=1,sequence=7,received_at='2026-10-08T09:36:01+08:00',open='9.50',high='9.50',low='9.50',close='9.50')
    tape['events'].append(revision);result=replay_minute(tape,config,account)
    assert result['decisions']==baseline['decisions'] and result['fills']==baseline['fills']
    changed=next(row for row in result['corrections'][0]['affected_decisions'] if row['decision_id']==baseline['decisions'][0]['id'])
    assert changed['decision_at']==baseline['decisions'][0]['decision_at']
    assert changed['original_signal']=='BUY' and changed['recomputed_signal']=='SELL' and changed['signal_changed'] is True


@pytest.mark.parametrize('blocked',[False,True])
def test_minute_confirmed_old_holding_sell_and_limit_down_manual_cash(blocked):
    from packages.quant.minute_research import replay_minute
    tape,config,account=minute_inputs()
    for i,event in enumerate(tape['events']):
        price='10.00' if i==0 else '10.20'
        event.update(open=price,high=price,low=price,close=price)
    if blocked:tape['events'][2]['lower_limit']='10.20'
    account['positions']=[{'symbol':'SYNTH_A','quantity':100,'confirmed_sellable':100,'acquired_before_date':'2026-10-07','total_cost_cents':'100000'}]
    result=replay_minute(tape,config,account)
    if blocked:
        assert result['fills']==[] and result['account_end']['cash_cents']=='1000000'
        assert result['account_end']['positions']['SYNTH_A']['quantity']==100
        assert any(i['reason']=='LIMIT_DOWN_NO_FILL' for i in result['intents'])
    else:
        assert len(result['fills'])==1 and result['fills'][0]['side']=='SELL'
        assert result['account_end']['cash_cents']=='1101500'
        assert result['valuation']['nav_cents']=='1101500'
        assert result['account_end']['positions']['SYNTH_A']['quantity']==0


def test_minute_unpriced_existing_holding_is_not_zero_or_invented_nav():
    from packages.quant.minute_research import replay_minute
    tape,config,account=minute_inputs()
    account['positions']=[{'symbol':'UNQUOTED','quantity':100,'confirmed_sellable':100,'acquired_before_date':'2026-10-07','total_cost_cents':'100000'}]
    result=replay_minute(tape,config,account)
    assert result['valuation']['status']=='INCOMPLETE_VALUATION'
    assert result['valuation']['nav_cents'] is None and result['valuation']['nav_cny'] is None


@pytest.mark.parametrize('field,value',[('volume_shares',True),('sequence',False),('open','NaN')])
def test_minute_invalid_numeric_event_fields_rejected(field,value):
    from packages.quant.minute_research import validate_tape
    tape,_,_=minute_inputs();tape['events'][0][field]=value
    with pytest.raises(ValueError):validate_tape(tape)


@pytest.mark.parametrize('field',['volume_shares','sequence'])
def test_minute_oversized_integer_is_validation_error_without_publication(client,app,field):
    tape,_,_=minute_inputs()
    tape['events'][-1][field]=10**40
    response=client.post('/api/v1/minute-snapshots',json=tape,headers={'Idempotency-Key':'independent-minute-overflow-'+field})
    assert response.status_code==422,response.text
    with sqlite3.connect(app.state.var_dir/'business.sqlite') as db:
        assert db.execute('SELECT COUNT(*) FROM minute_snapshots').fetchone()[0]==0


def test_actual_failed_start_waits_for_terminated_owned_child(tmp_path,monkeypatch):
    import json,os,signal,socket,threading
    from tests.test_cont28_runtime import make_install
    from scripts import release_processes as process
    from scripts import application_releases as controller
    install,_,initial=make_install(tmp_path)
    real_health=process._health;seen=[];timers=[];stop_observations=[]
    def fail_after_real_health(child,port,*args):
        real_health(child,port,*args)
        seen.append((child,port))
        raise OSError('independent startup failure after actual healthy API')
    def terminate_without_wait(record):
        child=seen[0][0]
        assert record['pid']==child.pid
        # Keep the real child alive until after this simulated asynchronous stop
        # returns. SIGCONT then permits uvicorn to handle its pending SIGTERM.
        os.kill(child.pid,signal.SIGSTOP)
        os.waitpid(child.pid,os.WUNTRACED)
        child.terminate()
        stop_observations.append(child.poll())
        def resume():
            try:os.kill(child.pid,signal.SIGCONT)
            except ProcessLookupError:pass
        timer=threading.Timer(.2,resume);timers.append(timer);timer.start()
    monkeypatch.setattr(process,'_health',fail_after_real_health)
    monkeypatch.setattr(process,'_stop',terminate_without_wait)
    try:
        with pytest.raises(OSError,match='independent startup failure'):
            process.start_active(install)
        assert stop_observations==[None]
        assert len(seen)==1
        child,port=seen[0]
        assert child.poll() is not None
        with socket.socket() as sock:assert sock.connect_ex(('127.0.0.1',port))!=0
        state=controller.status(install)['activation']
        assert state['runtime_generation']==initial['activation']['runtime_generation']
        assert state['mode']=='RECOVERY_REQUIRED' and state['startup_failure'] is True
        runtime=controller._runtime(install,state)
        assert not (runtime/'processes.json').exists()
        assert json.loads((runtime/'release-stop.json').read_text())['startup_failed'] is True
    finally:
        for timer in timers:timer.join(timeout=2)
        for child,_ in seen:
            if child.poll() is None:
                os.kill(child.pid,signal.SIGCONT);child.kill();child.wait(timeout=5)
