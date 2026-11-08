"""Self-authored codec/transaction fixtures. Not real authentication or trading."""
import copy,importlib.util,json,os,sqlite3,subprocess,sys,zlib
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi import HTTPException
spec=importlib.util.spec_from_file_location('unique_packed_prototype',Path(__file__).with_name('prototype.py'));p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)

def legacy(**changes):
 value={k:{'bindings':0,'pending':0,'charged':0} for k in p.LEGACY};value.update(changes);return value

def document(account='self-account',run='self-run',fence=1):
 payload={'frozen':{'account':{'id':account}},'accepted_rows':[],'accepted_batches':[],'new_rows':[],
          'session_date':'2026-01-05','server_decision_at':'2026-01-05T16:00:00+08:00','mode':'BACKFILL','previous':None}
 provenance={'reserved_input_sha256':p.inputs.reserved_hash(payload),'snapshot_id':'self-snapshot','snapshot_sha256':'a'*64,'engine_code_identity':'b'*64,
  'execution_owner':{'writer_sessions':['self-test-only']},'trade_date':payload['session_date'],'observation_references':[],'scope_notice':'SELF_AUTHORED_CODEC_FIXTURE_NOT_ENGINE_RUN','real_forward_days':0,'live_enabled':False}
 doc={'contract':p.unique.CONTRACT,'mapping':p.unique.MAPPING,'scope':{'account_id':account,'strategy_id':'self-strategy','run_id':run,'fence':fence,'operation':'advance'},'provenance':provenance,'parent':None,'input':{k:v for k,v in payload.items() if k not in ('accepted_rows','accepted_batches')}}
 raw=p.bounded(doc);return raw,p.identity(raw,'c'*64)

def approve(expected):return lambda claimed,stage:claimed==expected
@pytest.fixture
def scene(tmp_path):
 raw,expected=document();return p.Archive.create(tmp_path/'archive.sqlite',legacy()),raw,expected,approve(expected)

def test_exact_bytes_idempotence_receipt_reservation_and_partial_failure_consumption(scene):
 a,raw,e,v=scene;ref=a.reserve(raw,e,v);before=a.stats();assert a.read(ref,e,v)==raw
 assert before['bindings']==1 and before['committed']==0 and before['reserved_receipt_bytes']>0
 assert a.reserve(raw,e,v)==ref and a.stats()==before
 assert a.commit(ref,e,v)=='COMMITTED';after=a.stats();assert after['charged_bytes']==before['charged_bytes']
 assert after['stored_receipt_bytes']==after['reserved_receipt_bytes'];assert a.commit(ref,e,v)=='EXISTING' and a.stats()==after
 assert after['real_forward_days']==0 and not after['production_eligible']

@pytest.mark.parametrize('field',['account_id','strategy_id','run_id','fence','operation','source_sha256','parent_sha256','document_sha256','result_sha256'])
def test_wrong_identity_never_reads_or_rebinds(scene,field):
 a,raw,e,v=scene;ref=a.reserve(raw,e,v);old=a.fingerprint();bad=copy.deepcopy(e)
 if field in bad['scope']:bad['scope'][field]=2 if field=='fence' else 'gap' if field=='operation' else 'wrong'
 else:bad[field]='d'*64
 with pytest.raises((p.Rejected,HTTPException)):a.read(ref,bad,approve(bad))
 with pytest.raises((p.Rejected,HTTPException)):a.reserve(raw,bad,approve(bad))
 assert a.fingerprint()==old

def test_rehashed_source_claim_is_not_authority_and_revocation_blocks_existing(scene):
 a,raw,e,v=scene;ref=a.reserve(raw,e,v);before=a.fingerprint();doc=json.loads(raw);doc['provenance']['snapshot_sha256']='e'*64
 changed=p.bounded(doc);claim=p.identity(changed,'c'*64)
 with pytest.raises(p.Rejected,match='SOURCE_NOT_VERIFIED'):a.reserve(changed,claim,v)
 for action in [lambda:a.read(ref,e,lambda *_:False),lambda:a.commit(ref,e,lambda *_:False)]:
  with pytest.raises(p.Rejected,match='SOURCE_NOT_VERIFIED'):action()
 assert a.fingerprint()==before

@pytest.mark.parametrize('phase',['blocks','binding','receipt','ledger'])
def test_exception_rolls_back_without_erasing_original_reservation(scene,phase):
 a,raw,e,v=scene
 if phase in ('receipt','ledger'):ref=a.reserve(raw,e,v)
 before=a.fingerprint()
 def fault(stage):
  if stage==phase:raise RuntimeError('self-authored transaction failure')
 with pytest.raises(RuntimeError):
  if phase in ('blocks','binding'):a.reserve(raw,e,v,fault)
  else:a.commit(ref,e,v,fault)
 assert a.fingerprint()==before

def test_source_changed_between_checks_rolls_back_input_or_ledger(scene):
 a,raw,e,v=scene;active=[True];verify=lambda claim,stage:active[0] and claim==e
 before=a.fingerprint()
 with pytest.raises(p.Rejected,match='SOURCE_NOT_VERIFIED'):a.reserve(raw,e,verify,lambda stage:active.__setitem__(0,False))
 assert a.fingerprint()==before
 active[0]=True;ref=a.reserve(raw,e,verify);before=a.fingerprint()
 with pytest.raises(p.Rejected,match='SOURCE_NOT_VERIFIED'):a.commit(ref,e,verify,lambda stage:active.__setitem__(0,False))
 assert a.fingerprint()==before

def test_concurrent_reservation_and_commit_are_idempotent(scene):
 a,raw,e,v=scene
 with ThreadPoolExecutor(max_workers=4) as pool:refs=list(pool.map(lambda _:a.reserve(raw,e,v),range(4)))
 assert len(set(refs))==1 and a.stats()['bindings']==1
 with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(lambda _:a.commit(refs[0],e,v),range(4)))
 assert sorted(results)==['COMMITTED','EXISTING','EXISTING','EXISTING'];assert a.stats()['committed']==1

def test_cross_account_same_content_does_not_share_blocks(tmp_path):
 a=p.Archive.create(tmp_path/'a.sqlite',legacy())
 for account in ('self-one','self-two'):
  raw,e=document(account,account);ref=a.reserve(raw,e,approve(e));assert a.read(ref,e,approve(e))==raw
 with a.tx() as c:assert c.execute('SELECT count(DISTINCT account) FROM blocks').fetchone()[0]==2

@pytest.mark.parametrize('kind',['bytes','bindings','pending'])
def test_all_three_legacy_versions_remain_fully_charged(tmp_path,kind):
 values=legacy(FROZEN_V1={'bindings':1,'pending':0,'charged':100},FROZEN_PACKED_V2={'bindings':2,'pending':0,'charged':200},FROZEN_UNIQUE_V1={'bindings':3,'pending':0,'charged':300})
 if kind=='bytes':values['FROZEN_UNIQUE_V1']['charged']=p.MAX_BYTES-300
 if kind=='bindings':values['FROZEN_UNIQUE_V1']['bindings']=61
 if kind=='pending':values['FROZEN_UNIQUE_V1']['pending']=58
 a=p.Archive.create(tmp_path/'a.sqlite',values);before=a.fingerprint();raw,e=document()
 with pytest.raises(p.Rejected,match='SHARED_'):a.reserve(raw,e,approve(e))
 assert a.fingerprint()==before;stats=a.stats();assert stats['legacy']==values
 assert stats['shared_charged_bytes']==sum(r['charged'] for r in values.values())
 assert stats['shared_bindings']==sum(r['bindings'] for r in values.values())

def test_unknown_missing_or_negative_legacy_usage_is_not_zero(tmp_path):
 for i,values in enumerate([{},legacy(unknown={'bindings':0,'pending':0,'charged':0}),legacy(FROZEN_V1={'bindings':-1,'pending':0,'charged':0})]):
  with pytest.raises(p.Rejected):p.Archive.create(tmp_path/f'bad{i}.sqlite',values)

def test_account_bound_compressed_stream_rejects_bomb_trailing_and_truncation():
 raw=b'x'*1024;data=zlib.compress(raw);key=p.sha(raw)
 metadata=lambda d,n=1024,account='self':p.bounded({'contract':p.CONTRACT,'account':account,'sha256':key,'raw_bytes':n,'stored_bytes':len(d),'codec':'zlib'})
 assert p.codec.unpack('self',key,metadata(data),data,contract=p.CONTRACT)==raw
 for d,n in [(zlib.compress(b'x'*100000),1024),(data+b'extra',1024),(data[:-1],1024),(data,1023),(data,16385)]:
  with pytest.raises(HTTPException):p.codec.unpack('self',key,metadata(d,n),d,contract=p.CONTRACT)
 with pytest.raises(HTTPException):p.codec.unpack('other',key,metadata(data),data,contract=p.CONTRACT)
 with pytest.raises(HTTPException):p.codec.unpack('self',key,metadata(data),data,contract='FROZEN_PACKED_V2')

def test_logical_limits_apply_before_compression(scene):
 a,raw,e,v=scene;before=a.fingerprint();doc=json.loads(raw)
 for value in ['x'*(2097152),list(range(100001))]:
  doc['input']['frozen']['padding']=value;large=json.dumps(doc,sort_keys=True,separators=(',',':')).encode()
  with pytest.raises((p.Rejected,HTTPException)):a.reserve(large,e,v)
 deep=None
 for _ in range(50):deep=[deep]
 doc['input']['frozen']['padding']=deep
 with pytest.raises(HTTPException):a.reserve(json.dumps(doc,sort_keys=True,separators=(',',':')).encode(),e,v)
 assert a.fingerprint()==before

@pytest.mark.parametrize('fault',['missing','stream','scope','recipe_size'])
def test_archive_corruption_never_falls_back(scene,fault):
 a,raw,e,v=scene;ref=a.reserve(raw,e,v)
 # Deliberate corruption only within this newly-created synthetic test DB.
 with a.tx() as c:
  if fault in ('missing','stream','scope'):
   c.execute('DROP TRIGGER blocks_no_update')
   if fault=='missing':c.execute("UPDATE blocks SET sha='missing'")
   elif fault=='stream':c.execute("UPDATE blocks SET packed=x'00'")
   else:c.execute("UPDATE blocks SET account='different'")
   c.execute(p.DDL['blocks_no_update'])
  else:
   c.execute('DROP TRIGGER recipes_no_update');c.execute("UPDATE recipes SET content=x'00'");c.execute(p.DDL['recipes_no_update'])
 with pytest.raises((p.Rejected,HTTPException)):a.read(ref,e,v)
 with pytest.raises((p.Rejected,HTTPException)):a.commit(ref,e,v)

@pytest.mark.parametrize('phase',['blocks','binding','receipt','ledger'])
def test_process_death_preserves_transaction_boundary(scene,tmp_path,phase):
 a,raw,e,v=scene;ref=a.reserve(raw,e,v) if phase in ('receipt','ledger') else None;before=a.fingerprint()
 bundle=tmp_path/'self-authored.json';bundle.write_text(json.dumps({'raw':raw.decode(),'expected':e,'ref':ref}))
 code='''import importlib.util,json,os,sys
from pathlib import Path
spec=importlib.util.spec_from_file_location('p',sys.argv[1]);p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
a=p.Archive(sys.argv[2]);v=json.loads(Path(sys.argv[3]).read_text());verify=lambda e,stage:e==v['expected']
def fail(stage):
 if stage==sys.argv[4]:os._exit(74)
if v['ref']:a.commit(v['ref'],v['expected'],verify,fail)
else:a.reserve(v['raw'].encode(),v['expected'],verify,fail)
'''
 child=subprocess.run([sys.executable,'-B','-c',code,str(Path(p.__file__)),str(a.path),str(bundle),phase],timeout=20,capture_output=True)
 assert child.returncode==74,child.stderr.decode();assert a.fingerprint()==before

@pytest.mark.parametrize('fault',['oversize','count','magic','trailing'])
def test_rehashed_recipe_is_bounded_before_any_decompression(scene,monkeypatch,fault):
 a,raw,e,v=scene;ref=a.reserve(raw,e,v)
 with a.tx() as c:
  row=c.execute('SELECT * FROM bindings WHERE ref=?',(ref,)).fetchone()
  recipe=c.execute('SELECT content FROM recipes WHERE account=? AND sha=?',(row['account'],row['recipe_sha'])).fetchone()[0]
  magic,size,digest,count=p.codec.HEADER.unpack_from(recipe)
  if fault=='oversize':size=p.inputs.MAX_BYTES+1
  elif fault=='count':count=0
  elif fault=='magic':magic=b'WRONG!'
  body=p.codec.HEADER.pack(magic,size,digest,count)+recipe[p.codec.HEADER.size:]+(b'x' if fault=='trailing' else b'')
  key=p.sha(body);meta=p.bounded({'contract':p.CONTRACT,'account':row['account'],'sha256':key})
  c.execute('INSERT INTO recipes VALUES(?,?,?,?)',(row['account'],key,meta,body))
  envelope=p.bounded({'contract':p.CONTRACT,'expected':e,'recipe_sha256':key});new_ref=p.PREFIX+p.sha(envelope)
  c.execute('DROP TRIGGER bindings_no_update');c.execute('UPDATE bindings SET ref=?,recipe_sha=?,envelope=? WHERE ref=?',(new_ref,key,envelope,ref));c.execute(p.DDL['bindings_no_update'])
 monkeypatch.setattr(p.codec,'unpack',lambda *args,**kw:pytest.fail('rejected recipe must not reach inflation'))
 with pytest.raises(p.Rejected,match='RECIPE_'):a.read(new_ref,e,v)

def test_concurrent_distinct_tasks_cannot_overbook_shared_quota(tmp_path):
 a=p.Archive.create(tmp_path/'race.sqlite',legacy(FROZEN_UNIQUE_V1={'bindings':63,'pending':0,'charged':0}))
 def attempt(run):
  raw,e=document(run=run)
  try:return a.reserve(raw,e,approve(e))
  except p.Rejected as exc:return str(exc)
 with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(attempt,['one','two']))
 assert sum(x.startswith(p.PREFIX) for x in results)==1 and results.count('SHARED_BINDING_BUDGET')==1
 assert a.stats()['shared_bindings']==64 and a.stats()['bindings']==1

def test_superseded_fixture_fence_cannot_commit_old_reservation(scene):
 a,raw,e,v=scene;ref=a.reserve(raw,e,v);before=a.fingerprint();current=copy.deepcopy(e);current['scope']['fence']=2
 with pytest.raises(p.Rejected,match='SOURCE_NOT_VERIFIED'):a.commit(ref,e,approve(current))
 assert a.fingerprint()==before and a.stats()['committed']==0

def test_committed_child_exits_before_reply_then_retry_is_exactly_once(scene,tmp_path):
 a,raw,e,v=scene;ref=a.reserve(raw,e,v);reserved=a.stats()['charged_bytes']
 bundle=tmp_path/'self-authored-response-loss.json';bundle.write_text(json.dumps({'expected':e,'ref':ref}))
 code='''import importlib.util,json,os,sys
from pathlib import Path
spec=importlib.util.spec_from_file_location('p',sys.argv[1]);p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
a=p.Archive(sys.argv[2]);v=json.loads(Path(sys.argv[3]).read_text())
assert a.commit(v['ref'],v['expected'],lambda e,stage:e==v['expected'])=='COMMITTED'
os._exit(75)
'''
 child=subprocess.run([sys.executable,'-B','-c',code,str(Path(p.__file__)),str(a.path),str(bundle)],timeout=20,capture_output=True)
 assert child.returncode==75 and child.stdout==b'',child.stderr.decode()
 before=a.fingerprint();stats=a.stats();assert stats['committed']==1 and stats['charged_bytes']==reserved
 assert a.commit(ref,e,v)=='EXISTING' and a.fingerprint()==before and a.stats()==stats
 with a.tx() as c:assert c.execute('SELECT count(*) FROM fixture_ledger').fetchone()[0]==1
