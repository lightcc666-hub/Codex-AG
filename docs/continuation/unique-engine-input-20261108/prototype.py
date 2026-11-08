"""Isolated unique-input worker experiment. NOT a registered production mode.

No database, source admission, persistent parent authority, publication or retry.
The fixture's parent commitments are NOT application authorization. Existing
production V1/V2 and their full-input limits are never routed through this file.
"""
import hashlib
from datetime import date
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))
from apps.api import shadow_inputs as inputs, shadow_compute_dedup as aliases
from apps.api.core import digest

VERSION = 'ISOLATED_UNIQUE_ENGINE_INPUT_V1'
MAPPING = 'PREVIOUS_HISTORY_ARGUMENTS_V1'
AUTHORITY = 'SELF_AUTHORED_FIXTURE_NOT_APPLICATION_AUTH'
MAX_INPUT = 2 * 1024 * 1024
MAX_RESULT = 2 * 1024 * 1024
MAX_RESPONSE = MAX_RESULT + 16384
TIMEOUT = 30
CHILD_ADDRESS_SPACE = 1024 * 1024 * 1024
CHILD_CPU_SECONDS = 20
SCOPE = {'account_id', 'strategy_id', 'run_id', 'fence', 'operation'}
KEYS = {'contract', 'mapping', 'production_eligible', 'authority', 'scope', 'parent', 'input'}


def require(ok, code):
    if not ok: raise ValueError('UNIQUE_INPUT_' + code)


def encode(document):
    return inputs.encode(document)  # Entire new document, including metadata.


def validate(raw):
    require(type(raw) is bytes and 0 < len(raw) <= MAX_INPUT, 'BYTES')
    doc = inputs.decode(raw)
    require(type(doc) is dict and set(doc) == KEYS, 'FIELDS')
    require(doc['contract'] == VERSION and doc['mapping'] == MAPPING
            and doc['production_eligible'] is False and doc['authority'] == AUTHORITY, 'CONTRACT')
    scope = doc['scope']
    require(type(scope) is dict and set(scope) == SCOPE, 'SCOPE')
    require(type(scope['fence']) is int and 0 < scope['fence'] <= 2**31
            and scope['operation'] in ('advance', 'gap')
            and all(type(scope[k]) is str and 0 < len(scope[k]) <= 128 for k in ('account_id', 'strategy_id', 'run_id')), 'SCOPE')
    body = doc['input']; operation = scope['operation']
    require(type(body) is dict and set(body) == aliases.compact_keys(operation), 'BODY_FIELDS')
    require(body['frozen']['account']['id'] == scope['account_id'], 'ACCOUNT')
    require((body['mode'] if operation == 'advance' else (body['previous'] or {}).get('mode')) == 'BACKFILL', 'MODE')
    day = body['session_date']
    require(type(day) is str and len(day) == 10 and date.fromisoformat(day).isoformat() == day, 'DATE')
    previous = body['previous']; parent = doc['parent']
    if parent is None:
        require(previous is None and operation == 'advance', 'GENESIS')
        history = {k: [] for k in aliases.ALIASES}
    else:
        require(type(parent) is dict and set(parent) == aliases.chain.PARENT_KEYS and type(previous) is dict, 'PARENT')
        require(all(type(parent[k]) is str and 0 < len(parent[k]) <= 128 for k in set(parent) - {'fence'})
                and type(parent['fence']) is int and 0 < parent['fence'] <= 2**31, 'PARENT')
        require(parent['account_id'] == scope['account_id'] and parent['strategy_id'] == scope['strategy_id']
                and parent['run_id'] != scope['run_id'] and parent['operation'] in ('advance', 'gap')
                and parent['input_ref'].startswith('sui1_') and aliases.valid_sha(parent['input_ref'][5:])
                and len(parent['trade_date']) == 10 and date.fromisoformat(parent['trade_date']).isoformat() == parent['trade_date']
                and parent['trade_date'] < day, 'PARENT_SCOPE')
        require(parent['state_sha256'] == previous.get('state_sha256')
                and parent['state_sha256'] == digest({k:v for k,v in previous.items() if k != 'state_sha256'})
                and parent['result_sha256'] == digest(inputs.public_result(previous))
                and previous.get('business_date') == parent['trade_date'], 'PARENT_STATE')
        require(all(type(previous.get(k)) is list for k in aliases.ALIASES), 'HISTORY')
        history = {k:previous[k] for k in aliases.ALIASES}
    return doc, history


def compute(raw, engine=None):
    doc, history = validate(raw)
    if engine is None:
        from apps.api import shadow_engine as engine
    body = doc['input']; operation = doc['scope']['operation']
    function = engine.advance_shadow if operation == 'advance' else engine.recover_missing_session
    # Only call arguments are aliased. The full previous state remains intact;
    # the existing engine checks its state hash and every economic prefix.
    result = function(**body, **history)
    encoded = inputs.encode(result)
    require(len(encoded) <= MAX_RESULT, 'RESULT_BUDGET')
    from apps.api.shadow_admission import require_synthetic_result
    require_synthetic_result(result)
    require(result['mode'] == 'BACKFILL' and result['business_date'] == body['session_date'], 'RESULT_SCOPE')
    require(result['state_sha256'] == digest({k: v for k, v in result.items() if k != 'state_sha256'}), 'RESULT_STATE')
    return result, {'contract': VERSION, 'mapping': MAPPING, 'authority': AUTHORITY,
                    'input_sha256': hashlib.sha256(raw).hexdigest(), 'input_bytes': len(raw),
                    'scope': doc['scope'], 'parent_sha256': digest(doc['parent']),
                    'result_sha256': digest(encoded), 'result_bytes': len(encoded),
                    'production_eligible': False, 'persistent_commit': False,
                    'recovery_allowed': False, 'real_forward_days': 0}


def make(*, scope, parent, body):
    doc = {'contract': VERSION, 'mapping': MAPPING, 'production_eligible': False,
           'authority': AUTHORITY, 'scope': scope, 'parent': parent, 'input': body}
    raw = encode(doc); validate(raw); return raw


def cleanup(child):
    """Only this newly created worker; bounded reap, never a tree-exit proof."""
    failed = False
    try:
        try:
            if child.poll() is None:
                try: os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError: pass  # Exit raced the signal; still reap.
        except Exception: failed = True
        try: child.wait(timeout=3)
        except Exception: failed = True
    finally:
        for stream in (child.stdin, child.stdout, child.stderr):
            try:
                if stream is not None: stream.close()
            except Exception: failed = True
    require(not failed, 'CLEANUP_UNCONFIRMED_NO_RECEIPT')


def execute(raw):
    """Fixed trusted worker, no caller-selected executable/env/path or grants."""
    require(sys.platform == 'linux', 'UNVERIFIED_PLATFORM')
    doc, _ = validate(raw)
    env = {'OPENBLAS_NUM_THREADS': '1', 'OMP_NUM_THREADS': '1', 'PYTHONIOENCODING': 'utf-8'}
    started = time.monotonic()
    child = subprocess.Popen([sys.executable, '-I', '-B', str(Path(__file__).resolve()), '--worker'],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        cwd='/tmp', env=env, close_fds=True, start_new_session=True)
    try:
        try: output, error = child.communicate(raw + b'\n', timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            raise ValueError('UNIQUE_INPUT_WORKER_TIMEOUT_NO_RECEIPT') from None
    finally: cleanup(child)
    require(child.returncode == 0 and not error and 0 < len(output) <= MAX_RESPONSE, 'WORKER_FAILED_NO_RECEIPT')
    response = json.loads(output)
    require(set(response) == {'result', 'receipt', 'resources'} and response['receipt']['scope'] == doc['scope'], 'RESPONSE')
    receipt = response['receipt']; result = response['result']; result_raw = inputs.encode(result)
    require(receipt['contract'] == VERSION and receipt['mapping'] == MAPPING and receipt['authority'] == AUTHORITY
            and receipt['input_sha256'] == hashlib.sha256(raw).hexdigest() and receipt['input_bytes'] == len(raw)
            and receipt['parent_sha256'] == digest(doc['parent']) and receipt['result_sha256'] == digest(result_raw)
            and receipt['result_bytes'] == len(result_raw) and receipt['production_eligible'] is False
            and receipt['persistent_commit'] is False and receipt['recovery_allowed'] is False
            and receipt['real_forward_days'] == 0, 'RESPONSE')
    response['resources']['wall_seconds'] = time.monotonic() - started
    response['resources']['root_exited'] = True
    response['resources']['tree_exit_proven'] = False
    return response


def worker():
    require(sys.platform == 'linux', 'UNVERIFIED_PLATFORM')
    import resource
    # Only lower this newly created child's own resource ceilings; no system
    # policy, security settings, credentials or existing processes are changed.
    for kind, ceiling in ((resource.RLIMIT_AS, CHILD_ADDRESS_SPACE), (resource.RLIMIT_CPU, CHILD_CPU_SECONDS)):
        soft, hard = resource.getrlimit(kind)
        target = min([ceiling] + [x for x in (soft, hard) if x != resource.RLIM_INFINITY])
        resource.setrlimit(kind, (target, target))
    raw = sys.stdin.buffer.readline(MAX_INPUT + 2)
    require(raw.endswith(b'\n') and len(raw) <= MAX_INPUT + 1, 'BYTES')
    require(sys.stdin.buffer.read(1) == b'', 'TRAILING_FRAME')
    result, receipt = compute(raw[:-1])
    response = {'result': result, 'receipt': receipt,
                'resources': {'pid': os.getpid(), 'peak_rss_kib': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                              'address_space_limit': resource.getrlimit(resource.RLIMIT_AS)[0],
                              'cpu_seconds_limit': resource.getrlimit(resource.RLIMIT_CPU)[0]}}
    encoded = json.dumps(response, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    require(len(encoded) <= MAX_RESPONSE, 'RESPONSE_BUDGET')
    sys.stdout.buffer.write(encoded + b'\n'); sys.stdout.buffer.flush()


if __name__ == '__main__':
    require(sys.argv[1:] == ['--worker'], 'ARGUMENTS')
    try: worker()
    except Exception:
        # No partial success/receipt or content/path disclosure on rejection.
        sys.stderr.write('UNIQUE_INPUT_REJECTED_NO_RECEIPT\n'); sys.exit(2)
