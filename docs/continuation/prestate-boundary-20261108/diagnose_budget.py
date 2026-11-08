"""Read-only diagnosis of the NEW synthetic blocked fixture, never a retry.

No execute/reserve/register/commit call. Recompute candidate bytes purely from
the last committed parent and compare the already-registered result digest.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import sqlite3

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('diagnostic_probe',HERE/'probe.py')
probe=importlib.util.module_from_spec(spec);spec.loader.exec_module(probe);p=probe.p


def inspect(path,out):
    assert out.parent.is_dir() and not out.exists()
    before=hashlib.sha256(path.read_bytes()).hexdigest()
    c=sqlite3.connect(path.absolute().as_uri()+'?mode=ro',uri=True,isolation_level=None)
    c.execute('PRAGMA query_only=ON');c.execute('BEGIN')
    try:
        p.base.schema(c);usage=p.usage(c)
        pending=c.execute('SELECT run FROM '+p.REQUESTS+' WHERE status="RUNNING"').fetchall();assert len(pending)==1
        row,packet=p.request(c,pending[0][0]);meter=p.base.Work()
        meta,frozen,rows=p.context(c,row['account'],meter)
        head=p.base.old.head(c,row['account']);assert head['commit_sha256']==packet['parent_ref']
        parent_binding=p.w.old.decode(c.execute('SELECT binding FROM tasks WHERE run=?',(head['run_id'],)).fetchone()[0])
        _,parent,_=p.base.load(c,parent_binding,meter)
        body={'frozen':frozen,'previous':p.bridge.projection(parent),'new_rows':[r for r in rows if r['date']==packet['day']],
            'session_date':packet['day'],'server_decision_at':packet['at'],'mode':'BACKFILL'}
        encoded=p.w.old.encode(body)
        # Pure unchanged engine; no reference/application task is executed.
        value=p.w.shadow_engine.advance_shadow(**body,accepted_rows=body['previous']['accepted_rows'],accepted_batches=body['previous']['accepted_batches'])
        raw=p.w.canonical(value);assert value['effective_forward_days']==0
        found=c.execute('SELECT binding,status FROM tasks WHERE run=?',(row['run'],)).fetchone()
        binding=p.w.old.decode(found[0]);assert found[1]=='READY' and binding['result_sha256']==p.w.sha(raw)
        chunks,refs=p.base.prepare_chunks(row['account'],raw)
        existing=sum(c.execute('SELECT 1 FROM chunks WHERE account=? AND sha=?',(row['account'],key)).fetchone() is not None for key in chunks)
        prior_refs=c.execute('SELECT count(*) FROM refs WHERE account=?',(row['account'],)).fetchone()[0]
        head_refs=c.execute('SELECT count(*) FROM refs WHERE run=?',(head['run_id'],)).fetchone()[0]
        # execute: history + separate head load; commit: history + each reused
        # chunk checked twice + newly stored result load. Same cumulative Work.
        required=2*prior_refs+head_refs+2*existing+len(refs)
        before_final=required-len(refs);limit=(p.base.MAX_TASKS+3)*p.base.MAX_REFS
        assert required>limit
        counter=p.base.Work();refusal=None
        stages=[('initial_history',prior_refs),('separate_parent_load',head_refs),('publication_history',prior_refs)]
        stages += [('reused_chunk_pair_'+str(i+1),2) for i in range(existing)]
        stages += [('stored_result_reconstruction',len(refs))]
        for stage,increment in stages:
            try:counter.take(refs=increment)
            except p.w.Rejected as exc:
                assert str(exc)=='AUDIT_WORK_BUDGET'
                refusal={'stage':stage,'before':counter.references,'increment':increment,'requested':counter.references+increment}
                break
        assert refusal is not None
        facts={'read_only':True,'task_retried':False,'run':row['run'],'request_state':row['status'],'result_task_state':found[1],
            'committed_prefix':usage['commits'],'prior_reference_count':prior_refs,'head_reference_count':head_refs,
            'candidate_result_reference_count':len(refs),'existing_candidate_chunks':existing,
            'cumulative_refs_before_final_reconstruction':before_final,'cumulative_refs_required':required,'reference_limit':limit,
            'first_reference_counter_refusal':refusal,
            'original_counter_rejection':'AUDIT_WORK_BUDGET','compact_input_bytes':len(encoded),'candidate_result_bytes':len(raw),
            'candidate_matches_registered_result_sha':True,'charged_bytes':usage['charged_bytes'],'real_forward_days':0}
        c.rollback()
    finally:c.close()
    after=hashlib.sha256(path.read_bytes()).hexdigest();assert before==after
    facts.update(db_sha256_before=before,db_sha256_after=after)
    out.write_text(json.dumps(facts,indent=2)+'\n');print(json.dumps(facts),flush=True)


if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--database',type=Path,required=True);ap.add_argument('--output',type=Path,required=True)
    args=ap.parse_args();inspect(args.database,args.output)
