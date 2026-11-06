"""Artificial fixtures only, never genuine vendor or user market data."""
import json
import pytest
from apps.api.core import digest
from apps.api.offline_research import research
from apps.api.offline_report import render
from test_user_history import history_inputs,run

@pytest.mark.parametrize('field',['company_action','price_type','trade_status'])
def test_missing_explicit_history_economic_declaration_rejected(field):
    values,rights=history_inputs();rows=json.loads(values[0])
    for row in rows:row.pop(field,None)
    values[0]=json.dumps(rows).encode();values[3]['sample_sha256']=digest(values[0])
    with pytest.raises(Exception):run(values,rights)

@pytest.mark.parametrize('field,value',[('scope','LIVE_TRADING'),('valid_from','2999-01-01T00:00:00Z'),('valid_from','2020-01-01'),('extra','untrusted')])
def test_permission_scope_time_and_unknown_fields(field,value):
    values,rights=history_inputs();rights[field]=value
    with pytest.raises(Exception):run(values,rights)

@pytest.mark.parametrize('field,value',[('company_action','DIVIDEND'),('company_action','UNKNOWN'),('price_type','adjusted')])
def test_unsupported_economic_data_never_runs(field,value):
    values,rights=history_inputs();rows=json.loads(values[0]);rows[0][field]=value
    values[0]=json.dumps(rows).encode();values[3]['sample_sha256']=digest(values[0])
    with pytest.raises(Exception):run(values,rights)


def test_rehashed_authority_flags_never_render_as_authorized():
    values,rights=history_inputs();original=run(values,rights)
    for field,value in [('license_authorized',True),('real_shadow_start','READY'),('permission_status','VERIFIED')]:
        record={**original,field:value}
        record['result_sha256']=digest({k:v for k,v in record.items() if k!='result_sha256'})
        with pytest.raises(ValueError,match='OFFLINE_REPORT_INVALID'):render(record)


def test_sample_permission_cannot_substitute_research_permission():
    values,rights=history_inputs()
    with pytest.raises(ValueError):research(*values,{'name':'test'},'SELF_AUTHORED_SYNTHETIC_RESEARCH',historical_permission=rights)
    with pytest.raises(ValueError):research(*values,{'name':'test'},'USER_DECLARED_HISTORICAL_RESEARCH')


def test_rebinding_evidence_requires_both_declarations():
    values,rights=history_inputs();values[2]=b'Different artificial evidence'
    values[3]['license_evidence_sha256']=digest(values[2])
    with pytest.raises(ValueError,match='HISTORICAL_PERMISSION_BINDING'):run(values,rights)

@pytest.mark.parametrize('flags',[
    ['--research-permission','missing','--confirm-user-declared-history','--example'],
    ['--research-permission','missing','--confirm-user-declared-history','--confirm-self-authored-research'],
    ['--research-permission','missing'],['--confirm-user-declared-history'],
])
def test_cli_history_modes_require_exclusive_explicit_confirmation(tmp_path,flags):
    import os,subprocess,sys
    from pathlib import Path
    output=tmp_path/'out.html';runtime=tmp_path/'no-runtime'
    result=subprocess.run([sys.executable,str(Path(__file__).resolve().parents[1]/'scripts/offline-research.py'),*flags,'--output',str(output)],
        cwd=tmp_path,env={**os.environ,'ASHARE_VAR_DIR':str(runtime)},capture_output=True,text=True,timeout=10)
    assert result.returncode==2
    assert json.loads(result.stdout)['error_code']=='HISTORICAL_PERMISSION_REQUIRED'
    assert not output.exists() and not runtime.exists()


def test_whitespace_evidence_rejected_even_if_both_digests_match():
    values,rights=history_inputs();values[2]=b' \n\t '
    values[3]['license_evidence_sha256']=rights['license_evidence_sha256']=digest(values[2])
    with pytest.raises(ValueError,match='LICENSE_EVIDENCE_EMPTY'):run(values,rights)


def test_csv_explicit_basis_required_without_breaking_valid_csv():
    import csv,io
    values,rights=history_inputs();rows=json.loads(values[0]);columns=list(rows[0])
    def encode(fields):
        buffer=io.StringIO();writer=csv.DictWriter(buffer,fieldnames=fields,extrasaction='ignore');writer.writeheader();writer.writerows(rows)
        values[0]=buffer.getvalue().encode();values[3].update(format='csv',sample_sha256=digest(values[0]))
    encode(columns)
    assert run(values,rights)['schema_version']=='offline-user-history-research-v1'
    encode([k for k in columns if k!='company_action'])
    with pytest.raises(ValueError,match='HISTORICAL_EXPLICIT_TRADING_BASIS_REQUIRED'):run(values,rights)

@pytest.mark.parametrize('value',['',None])
def test_empty_trade_status_does_not_become_trading(value):
    values,rights=history_inputs();rows=json.loads(values[0])
    for row in rows:row['trade_status']=value
    values[0]=json.dumps(rows).encode();values[3]['sample_sha256']=digest(values[0])
    with pytest.raises(Exception):run(values,rights)
