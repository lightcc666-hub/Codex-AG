"""Portable numerical verification of paused synthetic paper histories.

No runtime creation, resume, credential export or real-data admission. Uses the
existing shadow engine; verifier reconstructs economics, not the training job.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sqlite3

from .core import digest
from . import shadow_engine as engine, shadow_runtime as runtime

MAX_BYTES = 32 * 1024 * 1024
FIELDS = ('canonical_ledger', 'canonical_fills', 'valuation_checkpoints',
          'account_state', 'reconciliation', 'risk_observations', 'new_batch',
          'business_date', 'observation_state', 'actual_decision_at')


def identity():
    return digest({'runtime': runtime.identity(),
                   'bundle_module': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()})


def require(condition, code):
    if not condition:
        raise ValueError(code)


def projection(result):
    require(result['synthetic'] is True and result['live_authorized'] is False
            and result['effective_forward_days'] == 0, 'SYNTHETIC_RESULT_REQUIRED')
    require(result['reconciliation']['status'] == 'EXACT', 'EXACT_RECONCILIATION_REQUIRED')
    return {key: result[key] for key in FIELDS}


def export_bundle(var_dir, strategy_id):
    """Snapshot paused, quiescent local records using one read-only transaction."""
    path = Path(var_dir).resolve() / 'business.sqlite'
    with sqlite3.connect(path.as_uri()+'?mode=ro', uri=True) as c:
        c.row_factory = sqlite3.Row
        c.execute('BEGIN')
        strategy = runtime.strategy(c, strategy_id, hydrate=False)
        from . import shadow_segmented_result
        require(not shadow_segmented_result.enabled(strategy), 'SEGMENTED_RESULT_EXPORT_UNSUPPORTED')
        strategy = runtime.strategy(c, strategy_id)
        account = runtime.account(c, strategy['account_id'])
        require(account['content']['mode'] in ('SYNTHETIC_SHADOW', 'BACKFILL'), 'SYNTHETIC_ACCOUNT_REQUIRED')
        require(account['paused'] == 1 and account['enabled'] == 0, 'PAUSED_UNSCHEDULED_ACCOUNT_REQUIRED')
        require(not c.execute("SELECT 1 FROM shadow_daily_runs WHERE account_id=? AND status IN ('RUNNING','RETRY_AUTHORIZED')",
                              (account['id'],)).fetchone(), 'INFLIGHT_RUN_BLOCKS_EXPORT')
        history = runtime.check_history(c, account['id'])
        require(strategy['content']['code_identity'] == runtime.identity(), 'CODE_IDENTITY_CHANGED')
        require(strategy['state'] is not None, 'PAPER_STATE_REQUIRED')
        frozen, _ = runtime._frozen_state(strategy, account)
        engine._validate(frozen)
        events = [{**json.loads(row['data']), '_kind': row['kind']} for row in c.execute(
            "SELECT kind,data FROM shadow_events WHERE account_id=? AND kind IN ('DAILY_RUN_COMMITTED','GAP_RECOVERY_COMMITTED')",
            (account['id'],))]
        steps, unreplayed = [], []
        for stored in c.execute('SELECT * FROM shadow_daily_runs WHERE strategy_id=? ORDER BY trade_date', (strategy_id,)):
            commits = [event for event in events if event['run_id'] == stored['id']]
            if stored['status'] not in ('COMPLETED', 'RECONCILED_MISSING'):
                require(not commits, 'COMMITTED_DAY_STATUS_MISMATCH')
                unreplayed.append({'run_id': stored['id'], 'business_date': stored['trade_date'],
                                   'status': stored['status']})
                continue
            row = runtime._public_run(c,stored)
            result = row['result']
            require(len(commits) == 1 and commits[0]['result_sha256'] == digest(result), 'DAILY_COMMIT_BINDING_MISMATCH')
            require(result['business_date'] == stored['trade_date'], 'DAILY_DATE_MISMATCH')
            require(result['mode'] == account['content']['mode'], 'DAILY_MODE_MISMATCH')
            missing = stored['status'] == 'RECONCILED_MISSING'
            require(commits[0]['_kind'] == ('GAP_RECOVERY_COMMITTED' if missing else 'DAILY_RUN_COMMITTED')
                    and commits[0]['fence'] == stored['fence'], 'DAILY_COMMIT_OPERATION_MISMATCH')
            require((result['observation_state'] == 'MISSING_SESSION_RECONCILED_NO_DECISION') == missing, 'DAILY_OPERATION_MISMATCH')
            steps.append({'run_id': row['id'], 'business_date': stored['trade_date'],
                'operation': 'MISSING_SESSION' if missing else 'OBSERVED',
                'server_observed_at': result['server_observed_at'],
                'expected': projection(result)})
        state = strategy['state']['engine_result']
        require([step['business_date'] for step in steps] == [batch['date'] for batch in state['accepted_batches']],
                'COMMITTED_DAY_COVERAGE_MISMATCH')
        require(state['frozen_sha256'] == digest(frozen), 'FROZEN_HEAD_MISMATCH')
        require(steps and steps[-1]['expected'] == projection(state), 'PAPER_HEAD_MISMATCH')
        payload = {'schema_version': 'synthetic-paper-recovery-v1', 'code_identity': identity(),
            'strategy_id': strategy_id, 'account_id': account['id'], 'mode': account['content']['mode'],
            'event_head_sha256': history['event_head_sha256'], 'frozen': frozen,
            'accepted_rows': strategy['state']['accepted_rows'], 'steps': steps,
            'unreplayed_records': unreplayed,
            'limitations': ['SYNTHETIC_NUMERICAL_REPLAY_ONLY', 'FROZEN_MODEL_NOT_RETRAINED',
                'NO_DATABASE_RESTORE_OR_PERMISSION_RESTORE', 'NO_REAL_FORWARD_CREDIT']}
    packet = {'bundle': payload, 'bundle_sha256': digest(payload)}
    require(len((json.dumps(packet, ensure_ascii=False, indent=2)+'\n').encode()) <= MAX_BYTES, 'BUNDLE_TOO_LARGE')
    return packet


def replay_bundle(packet, *, expected_sha256):
    """Recompute each observed or missing session with an external trusted anchor."""
    require(type(packet) is dict and set(packet) == {'bundle', 'bundle_sha256'}, 'PACKET_FIELDS')
    body = packet['bundle']
    require(isinstance(expected_sha256, str) and len(expected_sha256) == 64 and
            packet['bundle_sha256'] == expected_sha256 == digest(body), 'EXTERNAL_ANCHOR_MISMATCH')
    require(len(json.dumps(body).encode()) <= MAX_BYTES, 'BUNDLE_TOO_LARGE')
    require(set(body) == {'schema_version', 'code_identity', 'strategy_id', 'account_id', 'mode',
            'event_head_sha256', 'frozen', 'accepted_rows', 'steps', 'unreplayed_records', 'limitations'}, 'BUNDLE_FIELDS')
    require(body['schema_version'] == 'synthetic-paper-recovery-v1', 'BUNDLE_VERSION')
    require(body['code_identity'] == identity(), 'CODE_IDENTITY_CHANGED')
    require(body['mode'] in ('SYNTHETIC_SHADOW', 'BACKFILL'), 'SYNTHETIC_MODE_REQUIRED')
    require(type(body['steps']) is list and 1 <= len(body['steps']) <= 60, 'STEP_BUDGET')
    require(type(body['accepted_rows']) is list and len(body['accepted_rows']) <= 20000, 'ROW_BUDGET')
    engine._validate(body['frozen'])
    require(body['account_id'] == body['frozen']['account']['id'] and
            body['strategy_id'] == 'shs_'+body['frozen']['protocol_sha256'][:24], 'BUNDLE_IDENTITY_MISMATCH')
    require(type(body['unreplayed_records']) is list and len(body['unreplayed_records']) <= 10000, 'DAILY_RECORD_BUDGET')
    identities = set()
    for record in body['steps'] + body['unreplayed_records']:
        expected_id = 'day_'+digest({'account':body['account_id'], 'strategy':body['strategy_id'],
                                     'day':record['business_date']})[:24]
        require(record['run_id'] == expected_id and expected_id not in identities, 'DAILY_IDENTITY_MISMATCH')
        identities.add(expected_id)
    for record in body['unreplayed_records']:
        require(set(record) == {'run_id', 'business_date', 'status'} and
                record['status'] not in ('RUNNING', 'COMPLETED', 'RECONCILED_MISSING'), 'UNREPLAYED_STATUS_INVALID')
    previous = None
    checked = []
    for step in body['steps']:
        require(set(step) == {'run_id', 'business_date', 'operation', 'server_observed_at', 'expected'}, 'STEP_FIELDS')
        rows = previous['accepted_rows'] if previous else []
        batches = previous['accepted_batches'] if previous else []
        if step['operation'] == 'MISSING_SESSION':
            require(previous is not None, 'INITIAL_SESSION_CANNOT_BE_MISSING')
            result = engine.recover_missing_session(body['frozen'], rows, batches,
                session_date=step['business_date'], recovered_at=step['server_observed_at'], previous=previous)
        else:
            require(step['operation'] == 'OBSERVED', 'STEP_OPERATION')
            new_rows = [row for row in body['accepted_rows'] if
                        (row['date'] <= step['business_date'] if previous is None else row['date'] == step['business_date'])]
            result = engine.advance_shadow(body['frozen'], rows, batches, new_rows=new_rows,
                session_date=step['business_date'], server_decision_at=step['server_observed_at'],
                mode=body['mode'], previous=previous)
        require(projection(result) == step['expected'], 'PAPER_NUMERICAL_REPLAY_MISMATCH')
        checked.append({'run_id': step['run_id'], 'business_date': step['business_date'],
                        'operation': step['operation'], 'reconciliation': 'EXACT'})
        previous = result
    require(previous['accepted_rows'] == body['accepted_rows'], 'ACCEPTED_ROWS_NOT_FULLY_REPLAYED')
    return {'status': 'EXACT', 'scope': 'SYNTHETIC_PAPER_NUMERICAL_HISTORY', 'verified_steps': checked,
        'canonical_ledger_sha256': digest(previous['canonical_ledger']),
        'account_state_sha256': digest(previous['account_state']),
        'unreplayed_records': body['unreplayed_records'],
        'bundle_sha256': expected_sha256, 'database_restored': False,
        'credentials_restored': False, 'resume_authorized': False,
        'effective_real_observation_days': 0, 'live_permission': False}
