"""Transaction-local parent handoff against one fresh three-day managed chain.

Only self-authored synthetic data and actual managed Linux workers. Damage is
confined to this module's new fixture and rolled back before another case runs.
"""
from collections import Counter
from contextlib import contextmanager
import copy
import json
import sys

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from apps.api import shadow_parent_chain as chain
from apps.api import shadow_prestate_inputs as archive
from apps.api import shadow_prestate_compute as prestate
from apps.api import shadow_segmented_result as segments
from apps.api import shadow_unique_inputs as unique
from apps.api import shadow_inputs as inputs, shadow_runtime as runtime
from apps.api.core import database, digest
from apps.api.main import create_app
from apps.api.workbench_writer import RuntimeWriter
from tests.test_shadow_runtime import prepare_shadow, daily
from tests.test_portfolio_research import ok


pytestmark = pytest.mark.skipif(sys.platform != 'linux', reason='managed Linux synthetic handoff only')


@pytest.fixture(scope='module')
def completed_case(tmp_path_factory):
    root = tmp_path_factory.mktemp('parent-handoff-managed') / 'runtime'
    # One real setup, not ten repetitions of training and child processes.
    with pytest.MonkeyPatch.context() as patch:
        with RuntimeWriter(root):
            app = create_app(root)
            with TestClient(app) as client:
                client.headers['Authorization'] = 'Bearer ' + app.state.tokens['owner']
                f = prepare_shadow(client, app, patch)
                f['config'].update(compute_mode=prestate.MODE, compute_transport='JSON_V1',
                    input_capture=archive.CONTRACT, result_storage=segments.CONTRACT,
                    input_lineage='OFF', packed_archive_check='OFF', result_archive_check='OFF')
                f['strategy'] = ok(client, '/shadow-strategies', f['config'])
                ok(client, '/shadow-observations', {'strategy_version': f['strategy']['id'],
                                                   'snapshot_id': f['data']['id']})
                for day in (62, 63, 64):
                    reply = daily(client, f, day)
                    assert reply.status_code == 200, reply.text
                yield client, app, f


@contextmanager
def stored(case):
    _, app, f = case
    with database(app.state.var_dir) as c:
        s = runtime.strategy(c, f['strategy']['id'], hydrate=False)
        rows = c.execute('SELECT * FROM shadow_daily_runs WHERE strategy_id=? ORDER BY trade_date',
                         (s['id'],)).fetchall()
        assert len(rows) == 3 and all(r['status'] == 'COMPLETED' for r in rows)
        yield c, s, rows


@contextmanager
def rollback_damage(c):
    c.execute('SAVEPOINT self_authored_handoff_damage')
    try:
        yield
    finally:
        c.execute('ROLLBACK TO self_authored_handoff_damage')
        c.execute('RELEASE self_authored_handoff_damage')


def public_case(c, s, row):
    return json.loads(row['content']), inputs.public_result(segments.load(c, s, row))


def fingerprint(c):
    tables = ('shadow_accounts', 'shadow_strategies', 'shadow_daily_runs', 'shadow_events',
              archive.DOCS, archive.BINDINGS, archive.COMMITS, segments.BLOCKS, segments.RECORDS)
    return {table: digest(repr([tuple(r) for r in c.execute('SELECT * FROM ' + table + ' ORDER BY 1,2')]))
            for table in tables}


def encoded_call(value):
    # for_run returns a Python pair, while the bounded encoder only accepts
    # JSON types. Compare both complete documents under their own bounds.
    payload, envelope = value
    return inputs.encode(payload), inputs.encode(envelope)


def test_three_day_handoff_matches_old_call_and_loads_each_result_once(completed_case, monkeypatch):
    counts = Counter()
    original = segments.load
    def load(c, s, row, **kw):
        counts[row['id']] += 1
        return original(c, s, row, **kw)
    monkeypatch.setattr(segments, 'load', load)
    with stored(completed_case) as (c, s, rows):
        before = fingerprint(c)
        # Use the supported module archive for the previous traversal; the
        # private handoff facade intentionally exposes no legacy _node path.
        old = unique.for_run(c, s, rows[-1], _archive=archive, _reuse_public=True)
        old_counts = counts.copy()
        counts.clear()
        current = archive.for_run(c, s, rows[-1])
        assert encoded_call(current) == encoded_call(old)
        assert counts == Counter({r['id']: 1 for r in rows})
        assert old_counts == Counter({rows[0]['id']: 2, rows[1]['id']: 2, rows[2]['id']: 1})
        assert fingerprint(c) == before


def test_handoff_owns_immutable_projection_and_is_consumed_once(completed_case, monkeypatch):
    with stored(completed_case) as (c, s, rows):
        row = rows[0]
        data, public = public_case(c, s, row)
        expected = segments.encode(public)
        budget = chain.Budget()
        handoff = archive._ParentHandoff(c, s, budget)
        try:
            handoff.remember(c, s, row, public, budget)
            identity, raw = handoff.pending[row['id']]
            assert type(raw) is bytes and raw == expected
            assert identity == unique._history_identity(row)
            public['evaluation'] = {'self_authored_mutation': True}
            first = handoff._public(c, row, data, budget=budget)
            assert segments.encode(first) == expected and not handoff.pending
            first['evaluation'] = {'another_local_mutation': True}
            loads = []
            original = segments.load
            def load(*a, **kw):
                loads.append(True)
                return original(*a, **kw)
            monkeypatch.setattr(segments, 'load', load)
            assert segments.encode(handoff._public(c, row, data, budget=budget)) == expected
            assert loads == [True]  # Consumed projections cannot act as a cache.
        finally:
            handoff.close()
        assert handoff.closed and handoff.pending == {}


def test_private_handoff_rejects_foreign_context_strategy_and_overfill(completed_case):
    with stored(completed_case) as (c, s, rows):
        budget = chain.Budget()
        handoff = archive._ParentHandoff(c, s, budget)
        try:
            for connection, supplied_budget in ((object(), budget), (c, chain.Budget())):
                with pytest.raises(HTTPException, match='HANDOFF_CONTEXT'):
                    handoff.check(connection, supplied_budget)
            _, public = public_case(c, s, rows[0])
            with pytest.raises(HTTPException, match='HANDOFF_SCOPE'):
                handoff.remember(c, {**s, 'sha': '0' * 64}, rows[0], public, budget)
            handoff.remember(c, s, rows[0], public, budget)
            with pytest.raises(HTTPException, match='HANDOFF_SCOPE'):
                handoff.remember(c, s, rows[0], public, budget)
            _, second = public_case(c, s, rows[1])
            handoff.remember(c, s, rows[1], second, budget)
            _, third = public_case(c, s, rows[2])
            with pytest.raises(HTTPException, match='HANDOFF_SCOPE'):
                handoff.remember(c, s, rows[2], third, budget)
        finally:
            handoff.close()
        with pytest.raises(HTTPException, match='HANDOFF_CONTEXT'):
            handoff.check(c, budget)


def test_actual_traversal_refuses_writes_or_schema_change_after_first_remember(completed_case, monkeypatch):
    original = archive._ParentHandoff.remember
    with stored(completed_case) as (c, s, rows):
        before = fingerprint(c)
        for fault in ('noop_write', 'fence', 'content', 'source_observation', 'receipt', 'schema'):
            with rollback_damage(c):
                seen = []
                def remember(self, connection, strategy, row, public, budget):
                    original(self, connection, strategy, row, public, budget)
                    if seen:
                        return
                    seen.append(row['id'])
                    if fault == 'noop_write':
                        connection.execute('UPDATE shadow_daily_runs SET fence=fence WHERE id=?', (row['id'],))
                    elif fault == 'fence':
                        connection.execute('UPDATE shadow_daily_runs SET fence=fence+1 WHERE id=?', (row['id'],))
                    elif fault == 'content':
                        connection.execute('UPDATE shadow_daily_runs SET content=? WHERE id=?', ('{}', row['id']))
                    elif fault == 'source_observation':
                        connection.execute('UPDATE shadow_observations SET received_at=? WHERE strategy_id=?',
                                           ('2000-01-01T00:00:00+00:00', s['id']))
                    elif fault == 'receipt':
                        connection.execute('DROP TRIGGER ' + archive.COMMITS + '_no_update')
                        connection.execute('UPDATE ' + archive.COMMITS + ' SET content=? WHERE run_id=?',
                                           (b'self-authored invalid receipt', row['id']))
                        connection.execute(archive.DDL[archive.COMMITS + '_no_update'])
                    else:
                        connection.execute('CREATE TABLE self_authored_handoff_schema_probe(x INTEGER)')
                with monkeypatch.context() as patch:
                    patch.setattr(archive._ParentHandoff, 'remember', remember)
                    with pytest.raises(HTTPException, match='HANDOFF_CONTEXT'):
                        archive.for_run(c, s, rows[-1])
                assert seen
            assert fingerprint(c) == before


def test_hit_rechecks_row_identity_public_digest_and_commit(completed_case):
    with stored(completed_case) as (c, s, rows):
        row = rows[0]
        data, public = public_case(c, s, row)
        for field in ('account_id', 'strategy_id', 'fence', 'trade_date', 'status', 'content',
                      'decision_input_ref', 'public_sha256'):
            budget = chain.Budget()
            handoff = archive._ParentHandoff(c, s, budget)
            try:
                handoff.remember(c, s, row, public, budget)
                supplied_row, supplied_data = dict(row), copy.deepcopy(data)
                if field == 'fence': supplied_row[field] += 1
                elif field in ('decision_input_ref', 'public_sha256'):
                    if field == 'decision_input_ref': supplied_data[field] = 'self-authored-wrong-ref'
                    else: supplied_data['result_ref'][field] = '0' * 64
                else: supplied_row[field] = 'self-authored-wrong-value'
                with pytest.raises(HTTPException):
                    handoff._public(c, supplied_row, supplied_data, budget=budget)
            finally:
                handoff.close()


def test_new_call_new_transaction_rechecks_ancestor_and_receipt(completed_case):
    with stored(completed_case) as (c, s, rows):
        expected = encoded_call(archive.for_run(c, s, rows[-1]))
    for fault in ('archive', 'receipt'):
        with stored(completed_case) as (c, s, rows):
            with rollback_damage(c):
                if fault == 'archive':
                    key = c.execute('SELECT doc_sha FROM ' + archive.BINDINGS + ' WHERE run_id=?',
                                    (rows[0]['id'],)).fetchone()[0]
                    c.execute('DROP TRIGGER ' + archive.DOCS + '_no_update')
                    c.execute('UPDATE ' + archive.DOCS + ' SET packed=? WHERE sha=?',
                              (b'self-authored broken ancestor', key))
                    c.execute(archive.DDL[archive.DOCS + '_no_update'])
                else:
                    c.execute('DROP TRIGGER ' + archive.COMMITS + '_no_update')
                    c.execute('UPDATE ' + archive.COMMITS + ' SET content=? WHERE run_id=?',
                              (b'self-authored broken receipt', rows[0]['id']))
                    c.execute(archive.DDL[archive.COMMITS + '_no_update'])
                with pytest.raises(HTTPException):
                    archive.for_run(c, s, rows[-1])
            assert encoded_call(archive.for_run(c, s, rows[-1])) == expected


def test_success_failure_and_nested_traversals_clear_private_handoffs(completed_case, monkeypatch):
    made = []
    initialize = archive._ParentHandoff.__init__
    def init(self, *a):
        initialize(self, *a)
        made.append(self)
    monkeypatch.setattr(archive._ParentHandoff, '__init__', init)
    with stored(completed_case) as (c, s, rows):
        before = fingerprint(c)
        expected = encoded_call(archive.for_run(c, s, rows[-1]))
        assert made[-1].closed and not made[-1].pending
        original = archive._ParentHandoff.remember
        nested = []
        def remember(self, *a):
            original(self, *a)
            if not nested:
                nested.append(True)
                assert encoded_call(archive.for_run(c, s, rows[-1])) == expected
        with monkeypatch.context() as patch:
            patch.setattr(archive._ParentHandoff, 'remember', remember)
            assert encoded_call(archive.for_run(c, s, rows[-1])) == expected
        assert nested and len({id(h) for h in made}) == len(made)
        checker = unique._check_public
        def reject(*a, **kw):
            raise HTTPException(409, {'code': 'SELF_AUTHORED_AFTER_PARENT_CAPTURE'})
        with monkeypatch.context() as patch:
            patch.setattr(unique, '_check_public', reject)
            with pytest.raises(HTTPException, match='SELF_AUTHORED_AFTER_PARENT_CAPTURE'):
                archive.for_run(c, s, rows[-1])
        assert all(h.closed and not h.pending for h in made)
        assert encoded_call(archive.for_run(c, s, rows[-1])) == expected
        assert unique._check_public is checker and fingerprint(c) == before


def test_handoff_hit_preserves_budget_boundaries_and_deadline(completed_case, monkeypatch):
    with stored(completed_case) as (c, s, rows):
        data, public = public_case(c, s, rows[0])
        raw = segments.encode(public)
        for fault in ('exact_bytes', 'bytes', 'nodes', 'references', 'deadline'):
            budget = chain.Budget()
            handoff = archive._ParentHandoff(c, s, budget)
            try:
                handoff.remember(c, s, rows[0], public, budget)
                assert budget.bytes == len(raw)  # Capture serialization is charged too.
                if fault in ('exact_bytes', 'bytes'):
                    budget.bytes = chain.MAX_READ_BYTES - len(raw) + (fault == 'bytes')
                elif fault == 'nodes': budget.nodes = chain.MAX_NODES + 1
                elif fault == 'references': budget.references = chain.MAX_REFERENCES + 1
                with monkeypatch.context() as patch:
                    patch.setattr(segments, 'load', lambda *a, **kw: pytest.fail('handoff hit unexpectedly reloaded'))
                    if fault == 'deadline':
                        patch.setattr(chain.time, 'monotonic', lambda: budget.started + chain.SECONDS + 1)
                    if fault == 'exact_bytes':
                        assert segments.encode(handoff._public(c, rows[0], data, budget=budget)) == raw
                        assert budget.bytes == chain.MAX_READ_BYTES
                    else:
                        with pytest.raises(HTTPException) as caught:
                            handoff._public(c, rows[0], data, budget=budget)
                        expected = 'SHADOW_INPUT_PARENT_TIME_BUDGET' if fault == 'deadline' else 'SHADOW_INPUT_PARENT_BUDGET'
                        assert caught.value.detail['code'] == expected
            finally:
                handoff.close()


def test_source_admission_is_fresh_after_success_and_all_parent_hits(completed_case, monkeypatch):
    from apps.api import shadow_admission as admission
    from apps.api.data import get_dataset_manifest
    client, app, f = completed_case
    calls = []
    admit = admission.admit_snapshots
    def fresh(var, identifiers):
        calls.append(tuple(identifiers))
        return admit(var, identifiers)
    monkeypatch.setattr(admission, 'admit_snapshots', fresh)
    with stored(completed_case) as (c, s, rows):
        archive.for_run(c, s, rows[-1], admission_var=app.state.var_dir)
        assert f['data']['id'] in calls[-1] and s['content']['training_dataset_id'] in calls[-1]
    metadata = get_dataset_manifest(app.state.var_dir, f['data']['id'])
    revoked = None
    try:
        revoked = ok(client, '/data/snapshots/' + f['data']['id'] + '/withdraw', {
            'expected_sha256': metadata['sha256'], 'expected_event_id': None,
            'reason': 'self-authored handoff source revocation'})
        with stored(completed_case) as (c, s, rows):
            with pytest.raises(HTTPException) as caught:
                archive.for_run(c, s, rows[-1], admission_var=app.state.var_dir)
            assert caught.value.detail['code'] == 'DATASET_REVOKED'
        assert len(calls) == 2
    finally:
        if revoked is not None:
            ok(client, '/data/snapshots/' + f['data']['id'] + '/restore', {
                'expected_sha256': metadata['sha256'], 'expected_event_id': revoked['id'],
                'reason': 'restore only this fresh synthetic fixture after negative check'})


def test_legacy_inline_mode_does_not_construct_parent_handoff(completed_case, monkeypatch):
    client, _, f = completed_case
    account = ok(client, '/shadow-accounts', {'name': 'independent legacy handoff control',
                                            'mode': 'BACKFILL', 'initial_cash': '100000'})
    config = copy.deepcopy(f['config'])
    config.update(account_id=account['id'], name='legacy handoff control', compute_mode='IN_PROCESS',
                  compute_transport='JSON_V1', input_capture='NONE', result_storage='INLINE_V1')
    def forbidden(*a):
        pytest.fail('legacy inline path attempted prestate handoff')
    monkeypatch.setattr(archive._ParentHandoff, '__init__', forbidden)
    strategy = ok(client, '/shadow-strategies', config)
    ok(client, '/shadow-observations', {'strategy_version': strategy['id'], 'snapshot_id': f['data']['id']})
    reply = daily(client, {**f, 'account': account, 'strategy': strategy}, 62)
    assert reply.status_code == 200, reply.text
    value = reply.json()
    assert value['synthetic'] is True and value['real_forward_verified'] is False
    assert value['result']['effective_forward_days'] == 0 and 'result_ref' not in value
