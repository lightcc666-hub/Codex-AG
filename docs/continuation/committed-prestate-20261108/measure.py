"""Fresh synthetic reference commits, compared to the unchanged full engine.

This is NOT a managed worker/production recovery test. Run with the external
resource monitor and CAS_RESULT_TEST_ROOT; no existing database is accepted.
"""
import argparse
from datetime import datetime, timedelta
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import time

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import contract as p


def append(path,value):
    with path.open('a') as handle:handle.write(json.dumps(value)+'\n')


def fresh_audit(out):
    expected={x['run']:x for x in map(json.loads,(out/'steps.jsonl').read_text().splitlines())}
    info=json.loads((out/'identity.json').read_text());c=p.connect(out/'chain.cas.sqlite')
    observed=[];meter=p.base.Work()
    c.execute('BEGIN')
    try:
        p.base.schema(c);stats=p.usage(c);meta,_,_=p.context(c,info['account'],meter)
        def compare(binding,raw,receipt):
            item=expected[binding['run_id']];row,packet=p.request(c,binding['run_id'])
            assert p.w.sha(raw)==item['result_sha256'] and len(raw)==item['result_bytes']
            assert receipt['commit_sha256']==item['commit_sha256']==row['result_ref']
            assert row['status']=='COMMITTED' and binding['input_sha256']==row['packet_sha']
            assert binding['parent_commit_sha256']==packet['parent_ref']
            assert all(binding[k]==v for k,v in packet['scope'].items())
            assert binding['trade_date']==packet['day'] and packet['context_ref']==meta['context_sha256']
            assert all(binding[k]==meta[k] for k in ('strategy_id','source_sha256','owner_sha256','frozen_sha256'))
            observed.append(binding['run_id'])
        p.base.history(c,info['account'],meter,compare);meter.take();c.commit()
        assert set(observed)==set(expected) and len(observed)==len(expected)
        last=expected[next(reversed(expected))]
        before=p.usage(c)
        def no_compute(**kwargs):raise AssertionError('idempotent replay recomputed')
        p.w.shadow_engine.advance_shadow=no_compute
        raw,value,receipt,replay=p.execute(c,last['run'])
        assert replay['replayed'] and p.usage(c)==before and p.w.sha(raw)==last['result_sha256']
        assert p.base.old.ledger_rows(c,info['account'])==value['canonical_ledger']
        result={'independent_process':True,'reconstructed_commits':len(observed),
            'byte_hashes_match_original_engine':True,'all_request_parent_bindings_checked':True,
            'latest_replay_did_not_compute':True,'ledger_exact':True,'usage':stats,
            'expanded_bytes':meter.expanded,'read_bytes':meter.read,'seconds':time.monotonic()-meter.start,
            'recovery_authorized':False,'production_eligible':False,'real_forward_days':0}
        (out/'new-process-audit.json').write_text(json.dumps(result,indent=2)+'\n')
    except BaseException:c.rollback();raise
    finally:c.close()


def main(out):
    out=out.absolute();root=Path(__import__('os').environ['CAS_RESULT_TEST_ROOT']).resolve()
    assert out.parent.resolve().is_relative_to(root) and not out.exists() and not out.is_symlink()
    out.mkdir(mode=0o700);started=time.monotonic();completed=0;previous=None
    spec=importlib.util.spec_from_file_location('fresh_scale_preparation',HERE.parent/'packed-input-scale-20261108/measure_scale.py')
    scale=importlib.util.module_from_spec(spec);spec.loader.exec_module(scale)
    frozen,rows,days,strategy=scale.prepare(out,(3,500,True))
    account=frozen['account']['id'];c=p.connect(out/'chain.cas.sqlite',create=True)
    meta=p.register_context(c,frozen,rows,strategy,p.w.sha(b'SELF_AUTHORED_LOCAL_CONTROLLER_ONLY'),start_date=days[0])
    (out/'identity.json').write_text(json.dumps({'account':account,'strategy':strategy,'context':meta,
        'source_rows':len(rows),'symbol_count':3,'initial_history':500,'planned_reference_commits':52},indent=2)+'\n')
    try:
        for number,day in enumerate(days[:52],1):
            tick=time.monotonic();at=(datetime.fromisoformat('2026-10-10T16:01:00+08:00')+timedelta(seconds=number)).isoformat()
            incoming=[r for r in rows if (r['date']<=day if previous is None else r['date']==day)]
            original_body={'frozen':frozen,'previous':previous,'new_rows':incoming,'session_date':day,
                           'server_decision_at':at,'mode':'BACKFILL'}
            original=p.w.shadow_engine.advance_shadow(**original_body,
                accepted_rows=previous['accepted_rows'] if previous else [],
                accepted_batches=previous['accepted_batches'] if previous else [])
            expected=p.w.canonical(original)
            run=f'reference-step-{number:02}'
            packet=p.reserve(c,account,run,day,at)
            raw,value,receipt,stats=p.execute(c,run,supplied_packet=packet)
            assert raw==expected and value==original
            assert value['reconciliation']['status']=='EXACT' and value['effective_forward_days']==0
            assert p.base.old.ledger_rows(c,account)==value['canonical_ledger']
            assert len({x['fill_id'] for x in value['canonical_fills']})==len(value['canonical_fills'])
            if previous:
                assert value['canonical_ledger'][:len(previous['canonical_ledger'])]==previous['canonical_ledger']
                assert value['canonical_fills'][:len(previous['canonical_fills'])]==previous['canonical_fills']
            old_bytes=len(scale.canonical(original_body))
            old_rejection=None
            if number>=50:
                try:p.w.old.encode(original_body)
                except Exception as exc:old_rejection=str(exc)
                assert old_bytes>p.w.old.MAX_BYTES and old_rejection
            fact={'session':number,'run':run,'day':day,'status':'REFERENCE_COMMITTED',
                'result_bytes':len(raw),'result_sha256':p.w.sha(raw),'commit_sha256':receipt['commit_sha256'],
                'old_full_previous_input_bytes':old_bytes,'old_input_rejection':old_rejection,
                'ledger_events':len(value['canonical_ledger']),'fills':len(value['canonical_fills']),
                'usage':p.usage(c),'seconds':time.monotonic()-tick,**stats}
            append(out/'steps.jsonl',fact);completed=number;previous=original
            print(json.dumps({k:fact[k] for k in ('session','result_bytes','compact_compute_bytes','wire_bytes','seconds')}),flush=True)
        c.close()
        child=subprocess.run([sys.executable,'-B',str(Path(__file__).resolve()),'--audit',str(out)],
            capture_output=True,text=True,timeout=180)
        (out/'new-process.log').write_text(child.stdout+child.stderr)
        assert child.returncode==0,child.stderr
        result={'completed_reference_commits':completed,'planned':52,'elapsed_seconds':time.monotonic()-started,
                'actual_api_preparation':True,'managed_daily_runs_started':0,'real_forward_days':0,
                'production_eligible':False,'recovery_authorized':False,'original_engine_byte_equality':True,
                'independent_process_audit':json.loads((out/'new-process-audit.json').read_text())}
        (out/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)
    except BaseException as exc:
        (out/'failure.json').write_text(json.dumps({'completed_reference_commits':completed,
            'exception':type(exc).__name__,'message':str(exc)[:1000],
            'elapsed_seconds':time.monotonic()-started,'production_eligible':False},indent=2)+'\n')
        raise
    finally:c.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser();group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--output',type=Path);group.add_argument('--audit',type=Path);args=parser.parse_args()
    if args.audit:fresh_audit(args.audit)
    else:main(args.output)
