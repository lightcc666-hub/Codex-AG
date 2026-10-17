"""Independently selected CONT31 negative cases; isolated synthetic engineering.

Execute process cases serially with other release suites: the conservative
global process ownership guard intentionally refuses inaccessible peers.
"""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from scripts import application_releases as c, release_recovery as r
from scripts.release_recovery_facts import facts
from tests.test_cont30_independent import installation_after_rollback, approve, closed_database

ROOT = Path(__file__).resolve().parents[1]


def interrupted(install, tmp_path):
    preview = r.preview_recovery(install, release_id='fixture-b')
    params = dict(preview_id=preview['preview_id'], preview_sha256=preview['preview_sha256'],
                  expected_generation=preview['expected_generation'], operation_id='qa-crash',
                  idempotency_key='qa-crash', actor='independent-qa',
                  reason='Synthetic independent abrupt publication test', confirmation=r.CONFIRMATION)
    payload = tmp_path/'qa-approval.json'
    payload.write_text(json.dumps(params))
    # Crash immediately after durable pointer write, before POINTER_COMMITTED.
    source = '''import json,os,sys
from scripts import application_releases as c,release_recovery as r
original=c._write
def write(path,value):
    result=original(path,value)
    if path.name=='activation.json' and value.get('activation_id')=='qa-crash':
        os._exit(79)
    return result
c._write=write
r.approve_recovery(sys.argv[1],**json.load(open(sys.argv[2])))
'''
    child = subprocess.run([sys.executable, '-c', source, str(install), str(payload)],
                           cwd=ROOT, env={**os.environ, 'PYTHONPATH':str(ROOT)}, capture_output=True, timeout=90)
    assert child.returncode == 79, child.stderr.decode()
    assert not (install/'operations/qa-crash/result.json').exists()
    events = [json.loads(p.read_text()) for p in (install/'operations/qa-crash/events').glob('*.json')]
    assert not any(e.get('state') == 'POINTER_COMMITTED' for e in events)
    return params


def test_qa_pointer_write_without_commit_event_recovers_to_stopped_fresh_generation(tmp_path):
    install, rolled, original = installation_after_rollback(tmp_path)
    retained = Path(rolled['retained_branch']['restored_copy'])
    before = {str(p):facts(p)['digest'] for p in (original, retained)}
    interrupted(install, tmp_path)
    closed = c.recover(install)
    assert closed['state'] == 'RECOVERY_REQUIRED' and closed['automatic_resume'] is False
    crash_receipt = (install/'operations/qa-crash/result.json').read_bytes()
    preview = r.preview_recovery(install, release_id='fixture-b')
    assert preview['status'] == 'READY_FOR_EXPLICIT_APPROVAL'
    assert preview['source_branch']['selection'] == 'VERIFIED_INTERRUPTED_PUBLICATION'
    result = approve(install, preview)
    assert result['activation']['generation'] == closed['activation']['generation'] + 1
    target = c._runtime(install, result['activation'])
    with closed_database(target/'business.sqlite') as db:
        assert db.execute('SELECT stopped FROM runtime_controls WHERE id=1').fetchone() == (1,)
    assert result['recovery']['automatic_start'] is False
    assert result['recovery']['automatic_business_resume'] is False
    assert not (target/'processes.json').exists()
    generations = set((install/'generations').iterdir())
    assert approve(install, preview) == result
    assert set((install/'generations').iterdir()) == generations
    assert (install/'operations/qa-crash/result.json').read_bytes() == crash_receipt
    assert all(facts(Path(p))['digest'] == value for p,value in before.items())


@pytest.mark.parametrize('mutation', ['published_cost', 'old_source', 'credential', 'activation_binding'])
def test_qa_interrupted_publication_changed_evidence_never_admits(tmp_path, mutation):
    install, rolled, original = installation_after_rollback(tmp_path)
    interrupted(install, tmp_path)
    c.recover(install)
    current = c.status(install)['activation']
    if mutation == 'published_cost':
        target = c._runtime(install, current)
        with closed_database(target/'business.sqlite') as db:
            db.execute("UPDATE runtime_controls SET reason='unreviewed fact after publication' WHERE id=1")
    elif mutation == 'old_source':
        with closed_database(original/'business.sqlite') as db:
            db.execute("UPDATE runtime_controls SET reason='changed retained original' WHERE id=1")
    elif mutation == 'credential':
        path = install/'controller/auth_tokens.json'
        value = json.loads(path.read_text()); value['owner'] = 'changed-independent-test-owner'
        path.write_text(json.dumps(value))
    else:
        path = c._runtime(install, current)/'.application-binding.json'
        value = json.loads(path.read_text()); value['fencing_epoch'] += 1
        path.write_text(json.dumps(value))
    pointer = (install/'activation.json').read_bytes()
    with pytest.raises(c.ReleaseError) as caught:
        r.preview_recovery(install, release_id='fixture-b')
    assert caught.value.code in ('RECOVERY_BRANCH_CHANGED', 'RECOVERY_STALE_PREVIEW', 'RECOVERY_INVALID_SNAPSHOT')
    assert (install/'activation.json').read_bytes() == pointer
    assert c.status(install)['activation']['mode'] == 'RECOVERY_REQUIRED'


def training_rows():
    from apps.api import training_cost_settlement as cost
    job = dict(id='qa-training', kind='model_train', status='SUCCEEDED', attempt=1, fence=4)
    snapshot = {'cost_basis':{'kind':'LOCAL_NO_EXTERNAL_CALLS','external_api_cost_cny':'0.00','total_cost_status':'UNKNOWN'}}
    reservation = dict(job_id=job['id'],status='SUCCEEDED',snapshot=json.dumps(snapshot),sha256=cost.sha(snapshot),actual_wall_seconds=1.25)
    attempts = [dict(job_id=job['id'],attempt=1,status='FINISHED',started_at='synthetic',actual_wall_seconds=1.25)]
    return job,reservation,attempts


def declaration_kwargs():
    from apps.api import training_cost_settlement as cost
    return dict(components={'local_compute':'0.25','energy':'0.12','other':'0.00'},
                evidence={key:'Synthetic explicit accounting statement for independent test: '+key for key in cost.COMPONENTS},
                actor='independent-qa',reason='Synthetic all-history accounting golden',confirmation=cost.CONFIRMATION)


def test_qa_training_total_is_exact_37_cents_and_original_unknown_stays_unknown():
    from apps.api import training_cost_settlement as cost
    job,reservation,attempts = training_rows()
    before = json.dumps([job,reservation,attempts],sort_keys=True)
    frozen = cost.context(job,reservation,attempts)
    declared = cost.declaration(**declaration_kwargs())
    assert declared['total_cost_cny'] == '0.37'
    assert declared['provider_invoice_verified'] is False
    receipt = cost.build_receipt(frozen,declared,{'synthetic':'binding'},'synthetic-time',0)
    assert cost.validate_receipt(receipt,frozen)['total_cost_status'] == 'KNOWN_DECLARED'
    assert json.dumps([job,reservation,attempts],sort_keys=True) == before
    assert json.loads(reservation['snapshot'])['cost_basis']['total_cost_status'] == 'UNKNOWN'


@pytest.mark.parametrize('mutation',['unknown_external','unfinished_attempt','missing_attempt','nonterminal','snapshot_tamper'])
def test_qa_cost_reason_cannot_override_unresolved_execution(mutation):
    from apps.api import training_cost_settlement as cost
    job,reservation,attempts = training_rows()
    if mutation == 'unknown_external':
        snapshot=json.loads(reservation['snapshot']);snapshot['cost_basis']['kind']='UNKNOWN'
        reservation.update(snapshot=json.dumps(snapshot),sha256=cost.sha(snapshot))
    elif mutation == 'unfinished_attempt':attempts[0]['status']='OUTCOME_UNKNOWN'
    elif mutation == 'missing_attempt':job['attempt']=2
    elif mutation == 'nonterminal':job['status']='RUNNING'
    else:reservation['sha256']='0'*64
    with pytest.raises(ValueError):cost.context(job,reservation,attempts)


@pytest.mark.parametrize('mutation',['missing_component','missing_zero_evidence','negative','fractional_cent','numeric_not_string'])
def test_qa_cost_declaration_requires_every_exact_amount_and_evidence(mutation):
    from apps.api import training_cost_settlement as cost
    value=declaration_kwargs()
    if mutation=='missing_component':del value['components']['energy']
    elif mutation=='missing_zero_evidence':del value['evidence']['other']
    elif mutation=='negative':value['components']['energy']='-0.12'
    elif mutation=='fractional_cent':value['components']['energy']='0.125'
    else:value['components']['energy']=0.12
    with pytest.raises(ValueError):cost.declaration(**value)


@pytest.mark.parametrize('mutation',['stale_fence','wrong_branch','changed_total','digest_tamper'])
def test_qa_settlement_cannot_move_between_execution_or_branch(mutation):
    from apps.api import training_cost_settlement as cost
    frozen=cost.context(*training_rows())
    binding={'source_digest':'independent-source'}
    receipt=cost.build_receipt(frozen,cost.declaration(**declaration_kwargs()),binding,'synthetic-time',0)
    expected=dict(frozen)
    if mutation=='stale_fence':expected['fence']+=1
    elif mutation=='wrong_branch':binding={'source_digest':'other-source'}
    elif mutation=='changed_total':
        receipt['payload']['declaration']['total_cost_cny']='0.36'
        receipt['sha256']=cost.sha(receipt['payload'])
    else:receipt['sha256']='0'*64
    with pytest.raises(ValueError):cost.validate_receipt(receipt,expected,binding)


def seed_completed_training(runtime):
    job,reservation,attempts = training_rows()
    with closed_database(runtime/'business.sqlite') as db:
        db.execute('INSERT INTO jobs(id,kind,payload,status,created_at,updated_at,attempt,fence) VALUES(?,?,?,?,?,?,?,?)',
                   (job['id'],job['kind'],'{}',job['status'],'synthetic','synthetic',job['attempt'],job['fence']))
        db.execute('INSERT INTO training_reservations VALUES(?,?,?,?,?)',
                   (job['id'],reservation['snapshot'],reservation['sha256'],reservation['status'],1.25))
        db.execute('INSERT INTO training_attempts VALUES(?,?,?,?,?)',(job['id'],1,'FINISHED','synthetic',1.25))


@pytest.mark.parametrize('crash_after_settlement',[False,True])
def test_qa_offline_37_cent_settlement_restores_without_rewriting_original_unknown(tmp_path,crash_after_settlement):
    from scripts import release_training_cost as settlement
    from apps.api import training_cost_settlement as cost
    install,rolled,original=installation_after_rollback(tmp_path,seed_completed_training)
    retained=Path(rolled['retained_branch']['restored_copy'])
    before={str(p):facts(p)['digest'] for p in (original,retained)}
    blocked=r.preview_recovery(install,release_id='fixture-b')
    assert blocked['status']=='BLOCKED'
    assert any(b['code']=='RECOVERY_TRAINING_TOTAL_COST_UNKNOWN' for b in blocked['blockers'])
    preview=settlement.preview_training_cost(install,release_id='fixture-b',job_id='qa-training')
    params=dict(preview_id=preview['preview_id'],preview_sha256=preview['preview_sha256'],**declaration_kwargs())
    receipt=settlement.settle_training_cost(install,**params)
    assert settlement.settle_training_cost(install,**params)==receipt
    public=json.dumps([preview,receipt])
    assert 'credential_binding' not in public and 'build_approval_binding' not in public
    tokens=json.loads((install/'controller/auth_tokens.json').read_text())
    assert all(v not in public for v in tokens.values()) and c._sha(tokens) not in public
    conflict={**params,'components':{**params['components'],'energy':'0.11'}}
    with pytest.raises(c.ReleaseError) as caught:settlement.settle_training_cost(install,**conflict)
    assert caught.value.code=='TRAINING_COST_SETTLEMENT_CONFLICT'
    ready=r.preview_recovery(install,release_id='fixture-b')
    assert ready['status']=='READY_FOR_EXPLICIT_APPROVAL',ready
    if crash_after_settlement:
        interrupted(install,tmp_path)
        c.recover(install)
        ready=r.preview_recovery(install,release_id='fixture-b')
        assert ready['source_branch']['selection']=='VERIFIED_INTERRUPTED_PUBLICATION'
        assert ready['status']=='READY_FOR_EXPLICIT_APPROVAL'
    result=approve(install,ready)
    with closed_database(c._runtime(install,result['activation'])/'business.sqlite') as db:
        assert json.loads(db.execute('SELECT snapshot FROM training_reservations').fetchone()[0])['cost_basis']['total_cost_status']=='UNKNOWN'
        assert db.execute('SELECT actual_wall_seconds FROM training_reservations').fetchone()==(1.25,)
        assert db.execute('SELECT COUNT(*) FROM training_attempts').fetchone()==(1,)
        audits=db.execute('SELECT detail FROM audit_events WHERE action=?',(cost.ACTION,)).fetchall()
        assert len(audits)==1
        assert json.loads(audits[0][0])['payload']['declaration']['total_cost_cny']=='0.37'
        assert db.execute('SELECT stopped FROM runtime_controls WHERE id=1').fetchone()==(1,)
    assert all(facts(Path(p))['digest']==v for p,v in before.items())


@pytest.mark.parametrize('role',['owner','viewer','researcher','evaluator'])
def test_qa_audit_api_does_not_disclose_private_settlement_binding(app,client,role):
    from apps.api import training_cost_settlement as cost
    frozen=cost.context(*training_rows())
    value=declaration_kwargs()
    value['evidence']['energy']='PRIVATE_INDEPENDENT_ACCOUNTING_STATEMENT_123456789'
    binding={'credential_binding':'PRIVATE_CONTROLLER_DIGEST_123456789',
             'build_approval_binding':'PRIVATE_APPROVAL_DIGEST_123456789',
             'source_facts_sha256':'synthetic-source'}
    receipt=cost.build_receipt(frozen,cost.declaration(**value),binding,'2099-01-01T00:00:00+00:00',0)
    detail=json.dumps(receipt)
    with closed_database(app.state.var_dir/'business.sqlite') as db:
        db.execute('INSERT INTO audit_events VALUES(?,?,?,?,?,?)',
                   ('qa-private-cost','2099-01-01T00:00:00+00:00','independent-qa',cost.ACTION,'qa-training',detail))
    response=client.get('/api/v1/audit',headers={'Authorization':'Bearer '+app.state.tokens[role]})
    assert response.status_code in (200,403)
    public=response.text
    assert 'PRIVATE_CONTROLLER_DIGEST_123456789' not in public
    assert 'PRIVATE_APPROVAL_DIGEST_123456789' not in public
    assert 'PRIVATE_INDEPENDENT_ACCOUNTING_STATEMENT_123456789' not in public
    if response.status_code==200:
        assert 'qa-private-cost' in public and '0.37' in public
    with closed_database(app.state.var_dir/'business.sqlite') as db:
        assert db.execute("SELECT detail FROM audit_events WHERE id='qa-private-cost'").fetchone()[0]==detail
