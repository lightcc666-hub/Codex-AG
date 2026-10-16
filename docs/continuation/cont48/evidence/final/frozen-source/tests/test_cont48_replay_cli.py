"""Actual offline subprocess CLI contracts; authored here, scheduled by root."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from test_cont48_bindings import bound_input,register

SCRIPT=Path(__file__).resolve().parents[1]/'scripts'/'replay-research-simulation.py'
LIMIT=16*1024*1024


def run_cli(tmp_path,name,*args):
    result=subprocess.run([sys.executable,str(SCRIPT),*map(str,args)],capture_output=True,text=True,timeout=60,
                          env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'))
    (tmp_path/(name+'.process.json')).write_text(json.dumps({'argv':list(map(str,args)),'exit':result.returncode,
                                                         'stdout':result.stdout,'stderr':result.stderr},indent=2))
    return result


@pytest.mark.parametrize('kind',['native','integration'])
def test_real_offline_cli_formats_canonical_anchor_and_exclusive_output(client,app,bound_input,tmp_path,kind):
    aid,body,_=bound_input;binding,_=register(client,aid,body)
    suffix='bundle' if kind=='native' else 'integration-bundle'
    response=client.get('/api/v1/accounts/'+aid+'/research-bindings/'+binding['binding_id']+'/'+suffix)
    assert response.status_code==200,response.text
    envelope=response.json();source=tmp_path/(kind+'.json');source.write_text(json.dumps(envelope,ensure_ascii=False))
    output=tmp_path/(kind+'.verified.json')
    result=run_cli(tmp_path,kind+'-valid',source,'--expected-sha256',envelope['expected_sha256'],'--output',output)
    assert result.returncode==0,result.stderr
    value=json.loads(output.read_text())
    assert value['status']==('VERIFIED_HISTORICAL_BINDING' if kind=='native' else 'VERIFIED_HISTORICAL_INTEGRATION')
    assert value['current_authority_restored'] is False
    retained=output.read_bytes()
    repeat=run_cli(tmp_path,kind+'-existing',source,'--expected-sha256',envelope['expected_sha256'],'--output',output)
    assert repeat.returncode!=0 and output.read_bytes()==retained
    wrong=tmp_path/(kind+'.wrong.json')
    rejected=run_cli(tmp_path,kind+'-wrong-anchor',source,'--expected-sha256','0'*64,'--output',wrong)
    assert rejected.returncode!=0 and not wrong.exists()
    missing=run_cli(tmp_path,kind+'-missing-anchor',source,'--output',wrong)
    assert missing.returncode!=0 and not wrong.exists()
    # Original snapshot-only input remains independently verifiable.
    plain=tmp_path/(kind+'.snapshot.json');plain.write_text(json.dumps(envelope['snapshot']))
    plain_out=tmp_path/(kind+'.plain-verified.json')
    result=run_cli(tmp_path,kind+'-plain',plain,'--expected-sha256',envelope['expected_sha256'],'--output',plain_out)
    assert result.returncode==0,result.stderr
    envelope['current_authority_restored']=True
    source.write_text(json.dumps(envelope))
    forbidden=run_cli(tmp_path,kind+'-authority',source,'--expected-sha256',envelope['expected_sha256'],'--output',wrong)
    assert forbidden.returncode!=0 and 'AUTHORITY' in forbidden.stderr and not wrong.exists()


def test_cli_bounded_input_and_unknown_format_do_not_create_output(tmp_path):
    source=tmp_path/'over-limit.json'
    with source.open('wb') as stream:stream.truncate(LIMIT+1)
    output=tmp_path/'must-not-exist.json'
    result=run_cli(tmp_path,'oversized',source,'--expected-sha256','0'*64,'--output',output)
    assert result.returncode!=0 and '16_MIB' in result.stderr and not output.exists()
    unknown=tmp_path/'unknown.json';unknown.write_text('{"schema_version":"unknown"}')
    result=run_cli(tmp_path,'unknown',unknown,'--expected-sha256','0'*64,'--output',output)
    assert result.returncode!=0 and 'UNSUPPORTED_BUNDLE_FORMAT' in result.stderr and not output.exists()
