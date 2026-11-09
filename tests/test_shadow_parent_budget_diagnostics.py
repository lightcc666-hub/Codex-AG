"""Numeric diagnostics and transaction boundaries, using fresh synthetic accounts."""
import json
from collections import Counter

import pytest
from fastapi import HTTPException
from apps.api import shadow_parent_chain as chain, shadow_unique_inputs as unique
from apps.api import shadow_prestate_inputs as archive, shadow_segmented_result as segments
from apps.api import shadow_inputs as inputs, shadow_runtime as runtime
from apps.api.core import database, digest
from tests.test_shadow_prestate_inputs import managed, base
from tests.test_shadow_runtime import daily


@pytest.mark.parametrize('kind', ['nodes', 'read_bytes', 'references', 'elapsed_ms'])
def test_exact_limit_then_first_excess_has_only_fixed_numeric_details(monkeypatch, kind):
    clock = [100.0]
    monkeypatch.setattr(chain.time, 'monotonic', lambda: clock[0])
    b = chain.Budget()
    limit = {'nodes':chain.MAX_NODES, 'read_bytes':chain.MAX_READ_BYTES,
             'references':chain.MAX_REFERENCES, 'elapsed_ms':chain.SECONDS*1000}[kind]
    if kind == 'nodes': b.nodes = limit
    elif kind == 'read_bytes': b.bytes = limit
    elif kind == 'references': b.references = limit
    else: clock[0] += chain.SECONDS
    b.charge()  # Equality must still pass.
    if kind == 'nodes': b.nodes += 1
    elif kind == 'read_bytes': b.bytes += 1
    elif kind == 'references': b.references += 1
    else: clock[0] += 0.001
    with pytest.raises(HTTPException) as caught: b.charge()
    value = caught.value.detail
    assert value['code'] == 'SHADOW_INPUT_PARENT_' + ('TIME_BUDGET' if kind=='elapsed_ms' else 'BUDGET')
    assert len(value['details']) == 1
    detail = value['details'][0]
    assert set(detail) == {'field', 'code', 'message'}
    assert detail['field'] == 'parent_chain.' + kind
    assert str(limit) in detail['message']
    assert detail['code'] == 'PARENT_' + ('TIME' if kind=='elapsed_ms' else kind.upper()) + '_LIMIT'


def snapshot(app, f):
    with database(app.state.var_dir) as c:
        names = ['shadow_accounts', 'shadow_strategies', 'shadow_daily_runs', 'shadow_events',
                 *[archive.DOCS, archive.BINDINGS, archive.COMMITS], segments.BLOCKS, segments.RECORDS]
        hashes = {}
        for name in names:
            rows = [tuple(r) for r in c.execute('SELECT * FROM '+name+' ORDER BY 1,2')]
            # Some archive fields are bytes; repr gives a deterministic local
            # before/after comparison, and no business values go into failures.
            hashes[name] = digest(repr(rows))
        state = c.execute('SELECT state FROM shadow_strategies WHERE id=?',(f['strategy']['id'],)).fetchone()[0]
        runs = [dict(r) for r in c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date')]
        return hashes, state, runs


@pytest.mark.parametrize('phase', ['reservation', 'load', 'publication'])
def test_api_budget_refusal_preserves_committed_state_and_explains_reservation(managed, monkeypatch, phase):
    client, app, f = managed
    assert daily(client,f,62).status_code == 200
    before, old_state, old_runs = snapshot(app,f)
    if phase == 'reservation':
        # Failure after the new row is created but before its transaction commits.
        freeze = inputs.freeze
        def reject(c,*a,**kw):
            assert c.in_transaction
            chain.Budget().charge(chain.MAX_READ_BYTES+1)
            return freeze(c,*a,**kw)
        monkeypatch.setattr(inputs,'freeze',reject)
    elif phase == 'load':
        load = inputs.load
        def reject(*a,**kw):
            with monkeypatch.context() as local:
                local.setattr(chain,'MAX_READ_BYTES',1)
                return load(*a,**kw)
        monkeypatch.setattr(inputs,'load',reject)
    else:
        store = segments.store
        def reject(c,*a,**kw):
            result = store(c,*a,**kw)  # Includes inserted result blocks/manifest.
            assert c.in_transaction
            chain.Budget().charge(chain.MAX_READ_BYTES+1)
            return result
        monkeypatch.setattr(segments,'store',reject)
    reply = daily(client,f,63)
    assert reply.status_code == 409, reply.text
    error = reply.json()['error']
    if phase == 'publication':
        # Once a real worker has been bound, the original recovery guard keeps
        # the outcome unresolved. A rolled-back publication is not permission
        # to take over or recompute this task.
        assert error['code'] == 'SHADOW_COMPUTE_OUTCOME_UNRESOLVED'
    else:
        assert error['code'] == 'SHADOW_INPUT_PARENT_BUDGET'
        assert error['details'][0]['field'] == 'parent_chain.read_bytes'
        assert error['details'][0]['code'] == 'PARENT_READ_BYTES_LIMIT'
        assert f['account']['id'] not in json.dumps(error['details'])
        assert str(app.state.var_dir) not in json.dumps(error['details'])
    after, new_state, runs = snapshot(app,f)
    assert new_state == old_state
    assert dict(runs[0]) == old_runs[0]
    for name in (segments.BLOCKS,segments.RECORDS,archive.COMMITS):
        assert after[name] == before[name]
    if phase == 'reservation':
        assert after == before and len(runs) == 1
    else:
        assert len(runs) == 2 and runs[-1]['status'] == ('RUNNING' if phase=='publication' else 'FAILED')
        assert after[archive.BINDINGS] != before[archive.BINDINGS]
        assert 'result_ref' not in json.loads(runs[-1]['content'])
        assert after['shadow_events'] != before['shadow_events']
    if phase == 'publication':
        assert daily(client,f,64).status_code == 409
        again, state, records = snapshot(app,f)
        assert state == old_state and len(records) == 2
        assert records[-1]['status'] == 'RUNNING'
        assert again[segments.RECORDS] == before[segments.RECORDS]


def test_reuse_removes_actual_load_and_returns_identical_full_call(managed,monkeypatch):
    client,app,f=managed
    for day in (62,63,64): assert daily(client,f,day).status_code==200
    original=unique.for_run;loader=segments.load
    calls=Counter()
    def load(c,s,row,**kw):
        calls[row['id']]+=1
        return loader(c,s,row,**kw)
    monkeypatch.setattr(segments,'load',load)
    with database(app.state.var_dir) as c:
        row=c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date DESC LIMIT 1').fetchone()
        s=runtime.strategy(c,f['strategy']['id'],hydrate=False)
        # Isolate the earlier public-result reuse step in its module archive.
        # The private parent handoff is separately covered by its own tests;
        # it deliberately exposes no legacy non-reuse traversal interface.
        previous=original(c,s,row,_archive=archive,_reuse_public=False)
        old_calls=calls.copy();calls.clear()
        current=original(c,s,row,_archive=archive,_reuse_public=True)
        assert current==previous
        assert sum(old_calls.values())-sum(calls.values())==2
        # Only the redundant public read for each parent was removed.
        assert old_calls[row['id']]==calls[row['id']]
        assert all(old_calls[k]-calls[k]==1 for k in calls if k!=row['id'])


def test_new_request_rechecks_old_ancestor_and_does_not_keep_public_cache(managed):
    client,app,f=managed
    first=daily(client,f,62);second=daily(client,f,63)
    assert first.status_code==second.status_code==200
    assert client.get('/api/v1/daily-runs/'+second.json()['id']).status_code==200
    with database(app.state.var_dir) as c:
        key=c.execute(f'SELECT doc_sha FROM {archive.BINDINGS} WHERE run_id=?',(first.json()['id'],)).fetchone()[0]
        c.execute(f'DROP TRIGGER {archive.DOCS}_no_update')
        c.execute(f'UPDATE {archive.DOCS} SET packed=? WHERE sha=?',(b'bad synthetic ancestor',key))
        c.execute(archive.DDL[archive.DOCS+'_no_update'])
    assert client.get('/api/v1/daily-runs/'+second.json()['id']).status_code==409
    assert daily(client,f,64).status_code==409
    with database(app.state.var_dir) as c:
        assert c.execute(f'SELECT count(*) FROM {segments.RECORDS}').fetchone()[0]==2
