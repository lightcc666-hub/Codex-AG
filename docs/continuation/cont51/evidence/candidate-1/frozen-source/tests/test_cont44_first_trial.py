from copy import deepcopy
from apps.api.core import database
from test_portfolio_research import ok,post
from test_walkforward_research import development
from apps.api.portfolio_research import read_object

def register_trial(client):
    body={'name':'独立首次旅程','cash_cny':'100000.00','max_holding_sessions':3}
    preview=ok(client,'/first-trial/preview',body)
    return ok(client,'/first-trial/register',{**body,'expected_preview_sha256':preview['preview_sha256']}),body,preview

def test_first_trial_registration_run_report_and_restore(client,app,tmp_path):
    t,body,preview=register_trial(client)
    assert t['next_step']=='RUN_DEVELOPMENT' and t['job'] is None
    duplicate=ok(client,'/first-trial/register',{**body,'expected_preview_sha256':preview['preview_sha256']})
    assert duplicate['id']==t['id'] and duplicate['plan_id']==t['plan_id']
    with database(app.state.var_dir) as c:assert c.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==0
    plan=read_object(app.state.var_dir,t['plan_id'],'wf_plan');development(client,app,plan)
    current=client.get('/api/v1/first-trial/'+t['id']).json();assert current['job']['status']=='SUCCEEDED'
    payload={'plan_id':t['plan_id'],'arm':'candidate','period':'MONTHLY','period_date':t['period_date']}
    p=ok(client,'/research-reports/preview',payload);r=ok(client,'/research-reports',{**payload,'expected_preview_sha256':p['preview_sha256']})
    positions=r['content']['analysis']['positions'];assert positions['exit_explanations']
    assert any(e.get('actual_fills') for e in positions['exit_explanations'])
    assert client.get('/api/v1/first-trial/'+t['id']).json()['report_ids']==[r['id']]
    with database(app.state.var_dir) as c:assert c.execute("SELECT COUNT(*) FROM research_access_events WHERE payload LIKE '%FINAL_ACCESS_RESERVED%'").fetchone()[0]==0
    from apps.api.platform import create_backup,restore_backup
    backup=create_backup(app.state.var_dir);target=tmp_path/'restored';restore_backup(app.state.var_dir/'backups'/backup['id'],target)
    assert read_object(target,t['id'],'first_trial')['content']==read_object(app.state.var_dir,t['id'],'first_trial')['content']
    assert read_object(target,r['id'])['content']==r['content']

def test_trial_stale_preview_permissions_stop_and_invalid_cash(client,app):
    body={'name':'安全','cash_cny':'100000.00','max_holding_sessions':3};p=ok(client,'/first-trial/preview',body)
    payload={**body,'expected_preview_sha256':p['preview_sha256']}
    assert post(client,'/first-trial/register',payload,app,'viewer').status_code==403
    assert post(client,'/first-trial/register',payload,app,'researcher').status_code==403
    assert post(client,'/first-trial/register',{**payload,'cash_cny':'200000.00'}).status_code==409
    assert post(client,'/first-trial/preview',{**body,'cash_cny':'0.00'}).status_code==422
    ok(client,'/runtime-controls/stop',{'reason':'独立停止验证'})
    assert post(client,'/first-trial/register',payload).status_code==409
    assert client.get('/api/v1/first-trial/status').json()['trials']==[]
