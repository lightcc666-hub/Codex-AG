"""Fresh reference chain; stop at existing limits, never resume or repair."""
import argparse
from datetime import datetime,timedelta
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

HERE=Path(__file__).resolve().parent


def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value);return value


previous_probe=module('previous_probe',HERE.parent/'committed-prestate-20261108/measure.py')
p=module('bounded_reuse_contract',HERE/'optimized.py')
previous_probe.p=p


def run(out,history,sessions):
    out=out.absolute();root=Path(os.environ['CAS_RESULT_TEST_ROOT']).resolve()
    assert out.parent.resolve().is_relative_to(root) and not out.exists() and not out.is_symlink()
    out.mkdir(mode=0o700);started=time.monotonic();completed=0;previous=None;c=None;phase='PREPARATION'
    scale=module('fresh_scale',HERE.parent/'packed-input-scale-20261108/measure_scale.py')
    result={'symbols':3,'initial_history':history,'planned':sessions,'completed_reference_commits':0,
            'production_eligible':False,'managed_daily_runs_started':0,'real_forward_days':0,'recovery_authorized':False}
    try:
        frozen,rows,days,strategy=scale.prepare(out,(3,history,True))
        account=frozen['account']['id'];c=p.connect(out/'chain.cas.sqlite',create=True)
        sizes={'frozen_bytes':len(scale.canonical(frozen)),'source_bytes':len(scale.canonical(rows))}
        (out/'sizes.json').write_text(json.dumps(sizes,indent=2)+'\n');result.update(sizes)
        phase='CONTEXT_REGISTRATION'
        meta=p.register_context(c,frozen,rows,strategy,p.w.sha(b'SELF_AUTHORED_LOCAL_CONTROLLER_ONLY'),start_date=days[0])
        (out/'identity.json').write_text(json.dumps({'account':account,'strategy':strategy,'context':meta,
            'source_rows':len(rows),'symbol_count':3,'initial_history':history,'planned_reference_commits':sessions},indent=2)+'\n')
        for number,day in enumerate(days[:sessions],1):
            tick=time.monotonic();phase='ORIGINAL_ENGINE'
            at=(datetime.fromisoformat('2026-10-10T16:01:00+08:00')+timedelta(seconds=number)).isoformat()
            incoming=[r for r in rows if (r['date']<=day if previous is None else r['date']==day)]
            body={'frozen':frozen,'previous':previous,'new_rows':incoming,'session_date':day,'server_decision_at':at,'mode':'BACKFILL'}
            original=p.w.shadow_engine.advance_shadow(**body,
                accepted_rows=previous['accepted_rows'] if previous else [],
                accepted_batches=previous['accepted_batches'] if previous else [])
            expected=p.w.canonical(original);run=f'reference-step-{number:02}';phase='REQUEST_REGISTRATION'
            packet=p.reserve(c,account,run,day,at);phase='REFERENCE_EXECUTION'
            raw,value,receipt,stats=p.execute(c,run,supplied_packet=packet)
            assert raw==expected and value==original
            assert value['reconciliation']['status']=='EXACT' and value['effective_forward_days']==0
            assert p.base.old.ledger_rows(c,account)==value['canonical_ledger']
            assert len({x['fill_id'] for x in value['canonical_fills']})==len(value['canonical_fills'])
            if previous:
                assert value['canonical_ledger'][:len(previous['canonical_ledger'])]==previous['canonical_ledger']
                assert value['canonical_fills'][:len(previous['canonical_fills'])]==previous['canonical_fills']
            fact={'session':number,'run':run,'day':day,'status':'REFERENCE_COMMITTED',
                'result_bytes':len(raw),'result_sha256':p.w.sha(raw),'commit_sha256':receipt['commit_sha256'],
                'old_full_previous_input_bytes':len(scale.canonical(body)),
                'ledger_events':len(value['canonical_ledger']),'fills':len(value['canonical_fills']),
                'usage':p.usage(c),'seconds':time.monotonic()-tick,**stats}
            previous_probe.append(out/'steps.jsonl',fact);completed=number;previous=original
            print(json.dumps({k:fact[k] for k in ('session','result_bytes','compact_compute_bytes','wire_bytes','seconds')}),flush=True)
        result['status']='PLANNED_REFERENCE_COMMITS_COMPLETE'
    except Exception as exc:
        from fastapi import HTTPException
        expected_bound=isinstance(exc,(p.w.Rejected,HTTPException))
        result.update(status='BLOCKED' if expected_bound else 'FAILED',phase=phase,
            exception=type(exc).__name__,message=str(exc)[:2000])
        if isinstance(exc,HTTPException):result.update(http_status=exc.status_code,error_detail=exc.detail)
        if not expected_bound:
            (out/'failure.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');raise
    finally:
        result['completed_reference_commits']=completed
        result['elapsed_seconds']=time.monotonic()-started
        if c is not None:
            result['usage_at_stop']=p.usage(c)
            result['request_states']=c.execute('SELECT status,count(*) FROM '+p.REQUESTS+' GROUP BY status').fetchall()
            c.close()
        (out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    # Audit only the committed prefix; a blocked request is retained and never
    # reset. The older auditor's replay verifies committed data, not takeover.
    if completed:
        phase='NEW_PROCESS_AUDIT'
        child=subprocess.run([sys.executable,'-B',str(Path(__file__).resolve()),'--audit',str(out)],
            capture_output=True,text=True,timeout=180)
        (out/'new-process.log').write_text(child.stdout+child.stderr)
        assert child.returncode==0,child.stderr
        result['independent_process_audit']=json.loads((out/'new-process-audit.json').read_text())
        result['elapsed_seconds']=time.monotonic()-started
        (out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(result,ensure_ascii=False),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--output',type=Path);group.add_argument('--audit',type=Path)
    parser.add_argument('--history',type=int,choices=(500,650),default=500)
    parser.add_argument('--sessions',type=int,choices=(1,60),default=60);args=parser.parse_args()
    if args.audit:previous_probe.fresh_audit(args.audit)
    else:run(args.output,args.history,args.sessions)
