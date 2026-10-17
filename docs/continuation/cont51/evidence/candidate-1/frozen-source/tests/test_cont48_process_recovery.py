"""Actual child-process commit boundaries; isolated per-test runtime only."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from apps.api.core import database
from test_cont48_bindings import bound_input, register
from test_portfolio_research import ok


@pytest.mark.parametrize('boundary',['before_commit','after_commit'])
def test_binding_process_loss_retries_one_durable_order(client,app,bound_input,tmp_path,boundary):
    aid,body,_=bound_input;binding,_=register(client,aid,body);bid=binding['binding_id']
    request={'target_item_id':binding['binding']['items'][0]['target_item_id'],'business_key':'crash-stable-request',
             'expected_head_sha256':binding['binding']['account_head_sha256'],'approval_confirmed':True}
    payload=tmp_path/'child-input.json'
    payload.write_text(json.dumps({'account_id':aid,'binding_id':bid,'body':request}))
    script=r'''
import json,os,sys
from pathlib import Path
from types import SimpleNamespace
from apps.api import research_simulation_bindings as b
p=json.loads(Path(sys.argv[2]).read_text())
request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(var_dir=Path(sys.argv[1]))),state=SimpleNamespace(role='owner'))
if sys.argv[3]=='before_commit':
    def lose(c,account_id,body,operation,result):os._exit(91)
    b._remember=lose
b.apply(p['account_id'],p['binding_id'],b.ApplyInput.model_validate(p['body']),request)
os._exit(92)
'''
    completed=subprocess.run([sys.executable,'-c',script,str(app.state.var_dir),str(payload),boundary],
                             capture_output=True,text=True,timeout=30,env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'))
    (tmp_path/'child-output.json').write_text(json.dumps({'exit':completed.returncode,'stdout':completed.stdout,'stderr':completed.stderr}))
    assert completed.returncode==({'before_commit':91,'after_commit':92}[boundary]),completed.stderr
    with database(app.state.var_dir,'ledger_shadow.sqlite') as c:
        count=c.execute('SELECT COUNT(*) FROM orders WHERE account_id=?',(aid,)).fetchone()[0]
        assert count==(boundary=='after_commit')
        assert c.execute('SELECT COUNT(*) FROM research_simulation_applications WHERE binding_id=?',(bid,)).fetchone()[0]==count
    path='/accounts/'+aid+'/research-bindings/'+bid+'/applications'
    result=ok(client,path,request)
    assert ok(client,path,request)==result
    with database(app.state.var_dir,'ledger_shadow.sqlite') as c:
        assert c.execute('SELECT COUNT(*) FROM orders WHERE account_id=?',(aid,)).fetchone()[0]==1
        assert c.execute('SELECT COUNT(*) FROM research_simulation_applications WHERE binding_id=?',(bid,)).fetchone()[0]==1
    bundle=client.get('/api/v1/accounts/'+aid+'/research-bindings/'+bid+'/bundle')
    assert bundle.status_code==200,bundle.text
