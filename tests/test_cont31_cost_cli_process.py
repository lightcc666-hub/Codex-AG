"""Real CLI and abrupt death with declared synthetic cost; no actual bill claims."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

from scripts import application_releases as c, release_recovery as recovery
from scripts.release_recovery_facts import facts, blockers
from tests.test_cont30_process_recovery import cli, ROOT
from tests.test_cont30_recovery import rolled_install, args
from tests.test_cont31_independent import seed_completed_training, declaration_kwargs


def test_cost_cli_then_abrupt_publication_recovery_retains_exact_cost_and_stop(tmp_path):
    install, rolled, original = rolled_install(tmp_path, seed_completed_training)
    retained = Path(rolled['retained_branch']['restored_copy'])
    before = {str(p): facts(p)['digest'] for p in (original, retained)}
    preview = cli(install, 'training-cost-preview', '--release-id', 'fixture-b', '--job-id', 'qa-training')
    declaration = declaration_kwargs()
    document = tmp_path / 'synthetic-cost.json'
    document.write_text(json.dumps({key: declaration[key] for key in ('components', 'evidence')}))
    arguments = ['settle-training-cost', '--preview-id', preview['preview_id'], '--preview-sha256', preview['preview_sha256'],
                 '--request-json', str(document), '--actor', declaration['actor'], '--reason', declaration['reason'],
                 '--confirmation', declaration['confirmation']]
    receipt = cli(install, *arguments)
    assert receipt['total_cost_cny'] == '0.37' and receipt['total_cost_status'] == 'KNOWN_DECLARED'
    assert receipt['provider_invoice_verified'] is False and cli(install, *arguments) == receipt
    public = json.dumps([preview, receipt])
    tokens = c._tokens(install)
    assert 'credential_binding' not in public and c._sha(tokens) not in public
    assert all(value not in public for value in tokens.values())
    plan = recovery.preview_recovery(install, release_id='fixture-b')
    assert plan['status'] == 'READY_FOR_EXPLICIT_APPROVAL'
    assert plan['planned_effects']['training_cost_declarations'][0]['total_cost_cny'] == '0.37'
    approval = tmp_path / 'approval.json'; approval.write_text(json.dumps(args(plan)))
    script = '''import json,os,sys
from scripts import application_releases as c, release_recovery as r
event=c._event
def crash(root,operation_id,state,**details):
    result=event(root,operation_id,state,**details)
    if operation_id=='approve-recovery' and state=='POINTER_COMMITTED':os._exit(73)
    return result
c._event=crash
r.approve_recovery(sys.argv[1],**json.load(open(sys.argv[2])))
'''
    child = subprocess.run([sys.executable, '-c', script, str(install), str(approval)], cwd=ROOT,
                           env={**os.environ, 'PYTHONPATH': str(ROOT)}, capture_output=True, timeout=90)
    assert child.returncode == 73, child.stderr.decode()
    assert not (install / 'operations/approve-recovery/result.json').exists()
    assert cli(install, 'recover')['state'] == 'RECOVERY_REQUIRED'
    original_failure = (install / 'operations/approve-recovery/result.json').read_bytes()
    ready = cli(install, 'recovery-preview', '--release-id', 'fixture-b')
    approved = cli(install, 'approve-recovery', '--preview-id', ready['preview_id'], '--preview-sha256', ready['preview_sha256'],
                   '--expected-generation', str(ready['expected_generation']), '--operation-id', 'final-approval',
                   '--idempotency-key', 'final-approval', '--actor', 'fixture-owner', '--reason', 'Synthetic crash recovery and known declared cost',
                   '--confirmation', recovery.CONFIRMATION)
    assert approved['state'] == 'ACTIVE_RESEARCH'
    target = c._runtime(install, approved['activation'])
    assert blockers(target) == []
    with sqlite3.connect(target / 'business.sqlite') as db:
        rows = db.execute("SELECT detail FROM audit_events WHERE action='TRAINING_COST_SETTLED'").fetchall()
        assert len(rows) == 1 and json.loads(rows[0][0])['payload']['declaration']['total_cost_cny'] == '0.37'
        assert db.execute('SELECT stopped FROM runtime_controls WHERE id=1').fetchone() == (1,)
        assert json.loads(db.execute('SELECT snapshot FROM training_reservations').fetchone()[0])['cost_basis']['total_cost_status'] == 'UNKNOWN'
    assert (install / 'operations/approve-recovery/result.json').read_bytes() == original_failure
    assert all(facts(Path(path))['digest'] == digest for path, digest in before.items())
    assert not (target / 'processes.json').exists()
