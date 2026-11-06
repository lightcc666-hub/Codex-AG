"""Node React handlers -> existing fetch contract -> real managed ASGI API.

No browser or socket listener. The synthetic bearer token travels only through
local pipes; retained request records omit authorization.
"""
import json
import select
import subprocess
import time
from pathlib import Path
import pytest
from apps.api.core import database
from tests.test_shadow_explicit_retry import managed,fail_day


@pytest.mark.parametrize('scenario',['success','expired','denied','lost','bad_success'])
def test_actual_api_ui_retry_journey(managed,monkeypatch,tmp_path,scenario):
    client,app,f=managed;run,session=fail_day(managed,monkeypatch,tmp_path)
    original=client.get('/api/v1/shadow-runs/'+run).json()
    listed=next(s for s in client.get('/api/v1/shadow-strategies').json()['items'] if s['id']==f['strategy']['id'])
    root=Path(__file__).resolve().parents[1]
    role='viewer' if scenario=='denied' else 'owner'
    requests=[];done=None
    with (tmp_path/'node-stderr.log').open('w') as err:
        child=subprocess.Popen(['node','tests/shadowRetryBridge.mjs'],cwd=root/'apps/web',stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=err,text=True,bufsize=1)
        try:
            child.stdin.write(json.dumps({'token':app.state.tokens[role],'run':original,'strategy':listed,'scenario':scenario,'html':str(tmp_path/'ui-result.html')})+'\n');child.stdin.flush()
            deadline=time.monotonic()+45
            while child.poll() is None and time.monotonic()<deadline:
                if not select.select([child.stdout],[],[],1)[0]:continue
                line=child.stdout.readline()
                if not line:break
                message=json.loads(line)
                if message['op']=='done':done=message;break
                assert message['op']=='request'
                assert message['headers']['Authorization']=='Bearer '+app.state.tokens[role]
                assert message['url'] in ('/api/v1/shadow-runs/'+run,'/api/v1/shadow-runs/'+run+'/recovery-preview','/api/v1/shadow-runs/'+run+'/retry')
                if message['method']=='POST':
                    assert len([r for r in requests if r['method']=='POST'])==0 # double UI click cannot resend
                    assert set(json.loads(message['body']))=={'reason','expected_preview_sha256'}
                    if scenario=='expired':
                        with database(app.state.var_dir) as c:c.execute('UPDATE shadow_accounts SET reason=? WHERE id=?',('synthetic state changed after preview',f['account']['id']))
                response=client.request(message['method'],message['url'],content=message.get('body'),headers=message['headers'])
                payload=response.json()
                requests.append({'path':message['url'],'method':message['method'],'body':json.loads(message['body']) if message.get('body') else None,'status':response.status_code,'authenticated_role':role})
                reply={'seq':message['seq'],'status':response.status_code,'body':payload}
                if message['method']=='POST' and scenario in ('lost','bad_success'):
                    assert response.status_code==200
                    if scenario=='lost':reply={'seq':message['seq'],'network_error':True}
                    else:reply['body']={**payload,'fence':0} # transport corruption, real server committed once
                child.stdin.write(json.dumps(reply)+'\n');child.stdin.flush()
            child.wait(timeout=5)
        finally:
            if child.poll() is None:child.kill();child.wait(timeout=5)
            child.stdin.close();child.stdout.close()
    assert child.returncode==0,(tmp_path/'node-stderr.log').read_text()
    assert done is not None
    with database(app.state.var_dir) as c:
        row=c.execute('SELECT status,fence,content FROM shadow_daily_runs WHERE id=?',(run,)).fetchone()
        commits=c.execute("SELECT COUNT(*) FROM shadow_events WHERE kind='DAILY_RUN_COMMITTED'").fetchone()[0]
        assert commits==(0 if scenario in ('expired','denied') else 1)
        assert row['fence']==(1 if commits==0 else 2)
        content=json.loads(row['content']);assert content['valid_forward_observation'] is False and content['real_forward_verified'] is False
    assert len([r for r in requests if r['method']=='POST'])==1
    assert requests[0]['method']==requests[1]['method']==requests[2]['method']=='GET'
    html=(tmp_path/'ui-result.html').read_text()
    assert app.state.tokens[role] not in html and '真实有效观察日增量为 0' in html
    (tmp_path/'journey.json').write_text(json.dumps({'scenario':scenario,'requests':requests,'outcome':done,'commits':commits,'fence':row['fence'],'real_days':0,'browser_used':False,'windows_native':False},ensure_ascii=False,indent=2))
