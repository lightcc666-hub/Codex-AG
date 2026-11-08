"""New synthetic API preparation, then bounded full/projection engine comparisons.

Does not open the old scene. No managed daily submission or recovery authority.
Requires task resource monitor and fresh private /tmp output.
"""
import argparse
import copy
from datetime import datetime, timedelta
import importlib.util
import json
from pathlib import Path
import time

HERE = Path(__file__).resolve().parent
def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec); spec.loader.exec_module(value); return value
p = module('prototype', HERE/'prototype.py')
scale = module('measure_scale', HERE.parent/'packed-input-scale-20261108/measure_scale.py')
from fastapi import HTTPException


def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(); out = args.output.absolute()
    assert not out.exists() and out.parent.resolve().is_relative_to('/tmp')
    out.mkdir(mode=0o700); started = time.monotonic()
    frozen, rows, days, strategy = scale.prepare(out, (3, 500, True))
    source_sha = p.digest(rows); previous = None; prior_scope = None; originals = {}; states = []; stop = None
    audit_dir = out/'original-audits'; audit_dir.mkdir(mode=0o700)
    audit_bytes = 0; max_evidence_bytes = 96*1024*1024
    code_sources = {name:p.sha((HERE/name).read_bytes()) for name in ('prototype.py','measure_fresh.py')}
    (out/'initial.json').write_text(json.dumps({'case':'SELF_AUTHORED_3_SYMBOLS_500_HISTORY',
        'preparation':'ACTUAL_API_NEW_SYNTHETIC_MODEL_ACCOUNT_POLICY', 'strategy_id':strategy,
        'daily_mode':'PURE_ENGINE_ORACLE_AND_ISOLATED_PROJECTION', 'new_managed_daily_runs':0,
        'source_sha256':source_sha, 'rows':len(rows), 'sessions':len(days), 'code_sources':code_sources,
        'max_test_evidence_bytes':max_evidence_bytes}))
    def read_original(descriptor):
        path, length = originals[descriptor['raw_sha256']]
        assert not path.is_symlink() and path.stat().st_size == length <= p.inputs.MAX_BYTES
        return path.read_bytes()
    for number, day in enumerate(days, 1):
        tick = time.monotonic()
        raw_previous = p.inputs.encode(previous) if previous else None
        parent = p.describe(raw_previous, prior_scope, source_sha) if previous else None
        scope = {'account_id':frozen['account']['id'], 'strategy_id':strategy,
                 'run_id':f'isolated-fresh-{number}', 'fence':1, 'operation':'advance'}
        payload = {'frozen':frozen, 'accepted_rows':previous['accepted_rows'] if previous else [],
            'accepted_batches':previous['accepted_batches'] if previous else [], 'previous':previous,
            'new_rows':[r for r in rows if (r['date'] <= day if previous is None else r['date'] == day)],
            'session_date':day, 'server_decision_at':(datetime.fromisoformat('2026-10-10T00:00:00+08:00')+timedelta(seconds=number)).isoformat(),
            'mode':'BACKFILL'}
        item = {'session':number, 'previous_bytes':len(raw_previous) if previous else 0,
            'projection_bytes':len(p.inputs.encode(p.project(raw_previous))) if previous else 0,
            'legacy_arguments_bytes':len(scale.canonical(payload)),
            'legacy_unique_body_bytes':len(scale.canonical({k:v for k,v in payload.items() if k not in ('accepted_rows','accepted_batches')}))}
        stage = 'BUILD'
        try:
            packet = p.build(payload, scope, parent, source_sha); expected = p.expectation(packet)
            item['packet_bytes'] = len(packet); stage = 'ORIGINAL_ORACLE'
            oracle = p.engine.advance_shadow(**copy.deepcopy(payload))
            oracle_raw = scale.canonical(oracle); item['full_output_bytes'] = len(oracle_raw)
            oracle_seconds = time.monotonic()-tick; stage = 'PROJECTED_EXECUTE'
            result, receipt = p.execute(packet, expected, read_original, lambda b,stage:b == expected)
            result_raw = p.inputs.encode(result); assert result_raw == oracle_raw
            assert result['reconciliation']['status'] == 'EXACT' and result['effective_forward_days'] == 0
            if previous:
                for key in ('canonical_ledger','canonical_fills','valuation_checkpoints','risk_observations'):
                    assert result[key][:len(previous[key])] == previous[key]
            assert len({f['fill_id'] for f in result['canonical_fills']}) == len(result['canonical_fills'])
            # New experiment outputs, not a backup/copy of any existing scene.
            # This evidence cap is separate from UNIMPLEMENTED production quota integration.
            assert audit_bytes + len(oracle_raw) <= max_evidence_bytes
            output_sha = p.sha(oracle_raw); audit_path = audit_dir/(output_sha+'.json')
            with audit_path.open('xb') as handle: handle.write(oracle_raw)
            originals[output_sha] = (audit_path, len(oracle_raw)); audit_bytes += len(oracle_raw)
            descriptor = p.describe(result_raw, scope, source_sha)
            assert p.restore_audit(descriptor,read_original,
                lambda b,stage:b == {'authority':p.AUTHORITY,'parent':descriptor}) == oracle_raw
            item.update(status='EXACT', result_sha256=p.sha(result_raw), receipt=receipt,
                full_audit_byte_equal=True, full_result_byte_equal=True, ledger_events=len(result['canonical_ledger']),
                fills=len(result['canonical_fills']), oracle_seconds=oracle_seconds,
                projection_seconds=time.monotonic()-tick-oracle_seconds,
                retained_full_audit_bytes=audit_bytes)
            previous = result; prior_scope = scope
        except HTTPException as exc:
            item.update(status='REFUSED', stage=stage, error=exc.detail)
            stop = 'UNCHANGED_ENCODING_LIMIT' if exc.detail.get('code') == 'SHADOW_INPUT_BUDGET' else 'ENGINE_OR_INPUT_REFUSAL'
        states.append(item)
        with (out/'samples.jsonl').open('a') as h:h.write(json.dumps(item)+'\n')
        print(json.dumps({k:item[k] for k in ('session','status','previous_bytes','projection_bytes','packet_bytes','full_output_bytes','error') if k in item}),flush=True)
        if stop:break
    audit_manifest = []
    for sha,(path,length) in originals.items():
        raw = read_original({'raw_sha256':sha}); assert len(raw) == length and p.sha(raw) == sha
        full = p.full_state(raw); assert p.inputs.encode(full) == raw
        audit_manifest.append({'sha256':sha,'bytes':len(raw),'business_date':full['business_date'],'state_sha256':full['state_sha256']})
    (out/'audit-manifest.json').write_text(json.dumps(audit_manifest,indent=2)+'\n')
    result = {'scope':'ACTUAL_API_PREPARATION_THEN_PURE_ENGINE_ONLY', 'symbols':3,'prior_history':500,
        'exact_engine_sessions':sum(x['status']=='EXACT' for x in states), 'managed_daily_runs_started':0,
        'last':states[-1], 'stop_reason':stop or 'PLANNED_BOUND',
        'audit_records_validated':len(audit_manifest),'full_original_audit_bytes':audit_bytes,
        'audit_retention':'NEW_COMPLETE_ORACLE_OUTPUTS_IN_PRIVATE_TMP_ORIGINAL_AUDITS',
        'code_sources':code_sources, 'max_test_evidence_bytes':max_evidence_bytes,
        'elapsed_seconds':time.monotonic()-started, 'real_forward_days':0,
        'production_eligible':False,'recovery_allowed':False,'original_limits_changed':False}
    (out/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)


if __name__ == '__main__':main()
