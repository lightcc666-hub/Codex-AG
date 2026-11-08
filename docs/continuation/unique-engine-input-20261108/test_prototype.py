import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import signal
import sys
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

spec = importlib.util.spec_from_file_location('unique_input_experiment', Path(__file__).with_name('prototype.py'))
p = importlib.util.module_from_spec(spec); spec.loader.exec_module(p)
from apps.api import shadow_engine as engine, shadow_inputs as inputs
from apps.api.core import digest
from tests.test_shadow_engine import fixture

pytestmark = pytest.mark.skipif(sys.platform != 'linux', reason='isolated Linux worker experiment')


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def request(frozen, rows, day, previous=None, prior=None, operation='advance', sequence=1):
    scope = {'account_id': frozen['account']['id'], 'strategy_id': 'isolated-fixture-strategy',
             'run_id': 'isolated-session-' + str(sequence), 'fence': 1, 'operation': operation}
    body = {'frozen': frozen, 'previous': previous, 'session_date': day}
    if operation == 'advance':
        body.update(mode='BACKFILL', server_decision_at=day + 'T16:01:00+08:00',
                    new_rows=[r for r in rows if (r['date'] <= day if previous is None else r['date'] == day)])
    else: body['recovered_at'] = day + 'T16:01:00+08:00'
    parent = None if previous is None else {
        'account_id': scope['account_id'], 'strategy_id': scope['strategy_id'], 'run_id': prior['scope']['run_id'],
        'fence': prior['scope']['fence'], 'operation': prior['scope']['operation'], 'trade_date': previous['business_date'],
        'input_ref': 'sui1_' + prior['input_sha256'], 'result_sha256': digest(inputs.public_result(previous)),
        'state_sha256': previous['state_sha256']}
    return p.make(scope=scope, parent=parent, body=body)


def legacy(raw):
    doc, history = p.validate(raw)
    return {**doc['input'], **history}


def reference_payload(frozen, rows, day, previous, operation):
    # Independent old-call oracle from fixture facts, not from the new decoder.
    payload = {'frozen': frozen, 'previous': previous, 'session_date': day,
               'accepted_rows': previous['accepted_rows'] if previous else [],
               'accepted_batches': previous['accepted_batches'] if previous else []}
    if operation == 'advance':
        payload.update(mode='BACKFILL',server_decision_at=day+'T16:01:00+08:00',
                       new_rows=[r for r in rows if r['date']<=day] if previous is None else [r for r in rows if r['date']==day])
    else: payload['recovered_at'] = day+'T16:01:00+08:00'
    return payload


def test_real_worker_gap_and_complete_result_equivalence(tmp_path):
    import resource
    original_limits = [resource.getrlimit(k) for k in (resource.RLIMIT_AS, resource.RLIMIT_CPU)]
    frozen, rows = fixture(); previous = receipt = None; measurements = []
    for n, (day, op) in enumerate((('2025-01-06','advance'), ('2025-01-07','advance'), ('2025-01-08','gap'), ('2025-01-09','advance')), 1):
        raw = request(frozen, rows, day, previous, receipt, op, n)
        expected_input = reference_payload(frozen, rows, day, previous, op)
        assert canonical(legacy(raw)) == canonical(expected_input)
        golden = (engine.advance_shadow if op == 'advance' else engine.recover_missing_session)(**copy.deepcopy(expected_input))
        value = p.execute(raw)
        assert canonical(value['result']) == canonical(golden)
        assert value['resources']['pid'] != os.getpid() and value['resources']['root_exited']
        assert not value['resources']['tree_exit_proven']
        assert value['resources']['address_space_limit'] <= p.CHILD_ADDRESS_SPACE
        assert value['resources']['cpu_seconds_limit'] <= p.CHILD_CPU_SECONDS
        assert not value['receipt']['persistent_commit'] and not value['receipt']['recovery_allowed']
        previous, receipt = value['result'], value['receipt']; measurements.append({**receipt, **value['resources']})
    assert previous['reconciliation']['quantities'] == {'SH.600000': 1000}
    assert previous['reconciliation']['cash_cents'] == 0
    assert [(f['date'], f['quantity'], f['fee_cny']) for f in previous['report']['fills']] == [('2025-01-07',500,'5.00'),('2025-01-09',500,'0.00')]
    assert original_limits == [resource.getrlimit(k) for k in (resource.RLIMIT_AS, resource.RLIMIT_CPU)]
    (tmp_path/'worker-small.json').write_text(json.dumps(measurements,indent=2))


@pytest.mark.parametrize('fault', ['contract','mapping','eligible','authority','alias','scope','fence','parent','state','date','reference'])
def test_invalid_request_cannot_reach_engine(fault):
    frozen, rows = fixture(); root = request(frozen, rows, '2025-01-06')
    first, receipt = p.compute(root)
    doc = json.loads(request(frozen, rows, '2025-01-07', first, receipt, sequence=2))
    if fault in ('contract','mapping','authority'): doc[fault] = 'foreign'
    elif fault == 'eligible': doc['production_eligible'] = True
    elif fault == 'alias': doc['input']['accepted_rows'] = first['accepted_rows']
    elif fault == 'scope': doc['scope']['account_id'] = 'foreign'
    elif fault == 'fence': doc['scope']['fence'] = True
    elif fault == 'parent': doc['parent'] = None
    elif fault == 'state': doc['input']['previous']['accepted_rows'][0]['close'] = '123'
    elif fault == 'date': doc['input']['session_date'] = first['business_date']
    else: doc['parent']['input_ref'] = 'sdp2_' + 'a'*64
    reject = lambda **kw: pytest.fail('invalid request must not call engine')
    with pytest.raises((ValueError, HTTPException)):
        p.compute(canonical(doc), engine=SimpleNamespace(advance_shadow=reject, recover_missing_session=reject))


@pytest.mark.parametrize('kind',['metadata_bytes','nodes','depth','noncanonical','trailing'])
def test_entire_document_budget_precedes_compute(kind):
    frozen, rows = fixture(); doc = json.loads(request(frozen, rows, '2025-01-06'))
    if kind == 'metadata_bytes':
        doc['input']['frozen']['model']['self_authored_padding'] = ''
        base = len(canonical(doc['input']))
        doc['input']['frozen']['model']['self_authored_padding'] = 'x' * (inputs.MAX_BYTES-base-100)
        assert len(canonical(doc['input'])) < inputs.MAX_BYTES
        assert len(canonical(doc)) > inputs.MAX_BYTES
    elif kind == 'nodes': doc['input']['new_rows'] = [None] * inputs.MAX_NODES
    elif kind == 'depth':
        value = None
        for _ in range(inputs.MAX_DEPTH): value = [value]
        doc['input']['new_rows'] = value
    raw = canonical(doc)
    if kind == 'noncanonical': raw = b' ' + raw
    elif kind == 'trailing': raw += b'{}'
    with pytest.raises((ValueError, HTTPException)):
        p.compute(raw, engine=SimpleNamespace(advance_shadow=lambda **kw: pytest.fail('budget before engine')))


def test_oversize_result_has_no_success_receipt():
    frozen, rows = fixture(); raw = request(frozen, rows, '2025-01-06')
    with pytest.raises(HTTPException) as failure:
        p.compute(raw, engine=SimpleNamespace(advance_shadow=lambda **kw: {'self_authored_test_padding': 'x'*p.MAX_RESULT}))
    assert failure.value.detail['code'] == 'SHADOW_INPUT_BUDGET'


@pytest.mark.parametrize('fault',['oversize','trailing_frame'])
def test_direct_worker_rejects_bad_framing(fault):
    frozen, rows = fixture(); raw = request(frozen, rows, '2025-01-06')
    supplied = (b'x' * (p.MAX_INPUT+1) + b'\n') if fault == 'oversize' else raw+b'\n{}\n'
    env = {'OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1','PYTHONIOENCODING':'utf-8'}
    process = p.subprocess.run([sys.executable,'-I','-B',str(Path(p.__file__).resolve()),'--worker'],
        input=supplied,capture_output=True,timeout=10,cwd='/tmp',env=env,close_fds=True)
    observed = {'exit_code':process.returncode,'stdout_bytes':len(process.stdout),'stderr_bytes':len(process.stderr)}
    assert process.returncode == 2 and process.stdout == b'', observed
    assert process.stderr == b'UNIQUE_INPUT_REJECTED_NO_RECEIPT\n', observed


@pytest.mark.parametrize('fault',['timeout','termination'])
def test_actual_worker_timeout_or_termination_never_returns_receipt(monkeypatch, fault):
    frozen, rows = fixture(); raw = request(frozen, rows, '2025-01-06')
    if fault == 'timeout': monkeypatch.setattr(p, 'TIMEOUT', .001)
    else:
        original = p.subprocess.Popen
        def killed(*a,**kw):
            child = original(*a,**kw); os.kill(child.pid, signal.SIGKILL); return child
        monkeypatch.setattr(p.subprocess,'Popen',killed)
    with pytest.raises(ValueError,match='NO_RECEIPT'): p.execute(raw)


@pytest.mark.parametrize('fault',['interrupt','pipe_error','kill_race'])
def test_worker_cleanup_on_interruption_and_exit_race(monkeypatch, fault):
    frozen, rows = fixture(); raw = request(frozen, rows, '2025-01-06'); events = []
    class Child:
        pid = 123456789  # Platform substitute only; no real kill uses this PID.
        returncode = None
        stdin = SimpleNamespace(close=lambda:events.append('stdin_closed'))
        stdout = SimpleNamespace(close=lambda:events.append('stdout_closed'))
        stderr = SimpleNamespace(close=lambda:events.append('stderr_closed'))
        def poll(self): return self.returncode
        def communicate(self, *args, **kwargs):
            if fault=='interrupt': raise KeyboardInterrupt()
            if fault=='pipe_error': raise OSError('self-authored pipe error')
            raise p.subprocess.TimeoutExpired('fixed-test-worker', 1)
        def wait(self, timeout):
            assert 0 < timeout <= 3; events.append('waited'); self.returncode = -9; return -9
    child = Child(); monkeypatch.setattr(p.subprocess,'Popen',lambda *a,**k: child)
    def kill(pid, sig):
        assert pid == child.pid and sig == signal.SIGKILL; events.append('kill_requested')
        if fault=='kill_race': raise ProcessLookupError()
    monkeypatch.setattr(p.os,'killpg',kill)
    kind = KeyboardInterrupt if fault=='interrupt' else OSError if fault=='pipe_error' else ValueError
    with pytest.raises(kind): p.execute(raw)
    assert set(events) == {'kill_requested','waited','stdin_closed','stdout_closed','stderr_closed'}, events


def test_large_actual_engine_case_and_irreducible_first_input(tmp_path):
    # Reuse the previous self-authored actual API fixture, not its runtime data.
    path = p.ROOT/'docs/continuation/packed-input-scale-20261108/measure_scale.py'
    assert hashlib.sha256(path.read_bytes()).hexdigest() == 'c27e94245c0ddc1de4b3da08d50d8ccca036cee90763ff6ab5058f5df6e53d87'
    spec = importlib.util.spec_from_file_location('unique_scale_fixture', path)
    scale = importlib.util.module_from_spec(spec); spec.loader.exec_module(scale)
    out = tmp_path/'scale3'; out.mkdir(mode=0o700)
    frozen, rows, dates, _ = scale.prepare(out, scale.CASES['rotate3_h500'])
    previous = receipt = None; results = []
    for n, day in enumerate(dates[:3],1):
        raw = request(frozen, rows, day, previous, receipt, sequence=n)
        payload = reference_payload(frozen, rows, day, previous, 'advance'); old = canonical(payload)
        assert canonical(legacy(raw)) == old
        old_rejected = False
        try: inputs.encode(payload)
        except HTTPException as exc:
            assert exc.detail['code']=='SHADOW_INPUT_BUDGET'; old_rejected = True
        golden = engine.advance_shadow(**copy.deepcopy(payload))
        value = p.execute(raw)
        assert canonical(value['result']) == canonical(golden)
        assert value['result']['effective_forward_days'] == 0
        if n > 1: assert old_rejected and len(old) > inputs.MAX_BYTES and len(raw) <= inputs.MAX_BYTES
        previous, receipt = value['result'], value['receipt']
        results.append({'session':n, 'old_input_bytes':len(old), 'new_document_bytes':len(raw),
                        'old_encoder_refused':old_rejected, 'full_result_equal':True,
                        'legacy_audit_bytes_equal':True, 'legacy_input_sha256':digest(old),
                        'receipt':receipt, 'resources':value['resources']})
    out = tmp_path/'scale12'; out.mkdir(mode=0o700)
    frozen, rows, dates, _ = scale.prepare(out, scale.CASES['rotate12_h252'])
    with pytest.raises(HTTPException) as failure: request(frozen, rows, dates[0])
    assert failure.value.detail['code'] == 'SHADOW_INPUT_BUDGET'
    (tmp_path/'large-worker-results.json').write_text(json.dumps({'sessions':results,'irreducible_12_symbol_first_day':'REJECTED_BEFORE_WORKER','production_enabled':False},indent=2))
