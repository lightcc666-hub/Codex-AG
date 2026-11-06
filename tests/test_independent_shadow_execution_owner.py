"""Independent no-timeout-takeover probes; synthetic model and local TestClient only."""
import json
from datetime import timedelta
import pytest
from apps.api import shadow_runtime as runtime
from apps.api.core import database
from tests.test_shadow_runtime import prepare_shadow,daily
from tests.test_portfolio_research import post


def reserve(app,f):
    var=app.state.var_dir
    with database(var) as c:
        s=runtime.strategy(c,f['strategy']['id']);a=runtime.account(c,f['account']['id'])
        row=runtime.make_run(c,a,s,f['dates'][62]);data=json.loads(row['content'])
        data['execution_owner']=runtime.execution_owner(var)
        c.execute("UPDATE shadow_daily_runs SET status='RUNNING',fence=7,lease_until=?,content=? WHERE id=?",((f['clock'][0]-timedelta(days=1)).isoformat(),json.dumps(data),row['id']))
    return row['id']


def test_expired_same_day_remains_same_reservation(client,app,monkeypatch):
    f=prepare_shadow(client,app,monkeypatch);identifier=reserve(app,f)
    same=daily(client,f,62);assert same.status_code==200,same.text
    assert same.json()['status']=='RUNNING' and same.json()['fence']==7 and same.json()['id']==identifier
    later=daily(client,f,63);assert later.status_code==409,later.text
    with database(app.state.var_dir) as c:assert c.execute('SELECT count(*) FROM shadow_daily_runs').fetchone()[0]==1


def test_strategy_replacement_does_not_hide_unresolved_account_execution(client,app,monkeypatch):
    f=prepare_shadow(client,app,monkeypatch);reserve(app,f)
    response=post(client,'/shadow-strategies',{**f['config'],'name':'replacement while execution unknown'})
    assert response.status_code==409,response.text


def test_changed_process_owner_cannot_publish_or_fail_original_run(client,app,monkeypatch):
    f=prepare_shadow(client,app,monkeypatch)
    def lost_owner(*args,**kwargs):
        monkeypatch.setattr(runtime,'_PROCESS_SESSION','different-synthetic-process')
        raise ValueError('synthetic compute failure after owner loss')
    from apps.api import shadow_engine
    monkeypatch.setattr(shadow_engine,'advance_shadow',lost_owner)
    response=daily(client,f,62)
    assert response.status_code==409,response.text
    assert response.json()['error']['code']=='SHADOW_EXECUTION_OWNER_CHANGED'
    with database(app.state.var_dir) as c:
        row=c.execute('SELECT * FROM shadow_daily_runs').fetchone()
        assert row['status']=='RUNNING' and row['fence']==1
        assert 'error' not in json.loads(row['content'])


@pytest.mark.parametrize('compute_raises',[False,True])
def test_gap_recovery_lost_owner_preserves_reserved_run_and_committed_prefix(client,app,monkeypatch,compute_raises):
    from apps.api import shadow_engine
    from fastapi import HTTPException
    f=prepare_shadow(client,app,monkeypatch)
    assert daily(client,f,62).status_code==200
    with database(app.state.var_dir) as c:
        prior=c.execute('SELECT state FROM shadow_strategies WHERE id=?',(f['strategy']['id'],)).fetchone()[0]
    original=shadow_engine.recover_missing_session
    def lose(*args,**kwargs):
        result=None if compute_raises else original(*args,**kwargs)
        monkeypatch.setattr(runtime,'_PROCESS_SESSION','replacement-owner-during-gap')
        if compute_raises:raise ValueError('synthetic gap compute failure')
        return result
    monkeypatch.setattr(shadow_engine,'recover_missing_session',lose)
    with pytest.raises(HTTPException) as error:
        runtime.recover_gap_day(app.state.var_dir,f['strategy']['id'],f['dates'][63],'owner','synthetic isolated recovery')
    assert error.value.detail['code']=='SHADOW_EXECUTION_OWNER_CHANGED'
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT state FROM shadow_strategies WHERE id=?',(f['strategy']['id'],)).fetchone()[0]==prior
        row=c.execute('SELECT * FROM shadow_daily_runs WHERE trade_date=?',(f['dates'][63],)).fetchone()
        assert row['status']=='RUNNING' and row['fence']==1
        assert 'error' not in json.loads(row['content'])
