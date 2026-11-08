"""Read retained self-authored fixture documents; write only a NEW /tmp prototype.

No app authentication, source licensing, task admission or live recovery is tested.
"""
import argparse,importlib.util,json,sqlite3,time,hashlib,os
from pathlib import Path
spec=importlib.util.spec_from_file_location('prototype',Path(__file__).with_name('prototype.py'));p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
from apps.api import shadow_engine as engine,shadow_packed_inputs as packed

def canonical(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def sha(x):return hashlib.sha256(canonical(x)).hexdigest()
def main():
 parser=argparse.ArgumentParser();parser.add_argument('--source-scene',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
 source=args.source_scene.resolve(strict=True);output=args.output.absolute()
 assert source.is_relative_to('/tmp') and (source/'cleanup-state.json').is_file()
 summary=json.loads((source/'result.json').read_text());assert summary['synthetic_only'] is True and summary['head']=='b703101190ec18d0b1b6df24f0877247e0ea19eb'
 assert not output.exists() and output.parent.resolve().is_relative_to('/tmp');output.mkdir(mode=0o700)
 db=source/'runtime/business.sqlite';pin=(db.stat().st_dev,db.stat().st_ino,db.stat().st_size,db.stat().st_mtime_ns)
 start=time.monotonic();measurements=[]
 with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True) as old:
  old.row_factory=sqlite3.Row;old.execute('BEGIN');usage=packed.shared_capacity(old);old.rollback()
  raw_docs=[r[0] for r in old.execute('SELECT d.content FROM shadow_unique_documents_v1 d JOIN shadow_unique_bindings_v1 b ON b.account=d.account AND b.doc_sha=d.sha JOIN shadow_daily_runs r ON r.id=b.run_id WHERE b.fence=1 ORDER BY r.trade_date')]
  assert len(raw_docs)==11 and sum(map(len,raw_docs))==usage['unique_v1']['document_bytes']
  expected_results={}
  for raw in raw_docs:
   previous=json.loads(raw)['input']['previous']
   if previous:expected_results[previous['business_date']]=previous
  last=json.loads(old.execute('SELECT state FROM shadow_strategies WHERE active=1').fetchone()[0])['engine_result'];expected_results[last['business_date']]=last
  expectations=[p.identity(raw,sha(expected_results[json.loads(raw)['input']['session_date']])) for raw in raw_docs]
  approved={e['document_sha256']:e for e in expectations}
  def verifier(e,stage):
   # Test file consistency only. These old source scopes are NOT current task authority.
   assert (db.stat().st_dev,db.stat().st_ino,db.stat().st_size,db.stat().st_mtime_ns)==pin
   if approved.get(e['document_sha256'])!=e:return False
   row=old.execute('SELECT content FROM shadow_unique_documents_v1 WHERE account=? AND sha=?',(e['scope']['account_id'],e['document_sha256'])).fetchone()
   return row is not None and p.identity(row[0],e['result_sha256'])==e
  empty={k:{'bindings':0,'pending':0,'charged':0} for k in p.LEGACY};archive=p.Archive.create(output/'compressed.sqlite',empty)
  for number,(raw,e) in enumerate(zip(raw_docs,expectations),1):
   tick=time.monotonic();ref=archive.reserve(raw,e,verifier);restored=archive.read(ref,e,verifier);assert restored==raw
   parsed=p.inputs.decode(restored);payload=p.unique.arguments(parsed);original_args=p.unique.arguments(p.inputs.decode(raw));assert canonical(payload)==canonical(original_args)
   function=engine.advance_shadow if e['scope']['operation']=='advance' else engine.recover_missing_session
   actual=function(**payload);assert canonical(actual)==canonical(expected_results[e['trade_date']])
   assert actual['effective_forward_days']==0 and actual['reconciliation']['status']=='EXACT'
   before=archive.stats();assert archive.commit(ref,e,verifier)=='COMMITTED';after=archive.stats();assert before['charged_bytes']==after['charged_bytes']
   assert archive.reserve(raw,e,verifier)==ref and archive.commit(ref,e,verifier)=='EXISTING' and archive.stats()==after
   measurements.append({'document':number,'date':e['trade_date'],'original_document_bytes':len(raw),'full_engine_result_bytes':len(canonical(actual)),
    'document_sha256':p.sha(raw),'engine_result_sha256':sha(actual),'charged_archive_bytes':after['charged_bytes'],
    'seconds':time.monotonic()-tick,'exact_original_bytes':True,'exact_original_arguments':True,'exact_full_engine_result':True})
   print(json.dumps(measurements[-1]),flush=True)
  # Reopen same new archive; no migration, backup, or process-resumption permission.
  reopened=p.Archive(archive.path)
  for raw,e in zip(raw_docs,expectations):
   ref=reopened.reserve(raw,e,verifier);assert reopened.read(ref,e,verifier)==raw
  legacy={'FROZEN_V1':{'bindings':usage['v1']['used_bindings'],'pending':usage['v1']['pending_first_attempts'],'charged':usage['v1']['used_content_bytes']},
          'FROZEN_PACKED_V2':{'bindings':usage['packed_v2']['used_bindings'],'pending':usage['packed_v2']['pending_first_attempts'],'charged':usage['packed_v2']['charged_content_bytes']},
          'FROZEN_UNIQUE_V1':{'bindings':usage['unique_v1']['used_bindings'],'pending':usage['unique_v1']['pending_first_attempts'],'charged':usage['unique_v1']['charged_content_bytes']}}
  mixed=p.Archive.create(output/'mixed-fixture.sqlite',legacy)
  for raw,e in zip(raw_docs[:3],expectations[:3]):mixed.reserve(raw,e,verifier)
  before=mixed.fingerprint()
  try:mixed.reserve(raw_docs[3],expectations[3],verifier)
  except p.Rejected as exc:assert str(exc)=='SHARED_BINDING_BUDGET'
  else:raise AssertionError('old pending plans were not charged')
  assert mixed.fingerprint()==before
  result={'schema':'isolated-unique-packed-measurement-v1','source_head':summary['head'],'source_fixture':str(source),
   'documents':len(raw_docs),'raw_document_bytes':sum(map(len,raw_docs)),'compressed_archive':archive.stats(),
   'measurements':measurements,'mixed_existing_usage':legacy,'mixed_after_three_reservations':mixed.stats(),
   'mixed_fourth_refused_atomically':True,'source_stat_unchanged':(db.stat().st_dev,db.stat().st_ino,db.stat().st_size,db.stat().st_mtime_ns)==pin,
   'elapsed_seconds':time.monotonic()-start,'production_eligible':False,'current_source_authority_proven':False,
   'real_forward_days':0,'full_60_sessions_verified':False,'actual_new_managed_api_runs':0}
  assert result['source_stat_unchanged']
  with (output/'result.json').open('x') as h:json.dump(result,h,indent=2);h.write('\n')
  print(json.dumps(result),flush=True)
if __name__=='__main__':main()
