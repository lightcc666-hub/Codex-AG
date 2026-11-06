"""Hand-authored artificial fixtures exercising user-file mode; no vendor data."""
import copy,json,os,subprocess,sys
from pathlib import Path
import pytest
from apps.api.core import digest
from apps.api.offline_research import research
from apps.api.offline_report import render
from test_offline_research import inputs


def history_inputs():
    values=inputs();rows=json.loads(values[0]);reference=json.loads(values[1])
    for row in rows:row.update(limit_up_price='10000',limit_down_price='0.01')
    reference.update(synthetic=False,provenance='manual_declaration',license='Artificial test license: local backtest permission')
    values[0]=json.dumps(rows).encode();values[1]=json.dumps(reference).encode()
    values[2]=b'Hand-authored artificial fixture for local history research tests only; not vendor data.'
    values[3].update(synthetic=False,permission_assertion='USER_DECLARED_SAMPLE_CHECK_PERMISSION',sample_sha256=digest(values[0]),reference_sha256=digest(values[1]),license_evidence_sha256=digest(values[2]))
    rights={'assertion':'USER_DECLARED_HISTORICAL_RESEARCH_PERMISSION','scope':'LOCAL_BACKTEST_ONLY','source_id':values[3]['source_id'],
        'license_evidence_sha256':digest(values[2]),'valid_from':values[3]['valid_from'],'valid_until':values[3]['valid_until']}
    return values,rights


def run(values,rights):return research(*values,{'name':'人工历史格式样例','strategy':'equal_weight'},'USER_DECLARED_HISTORICAL_RESEARCH',historical_permission=rights)


def test_actual_history_cli_and_clear_unverified_report(tmp_path):
    values,rights=history_inputs();args=[]
    for name,value in zip(('sample','reference','license-evidence','declaration'),values):
        p=tmp_path/name;p.write_bytes(json.dumps(value).encode() if isinstance(value,dict) else value);args.extend(['--'+name,str(p)])
    for name,value in [('research-permission',rights),('config',{'name':'人工历史格式样例'})]:
        p=tmp_path/name;p.write_text(json.dumps(value));args.extend(['--'+name,str(p)])
    output=tmp_path/'history.html';runtime=tmp_path/'untouched'
    cmd=[sys.executable,str(Path(__file__).resolve().parents[1]/'scripts/offline-research.py'),*args,'--confirm-user-declared-history','--format','html','--output',str(output)]
    result=subprocess.run(cmd,env={**os.environ,'ASHARE_VAR_DIR':str(runtime)},capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stdout+result.stderr
    content=output.read_text()
    assert '用户提供历史行情文件' in content and '未独立验证' in content
    assert '自编合成数据研究。' not in content and not runtime.exists()
    record=run(values,rights)
    assert not record['synthetic'] and not record['license_authorized'] and record['effective_forward_days']==0
    assert record['inspection']['permission_status']=='UNVERIFIED_DECLARATION_ONLY'
    assert record['real_shadow_start']=='BLOCKED' and record['result']['trades']


@pytest.mark.parametrize('fault',['rights_missing','expired','source','hash','limits','time','missing_day','unknown_units'])
def test_history_rejections(fault):
    values,rights=history_inputs()
    if fault=='rights_missing':rights=None
    if fault=='expired':rights['valid_until']='2000-01-01T00:00:00Z'
    if fault=='source':rights['source_id']='other'
    if fault=='hash':rights['license_evidence_sha256']='0'*64
    if fault=='unknown_units':values[3]['units']['volume']='unknown'
    if fault in ('limits','time','missing_day'):
        rows=json.loads(values[0])
        if fault=='limits':rows[0].pop('limit_up_price')
        if fault=='time':rows[0]['available_at']='2025-01-01'
        if fault=='missing_day':rows=rows[3:6]+rows[9:]
        values[0]=json.dumps(rows).encode();values[3]['sample_sha256']=digest(values[0])
    with pytest.raises(ValueError):run(values,rights)


def test_later_revision_cannot_change_earlier_decisions():
    values,rights=history_inputs();baseline=run(values,rights)
    rows=json.loads(values[0]);revision=copy.deepcopy(rows[0]);revision.update(revision=2,available_at='2025-12-01T18:00:00+08:00',close='10.10',high='11')
    rows.append(revision);values[0]=json.dumps(rows).encode();values[3]['sample_sha256']=digest(values[0])
    assert run(values,rights)['result']==baseline['result']


def test_manual_csv_and_json_have_same_research_result():
    import csv,io
    values,rights=history_inputs();expected=run(values,rights)['result']
    rows=json.loads(values[0]);columns=['symbol','date','open','high','low','close','volume','amount','available_at','revision','trade_status','company_action','price_type','limit_up_price','limit_down_price']
    stream=io.StringIO(newline='');writer=csv.DictWriter(stream,fieldnames=columns);writer.writeheader()
    for row in rows:writer.writerow({k:row[k] for k in columns})
    values[0]=stream.getvalue().encode();values[3].update(format='csv',sample_sha256=digest(values[0]))
    assert run(values,rights)['result']==expected
