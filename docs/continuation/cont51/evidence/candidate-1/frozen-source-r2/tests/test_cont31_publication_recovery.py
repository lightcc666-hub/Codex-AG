"""Synthetic actual-controller failure boundaries; no provider or trading evidence."""
import json
import sqlite3

import pytest

from scripts import application_releases as c, release_recovery as r
from scripts.release_recovery_facts import facts
from tests.test_cont30_recovery import rolled_install, args


def interrupted_install(tmp_path, monkeypatch):
    install, rolled, original = rolled_install(tmp_path)
    preview = r.preview_recovery(install, release_id='fixture-b')
    event = c._event
    def fail(root, operation_id, state, **details):
        if operation_id == 'approve-recovery' and state == 'POINTER_COMMITTED':
            raise OSError('injected disk failure after pointer before success receipt')
        return event(root, operation_id, state, **details)
    with monkeypatch.context() as patch:
        patch.setattr(c, '_event', fail)
        with pytest.raises(OSError):
            r.approve_recovery(install, **args(preview))
    return install, rolled, original


def test_closed_failure_can_be_reviewed_and_reapproved_without_rewriting_history(tmp_path, monkeypatch):
    install, rolled, original = interrupted_install(tmp_path, monkeypatch)
    interrupted = c._active(install)
    old_receipt = (install/'operations/approve-recovery/result.json').read_bytes()
    runtime = c._runtime(install, interrupted)
    before = facts(runtime)['digest']
    preview = r.preview_recovery(install, release_id='fixture-b')
    assert preview['status'] == 'READY_FOR_EXPLICIT_APPROVAL'
    assert preview['source_branch']['selection'] == 'VERIFIED_INTERRUPTED_PUBLICATION'
    approval = {**args(preview), 'operation_id': 'retry-approved', 'idempotency_key': 'retry-approved'}
    result = r.approve_recovery(install, **approval)
    assert result['state'] == 'ACTIVE_RESEARCH'
    assert result['activation']['generation'] == interrupted['generation'] + 1
    assert r.approve_recovery(install, **approval) == result
    assert (install/'operations/approve-recovery/result.json').read_bytes() == old_receipt
    assert facts(runtime)['digest'] == before
    target = c._runtime(install, result['activation'])
    with sqlite3.connect(target/'business.sqlite') as db:
        assert db.execute('SELECT stopped FROM runtime_controls WHERE id=1').fetchone() == (1,)
        assert db.execute("SELECT COUNT(*) FROM audit_events WHERE action='RELEASE_RECOVERY_KEEP_STOPPED'").fetchone() == (2,)
    assert not (target/'processes.json').exists()
    assert original.is_dir()


@pytest.mark.parametrize('tamper', ['runtime', 'credentials', 'original', 'proof_missing', 'binding'])
def test_interrupted_publication_fails_closed_on_changed_evidence(tmp_path, monkeypatch, tamper):
    install, rolled, original = interrupted_install(tmp_path, monkeypatch)
    activation = c._active(install)
    runtime = c._runtime(install, activation)
    if tamper in ('runtime', 'original'):
        path = runtime if tamper == 'runtime' else original
        with sqlite3.connect(path/'business.sqlite') as db:
            db.execute("UPDATE runtime_controls SET reason='unexplained change' WHERE id=1")
        db.close()
    elif tamper == 'credentials':
        path = install/'controller/auth_tokens.json'
        payload = json.loads(path.read_text()); payload['owner'] += '-changed'
        path.write_text(json.dumps(payload))
    elif tamper == 'binding':
        path = runtime/'.application-binding.json'
        payload = json.loads(path.read_text()); payload['fencing_epoch'] += 1
        path.write_text(json.dumps(payload))
    else:
        path = install/'activations/approve-recovery.json'
        payload = json.loads(path.read_text()); payload['recovery'].pop('publication_proof')
        path.write_text(json.dumps(payload))
    with pytest.raises(c.ReleaseError) as exc:
        r.preview_recovery(install, release_id='fixture-b')
    assert exc.value.code in ('RECOVERY_BRANCH_CHANGED', 'RECOVERY_STALE_PREVIEW',
                              'RECOVERY_PUBLICATION_UNPROVEN', 'RECOVERY_INVALID_SNAPSHOT')
    assert c._active(install) == activation
    assert json.loads((install/'operations/approve-recovery/result.json').read_text())['state'] == 'RECOVERY_REQUIRED'


def test_repeated_publication_interruptions_keep_transitive_source_proofs(tmp_path, monkeypatch):
    install, rolled, original = interrupted_install(tmp_path, monkeypatch)
    preview = r.preview_recovery(install, release_id='fixture-b')
    event = c._event
    def fail(root, operation_id, state, **details):
        if operation_id == 'second-publication' and state == 'POINTER_COMMITTED':
            raise OSError('second publication interruption')
        return event(root, operation_id, state, **details)
    with monkeypatch.context() as patch:
        patch.setattr(c, '_event', fail)
        with pytest.raises(OSError):
            r.approve_recovery(install, **{**args(preview), 'operation_id': 'second-publication', 'idempotency_key': 'second-publication'})
    final_preview = r.preview_recovery(install, release_id='fixture-b')
    assert final_preview['status'] == 'READY_FOR_EXPLICIT_APPROVAL'
    # A subsequent interruption cannot forget the original pre-recovery branch.
    with sqlite3.connect(original/'business.sqlite') as db:
        db.execute("UPDATE runtime_controls SET reason='ancestral unexplained change' WHERE id=1")
    db.close()
    with pytest.raises(c.ReleaseError) as exc:
        r.preview_recovery(install, release_id='fixture-b')
    assert exc.value.code == 'RECOVERY_BRANCH_CHANGED'
