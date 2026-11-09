"""New synthetic runtimes only: a terminal row is provisional until readback."""
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from apps.api import shadow_parent_chain as chain, shadow_prestate_inputs as archive
from apps.api import shadow_runtime as runtime, shadow_inputs as inputs
from apps.api import shadow_segmented_result as segments, shadow_packed_inputs as shared
from apps.api.core import database, digest
from tests.test_shadow_prestate_inputs import managed, base
from tests.test_shadow_runtime import daily

pytestmark = pytest.mark.skipif(sys.platform != 'linux', reason='managed Linux synthetic only')


def publication_state(c, strategy_id):
    s = runtime.strategy(c, strategy_id, hydrate=False)
    tables = (archive.BINDINGS, archive.COMMITS, segments.BLOCKS, segments.RECORDS)
    return {
        'tables': {t: digest(repr([tuple(r) for r in c.execute('SELECT * FROM '+t+' ORDER BY 1,2')])) for t in tables},
        'state': s['state'],
        'clock': c.execute('SELECT last_clock FROM shadow_accounts WHERE id=?', (s['account_id'],)).fetchone()[0],
        'commits': [tuple(r) for r in c.execute("SELECT * FROM shadow_events WHERE account_id=? AND kind IN ('DAILY_RUN_COMMITTED','GAP_RECOVERY_COMMITTED') ORDER BY seq", (s['account_id'],))],
        'capacity': shared.shared_capacity(c),
    }


@pytest.mark.parametrize('operation', ['advance', 'gap'])
@pytest.mark.parametrize('fault', ['read_budget', 'deadline', 'missing_block', 'event', 'state'])
def test_terminal_readback_failure_rolls_back_publication(managed, monkeypatch, tmp_path, operation, fault):
    client, app, f = managed
    assert daily(client, f, 62).status_code == 200
    original_link, original_save, original_event = inputs.link, runtime.save_run, runtime.event
    captured = {}

    def capture(c, s, row, *args, **kwargs):
        captured['before'] = publication_state(c, s['id'])
        captured['run'] = row['id']
        captured['lease'] = row['lease_until']
        return original_link(c, s, row, *args, **kwargs)

    def damage(c, row, data, status, **kwargs):
        value = original_save(c, row, data, status, **kwargs)
        if status not in ('COMPLETED', 'RECONCILED_MISSING'):
            return value
        assert c.in_transaction
        # An independent reader must still see only the durable reservation.
        with sqlite3.connect((app.state.var_dir/'business.sqlite').as_uri()+'?mode=ro', uri=True) as observer:
            assert observer.execute('SELECT status FROM shadow_daily_runs WHERE id=?', (row['id'],)).fetchone()[0] == 'RUNNING'
            assert observer.execute(f'SELECT count(*) FROM {archive.COMMITS} WHERE run_id=?', (row['id'],)).fetchone()[0] == 0
        if fault == 'read_budget':
            # Lower only this test's terminal-phase limit; production is unchanged.
            injection.setattr(chain, 'MAX_READ_BYTES', 1)
        elif fault == 'deadline':
            init = chain.Budget.__init__
            def expired(b):
                init(b); b.started -= chain.SECONDS + 1
            injection.setattr(chain.Budget, '__init__', expired)
        elif fault == 'missing_block':
            m = inputs.decode(c.execute(f'SELECT manifest FROM {segments.RECORDS} WHERE run_id=?', (row['id'],)).fetchone()[0])
            c.execute(f'DROP TRIGGER {segments.BLOCKS}_no_delete')
            c.execute(f'DELETE FROM {segments.BLOCKS} WHERE account=? AND sha=?', (row['account_id'], m['chunks'][0]['sha256']))
            c.execute(segments.DDL[segments.BLOCKS+'_no_delete'])
        elif fault == 'event':
            assert captured.get('bad_event_appended')
        else:
            c.execute('UPDATE shadow_strategies SET state=NULL WHERE id=?', (row['strategy_id'],))
        captured['injected'] = True
        return value

    def wrong_event(c, account, kind, data):
        if fault == 'event' and kind in ('DAILY_RUN_COMMITTED', 'GAP_RECOVERY_COMMITTED'):
            # Append a correctly hashed event with a wrong result binding.
            # Do not disable the event table's append-only protections.
            data = {**data, 'result_sha256': '0'*64}
            captured['bad_event_appended'] = True
        return original_event(c, account, kind, data)

    with monkeypatch.context() as injection:
        injection.setattr(inputs, 'link', capture)
        injection.setattr(runtime, 'save_run', damage)
        injection.setattr(runtime, 'event', wrong_event)
        reply = daily(client, f, 63 if operation == 'advance' else 64)
        assert captured.get('injected')
        assert reply.status_code == 409, reply.text
        assert reply.json()['error']['code'] == 'SHADOW_COMPUTE_OUTCOME_UNRESOLVED'
    with database(app.state.var_dir) as c:
        assert publication_state(c, f['strategy']['id']) == captured['before']
        row = c.execute('SELECT * FROM shadow_daily_runs WHERE id=?', (captured['run'],)).fetchone()
        data = json.loads(row['content'])
        assert row['status'] == 'RUNNING' and row['fence'] == 1 and row['lease_until'] == captured['lease']
        assert 'result_ref' not in data and 'result' not in data
        assert c.execute(f'SELECT count(*) FROM {archive.BINDINGS}').fetchone()[0] == 2
        assert c.execute(f'SELECT count(*) FROM {archive.COMMITS}').fetchone()[0] == 1
        assert runtime.check_history(c, f['account']['id'])['status'] == 'VERIFIED'
    # The known reservation remains unresolved, not automatically rerun.
    repeat = daily(client, f, 63 if operation == 'advance' else 64)
    assert repeat.status_code in (200, 409)
    if repeat.status_code == 200:
        assert repeat.json()['status'] == 'RUNNING'
    assert client.get('/api/v1/shadow-runs/'+captured['run']+'/recovery-preview').status_code == 409
    with database(app.state.var_dir) as c:
        assert publication_state(c, f['strategy']['id']) == captured['before']
    (tmp_path/'publication-rollback.json').write_text(json.dumps({'operation': operation, 'fault': fault, 'publication_rolled_back': True, 'reservation_retained': True, 'real_days': 0}))


def test_process_death_after_terminal_row_before_readback(managed, monkeypatch, tmp_path):
    from tests import test_shadow_segmented_result as old
    run = subprocess.run
    def adapt(argv, *args, **kwargs):
        argv = list(argv)
        if '-c' in argv:
            i = argv.index('-c') + 1
            argv[i] = argv[i].replace('shadow_unique_packed as packed', 'shadow_prestate_inputs as packed')
            old_hook = "   store=segments.store\n   def fail(*a,**kw):\n    store(*a,**kw);os._exit(81)\n   segments.store=fail"
            new_hook = "   save=runtime.save_run\n   def fail(*a,**kw):\n    value=save(*a,**kw)\n    if a[3] in ('COMPLETED','RECONCILED_MISSING'):os._exit(81)\n    return value\n   runtime.save_run=fail"
            if 'os._exit(81)' in argv[i]:
                assert argv[i].count(old_hook) == 1
                argv[i] = argv[i].replace(old_hook, new_hook)
                assert new_hook in argv[i] and old_hook not in argv[i]
        return run(argv, *args, **kwargs)
    monkeypatch.setattr(subprocess, 'run', adapt)
    old.test_process_exit_atomicity_and_new_process_read_or_refusal(managed, tmp_path, 'after_store')


def test_older_contracts_do_not_enter_reference_readback(monkeypatch):
    monkeypatch.setattr(runtime, 'check_history', lambda *a: pytest.fail('old contract changed'))
    for contract in ('OFF', 'FROZEN_V1', 'FROZEN_PACKED_V2', 'FROZEN_UNIQUE_V1', 'FROZEN_UNIQUE_PACKED_V1'):
        runtime.verify_publication_readback(None, {'content': {'config': {'input_capture': contract}}})
