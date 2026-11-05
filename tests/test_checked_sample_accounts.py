"""Shared-role workspace: distinct paper books, not tenant privacy."""
from apps.api.core import database
from test_portfolio_research import ok,post
from test_checked_sample_import import payload


def test_import_never_creates_or_modifies_paper_accounts(client,app):
    a=ok(client,'/shadow-accounts',{'name':'synthetic A','mode':'BACKFILL','initial_cash':'10000'})
    b=ok(client,'/shadow-accounts',{'name':'synthetic B','mode':'BACKFILL','initial_cash':'20000'})
    assert a['id']!=b['id']
    def snapshot():
        with database(app.state.var_dir) as c:
            return ([tuple(r) for r in c.execute('SELECT * FROM shadow_accounts ORDER BY id')],
                    [tuple(r) for r in c.execute('SELECT * FROM shadow_events ORDER BY seq')])
    before=snapshot()
    first=ok(client,'/data/checked-sample-imports',payload());second=ok(client,'/data/checked-sample-imports',payload())
    assert first['dataset_id']==second['dataset_id'] and snapshot()==before
    for role in ('researcher','viewer','research_worker','evaluator'):
        client.headers['Authorization']='Bearer '+app.state.tokens[role]
        assert post(client,'/shadow-accounts/'+a['id']+'/pause',{'reason':'unauthorized synthetic test'}).status_code==403
    client.headers['Authorization']='Bearer '+app.state.tokens['owner']
    assert snapshot()==before
    ok(client,'/shadow-accounts/'+a['id']+'/pause',{'reason':'only pause synthetic A'})
    assert client.get('/api/v1/shadow-accounts/'+a['id']+'/health').json()['paused'] is True
    assert client.get('/api/v1/shadow-accounts/'+b['id']+'/health').json()['paused'] is False
