import copy
import json
import os
import subprocess
import sys
from pathlib import Path
from decimal import Decimal
import pytest
from apps.api.core import digest
from apps.api.offline_research import research
from apps.api.data import demo_payload
from test_reference_data import reference_payload
from test_sample_inspection import fixture


def inputs():
    data=demo_payload().model_dump(mode='json',exclude_none=True)
    for r in data['rows']:r['amount']=str(Decimal(r['close'])*r['volume'])
    sample=json.dumps(data['rows']).encode();ref=json.dumps(reference_payload(data)).encode()
    license=b'Self authored synthetic fixture; offline checks and research permitted.'
    spec=fixture()[3];spec.update(sample_sha256=digest(sample),reference_sha256=digest(ref),license_evidence_sha256=digest(license),units={'volume':'shares','amount':'CNY','price':'CNY_PER_SHARE'})
    return [sample,ref,license,spec]


def test_actual_cli_creates_report_without_database_or_queue(tmp_path):
    values=inputs();paths=[]
    for name,value in zip(('sample','reference','license-evidence','declaration'),values):
        p=tmp_path/name;p.write_bytes(json.dumps(value).encode() if isinstance(value,dict) else value);paths.extend(['--'+name,str(p)])
    config=tmp_path/'config';config.write_text(json.dumps({'name':'离线研究','strategy':'equal_weight'}))
    output=tmp_path/'report.json';runtime=tmp_path/'must-not-exist'
    command=[sys.executable,str(Path(__file__).resolve().parents[1]/'scripts/offline-research.py'),*paths,'--config',str(config),'--output',str(output),'--confirm-self-authored-research']
    result=subprocess.run(command,capture_output=True,text=True,env=dict(os.environ,ASHARE_VAR_DIR=str(runtime)),timeout=30)
    assert result.returncode==0,result.stdout+result.stderr
    report=json.loads(output.read_text());assert report['effective_forward_days']==0 and not report['account_created'] and not report['live_enabled']
    assert len(report['result']['equity_curve'])==80 and report['result']['trades']
    assert not runtime.exists()
    before=output.read_bytes();again=subprocess.run(command,capture_output=True,text=True,timeout=30)
    assert again.returncode==2 and output.read_bytes()==before


@pytest.mark.parametrize('fault',['permission','real','corrupt','expired','config_id','unknown_config','exponent','missing_day'])
def test_fail_closed(fault):
    values=inputs();config={'name':'反例'};permission='SELF_AUTHORED_SYNTHETIC_RESEARCH'
    if fault=='permission':permission=None
    if fault=='real':values[3].update(synthetic=False,permission_assertion='USER_DECLARED_SAMPLE_CHECK_PERMISSION')
    if fault=='corrupt':values[0]+=b'broken'
    if fault=='expired':values[3]['valid_until']='2000-01-01T00:00:00Z'
    if fault=='config_id':config['configuration_version_id']='pretend'
    if fault=='unknown_config':config['live_enabled']=True
    if fault=='exponent':config['commission_rate']='1e-1000000000'
    if fault=='missing_day':
        rows=json.loads(values[0]);rows=[r for r in rows if r['date']!=rows[12]['date']]
        values[0]=json.dumps(rows).encode();values[3]['sample_sha256']=digest(values[0])
    with pytest.raises(ValueError):research(*values,config,permission)


def test_future_revisions_do_not_change_earlier_decisions():
    values=inputs();config={'name':'时点反例','strategy':'equal_weight'}
    first=research(*values,config,'SELF_AUTHORED_SYNTHETIC_RESEARCH')
    rows=json.loads(values[0]);revision=copy.deepcopy(rows[0]);revision.update(revision=2,available_at='2025-12-01T00:00:00Z',close='10.10',high='11')
    rows.append(revision);values[0]=json.dumps(rows).encode();values[3]['sample_sha256']=digest(values[0])
    second=research(*values,config,'SELF_AUTHORED_SYNTHETIC_RESEARCH')
    assert first['result']==second['result']


def test_bundled_example_from_other_directory_and_safe_retry(tmp_path):
    script=Path(__file__).resolve().parents[1]/'scripts/offline-research.py'
    runtime=tmp_path/'must-not-exist';output=tmp_path/'中文报告.json'
    command=[sys.executable,str(script),'--example','--output',str(output)]
    env=dict(os.environ,ASHARE_VAR_DIR=str(runtime))
    denied=subprocess.run(command,cwd=tmp_path,env=env,capture_output=True,text=True,timeout=30)
    assert denied.returncode==2 and json.loads(denied.stdout)['error_code']=='RESEARCH_PERMISSION_REQUIRED'
    assert not output.exists()
    approved=command+['--confirm-self-authored-research']
    done=subprocess.run(approved,cwd=tmp_path,env=env,capture_output=True,text=True,timeout=30)
    assert done.returncode==0,done.stdout+done.stderr
    summary=json.loads(done.stdout);report=json.loads(output.read_text())
    assert summary['sessions']==80 and summary['simulated_trades']>0
    assert '合成研究已完成' in summary['message'] and not report['account_created']
    original=output.read_bytes()
    duplicate=subprocess.run(approved,cwd=tmp_path,env=env,capture_output=True,text=True,timeout=30)
    assert duplicate.returncode==2 and json.loads(duplicate.stdout)['error_code']=='OUTPUT_EXISTS'
    conflict=subprocess.run(approved+['--config','missing'],cwd=tmp_path,env=env,capture_output=True,text=True,timeout=30)
    assert conflict.returncode==2 and json.loads(conflict.stdout)['error_code']=='EXAMPLE_INPUT_CONFLICT'
    assert output.read_bytes()==original and not runtime.exists()
