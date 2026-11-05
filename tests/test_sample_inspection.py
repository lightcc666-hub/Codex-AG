"""Self-authored local sample files only; no permission or provider is verified."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import pytest
from apps.api.core import digest
from apps.api.data import demo_payload
from apps.api.sample_inspection import inspect_sample
from test_reference_data import reference_payload


def fixture():
    data=demo_payload().model_dump(mode='json');data['rows']=data['rows'][:6]
    reference=reference_payload(data)
    rows=[]
    for r in data['rows']:
        rows.append({'symbol':r['symbol'],'date':r['date'],'open':'10','high':'11','low':'9','close':'10',
            'volume':10,'amount':'10','available_at':r['available_at'],'ingested_at':'2000-01-01T00:00:00Z'})
    sample=json.dumps(rows).encode();ref=json.dumps(reference,ensure_ascii=False).encode()
    license=b'SELF AUTHORED SYNTHETIC FIXTURE. Permission for offline software sample checks only. Not a vendor license.'
    spec={'source_id':'self-authored-sample','synthetic':True,'format':'json',
        'units':{'volume':'lots','shares_per_lot':100,'amount':'THOUSAND_CNY','price':'CNY_PER_SHARE'},
        'sample_sha256':digest(sample),'reference_sha256':digest(ref),'license_evidence_sha256':digest(license),
        'permission_assertion':'SELF_AUTHORED_SYNTHETIC','permission_scope':'OFFLINE_SAMPLE_CHECK',
        'valid_from':'2024-01-01T00:00:00Z','valid_until':'2099-01-01T00:00:00Z'}
    return sample,ref,license,spec


def assess(v):
    r=inspect_sample(*v)
    assert r['license_authorized'] is False and r['real_shadow_start']=='BLOCKED'
    assert r['effective_day_increment']==0 and r['published'] is False and r['live_permission'] is False
    return r


def test_reuses_import_units_reference_and_local_receipt():
    v=fixture();r=assess(v)
    assert r['offline_checks_passed'],r
    assert r['summary']['rows']==6
    assert r['summary']['unit_factors']['volume_to_shares']=='100'
    assert r['summary']['unit_factors']['amount_to_cny']=='1000'
    assert r['bindings']['sample_sha256']==digest(v[0])
    assert r['bindings']['local_received_at']==r['inspection_received_at']
    assert r['receipt_authority']=='LOCAL_FILE_INSPECTION_NOT_PROVIDER_RECEIPT'
    assert '2000-01-01' not in json.dumps(r)


@pytest.mark.parametrize('mutation',['unknown','expired','bad_scope','no_license','sample_corrupt','reference_corrupt','license_corrupt','units'])
def test_permission_or_file_faults_fail_closed(mutation):
    v=list(fixture())
    if mutation=='unknown':v[3]['permission_assertion']='UNKNOWN'
    if mutation=='expired':v[3]['valid_until']='2001-01-01T00:00:00Z'
    if mutation=='bad_scope':v[3]['permission_scope']='LIVE_TRADING'
    if mutation=='no_license':v[2]=b''
    if mutation=='sample_corrupt':v[0]+=b' '
    if mutation=='reference_corrupt':v[1]+=b' '
    if mutation=='license_corrupt':v[2]+=b' '
    if mutation=='units':v[3]['units'].pop('shares_per_lot')
    r=assess(v);assert not r['offline_checks_passed'] and r['bindings'] is None and r['summary'] is None


@pytest.mark.parametrize('mutation',['calendar_gap','closed','duplicate','future','missing_field'])
def test_rehashed_bad_market_contract_is_still_rejected(mutation):
    v=list(fixture());ref=json.loads(v[1]);rows=json.loads(v[0])
    if mutation=='calendar_gap':ref['calendar'].pop()
    if mutation=='closed':ref['calendar'][0]['is_open']=False
    if mutation=='duplicate':rows.append(rows[0])
    if mutation=='future':rows[0]['available_at']='2098-01-01T00:00:00Z'
    if mutation=='missing_field':rows[0].pop('volume')
    v[0]=json.dumps(rows).encode();v[1]=json.dumps(ref).encode()
    v[3].update(sample_sha256=digest(v[0]),reference_sha256=digest(v[1]))
    result=assess(v)
    assert not result['offline_checks_passed']
    if mutation=='duplicate':assert len(result['errors'])>1


def test_actual_cli_writes_only_new_report_and_rejects_overwrite(tmp_path):
    v=fixture();names=['sample.json','reference.json','license.txt','declaration.json']
    for name,value in zip(names,[*v[:3],json.dumps(v[3]).encode()]):(tmp_path/name).write_bytes(value)
    output=tmp_path/'result.json';untouched=tmp_path/'must-not-init'
    env={**os.environ,'ASHARE_VAR_DIR':str(untouched)}
    script=Path(__file__).resolve().parents[1]/'scripts/check-market-sample.py'
    cmd=[sys.executable,str(script)]
    for flag,name in zip(['sample','reference','license-evidence','declaration'],names):cmd+=['--'+flag,str(tmp_path/name)]
    cmd+=['--output',str(output)]
    result=subprocess.run(cmd,cwd=tmp_path,env=env,capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stdout+result.stderr
    before=output.read_bytes();assert json.loads(before)['offline_checks_passed']
    assert subprocess.run(cmd,cwd=tmp_path,env=env,capture_output=True,timeout=20).returncode==2
    assert output.read_bytes()==before and not untouched.exists()


def test_csv_uses_same_import_contract():
    import csv,io
    v=list(fixture());rows=json.loads(v[0]);stream=io.StringIO(newline='')
    writer=csv.DictWriter(stream,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    v[0]=stream.getvalue().encode();v[3].update(format='csv',sample_sha256=digest(v[0]))
    r=assess(v);assert r['offline_checks_passed'] and r['summary']['rows']==6


def test_missing_open_day_is_reported_without_filling_it():
    v=list(fixture());rows=json.loads(v[0]);rows.pop(2)
    v[0]=json.dumps(rows).encode();v[3]['sample_sha256']=digest(v[0])
    r=assess(v);assert not r['offline_checks_passed'] and 'MISSING_OPEN_DAY_BAR' in r['errors']
