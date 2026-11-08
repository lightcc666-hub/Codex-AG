"""ISOLATED ONLY. Exact UNIQUE bytes in a versioned compressed SQLite archive.

Test expectations and legacy usage are NOT application authentication or live
metering. No app imports this module; it cannot authorize a worker or recovery.
"""
from contextlib import contextmanager
import json,os,sqlite3,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
from apps.api import shadow_inputs as inputs,shadow_unique_inputs as unique,shadow_packed_audit as codec

CONTRACT='ISOLATED_UNIQUE_PACKED_V1'
AUTHORITY='SELF_AUTHORED_TEST_EXPECTATIONS_NOT_AUTH'
PREFIX='supx1_'
MAX_BINDINGS=64
MAX_BYTES=16*1024*1024
LEGACY=('FROZEN_V1','FROZEN_PACKED_V2','FROZEN_UNIQUE_V1')
DDL={
 'legacy_usage':'CREATE TABLE legacy_usage(contract TEXT PRIMARY KEY, bindings INTEGER NOT NULL, pending INTEGER NOT NULL, charged INTEGER NOT NULL)',
 'blocks':'CREATE TABLE blocks(account TEXT NOT NULL, sha TEXT NOT NULL, meta BLOB NOT NULL CHECK(length(meta)<=4096), packed BLOB NOT NULL CHECK(length(packed)<=16384), PRIMARY KEY(account,sha))',
 'recipes':f'CREATE TABLE recipes(account TEXT NOT NULL, sha TEXT NOT NULL, meta BLOB NOT NULL CHECK(length(meta)<=4096), content BLOB NOT NULL CHECK(length(content)<={codec.HEADER.size+codec.MAX_REFS*codec.REF.size}), PRIMARY KEY(account,sha))',
 'bindings':'CREATE TABLE bindings(ref TEXT PRIMARY KEY, account TEXT NOT NULL, run TEXT NOT NULL, fence INTEGER NOT NULL CHECK(fence>0), recipe_sha TEXT NOT NULL, envelope BLOB NOT NULL CHECK(length(envelope)<=4096), reserved INTEGER NOT NULL CHECK(reserved>0 AND reserved<=4096), UNIQUE(run,fence), FOREIGN KEY(account,recipe_sha) REFERENCES recipes(account,sha))',
 'receipts':'CREATE TABLE receipts(ref TEXT PRIMARY KEY REFERENCES bindings(ref), content BLOB NOT NULL CHECK(length(content)<=4096))',
 'fixture_ledger':'CREATE TABLE fixture_ledger(run TEXT PRIMARY KEY, ref TEXT NOT NULL UNIQUE REFERENCES receipts(ref), result_sha TEXT NOT NULL)',
}
for table in tuple(DDL):
 for action in ('UPDATE','DELETE'):
  name=table+'_no_'+action.lower();DDL[name]=f"CREATE TRIGGER {name} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,'isolated immutable'); END"
class Rejected(ValueError):pass
def require(value,reason):
 if not value:raise Rejected(reason)
def sha(raw):return codec.sha(raw)
def bounded(value):return inputs.encode(value)
def hash_value(value):return sha(bounded(value))
def identity(raw,result_sha):
 require(type(raw) is bytes and 0<len(raw)<=inputs.MAX_BYTES,'DOCUMENT_SIZE')
 doc=inputs.decode(raw);unique.arguments(doc)
 require(type(result_sha) is str and len(result_sha)==64 and all(c in '0123456789abcdef' for c in result_sha),'RESULT_SHA')
 return {'authority':AUTHORITY,'input_contract':unique.CONTRACT,'scope':doc['scope'],'document_sha256':sha(raw),
         'source_sha256':hash_value(doc['provenance']),'parent_sha256':hash_value(doc['parent']),
         'trade_date':doc['input']['session_date'],'result_sha256':result_sha}
def expected_shape(expected):
 require(type(expected) is dict and set(expected)=={'authority','input_contract','scope','document_sha256','source_sha256','parent_sha256','trade_date','result_sha256'},'EXPECTATION')
 require(expected['authority']==AUTHORITY and expected['input_contract']==unique.CONTRACT,'EXPECTATION_VERSION')
 inputs.validate_scope(expected['scope'])
 require(type(expected['trade_date']) is str and len(expected['trade_date'])==10,'DATE')
 for key in ('document_sha256','source_sha256','parent_sha256','result_sha256'):
  value=expected[key];require(type(value) is str and len(value)==64 and all(c in '0123456789abcdef' for c in value),'EXPECTATION_SHA')
def source_check(verifier,expected,stage):
 require(callable(verifier) and verifier(expected,stage) is True,'SOURCE_NOT_VERIFIED')
def receipt(ref,expected):
 return bounded({'contract':CONTRACT,'ref':ref,'scope':expected['scope'],'document_sha256':expected['document_sha256'],'result_sha256':expected['result_sha256'],'real_forward_days':0})
def rows(c,table):return [tuple(r) for r in c.execute('SELECT * FROM '+table+' ORDER BY 1')]
class Archive:
 @classmethod
 def create(cls,path,legacy):
  path=Path(path).absolute();require(path.parent.resolve().is_relative_to('/tmp') and not path.is_symlink(),'PRIVATE_TMP_ONLY')
  require(type(legacy) is dict and set(legacy)==set(LEGACY),'LEGACY_ALL_VERSIONS_REQUIRED')
  for row in legacy.values():
   require(type(row) is dict and set(row)=={'bindings','pending','charged'} and all(type(n) is int and n>=0 for n in row.values()),'LEGACY_USAGE')
  fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd);obj=cls(path)
  with obj.tx(check=False) as c:
   for sql in DDL.values():c.execute(sql)
   for version in LEGACY:c.execute('INSERT INTO legacy_usage VALUES(?,?,?,?)',(version,legacy[version]['bindings'],legacy[version]['pending'],legacy[version]['charged']))
   obj.schema(c)
  return obj
 def __init__(self,path):
  self.path=Path(path).absolute();require(not self.path.is_symlink() and self.path.resolve(strict=True).is_relative_to('/tmp'),'PRIVATE_TMP_ONLY')
 @contextmanager
 def tx(self,*,check=True):
  c=sqlite3.connect(self.path.as_uri()+'?mode=rw',uri=True,timeout=10,isolation_level=None);c.row_factory=sqlite3.Row
  c.execute('PRAGMA foreign_keys=ON');c.execute('PRAGMA synchronous=FULL')
  try:
   c.execute('BEGIN IMMEDIATE')
   if check:self.schema(c)
   yield c;c.execute('COMMIT')
  except BaseException:
   if c.in_transaction:c.execute('ROLLBACK')
   raise
  finally:c.close()
 def schema(self,c):
  found={r['name']:r['sql'] for r in c.execute("SELECT name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")}
  require(found==DDL,'SCHEMA')
 def capacity(self,c):
  legacy={r['contract']:{k:r[k] for k in ('bindings','pending','charged')} for r in c.execute('SELECT * FROM legacy_usage')}
  require(set(legacy)==set(LEGACY) and all(type(v) is int and v>=0 for r in legacy.values() for v in r.values()),'LEGACY_USAGE')
  blocks=c.execute('SELECT coalesce(sum(length(meta)+length(packed)),0) FROM blocks').fetchone()[0]
  recipes=c.execute('SELECT coalesce(sum(length(meta)+length(content)),0) FROM recipes').fetchone()[0]
  count,envelopes,reserved=c.execute('SELECT count(*),coalesce(sum(length(envelope)),0),coalesce(sum(reserved),0) FROM bindings').fetchone()
  committed,stored=c.execute('SELECT count(*),coalesce(sum(length(content)),0) FROM receipts').fetchone();require(stored<=reserved,'RECEIPT_METER')
  prior_count=sum(r['bindings'] for r in legacy.values());pending=sum(r['pending'] for r in legacy.values());prior_bytes=sum(r['charged'] for r in legacy.values())
  base=blocks+recipes+envelopes
  return {'contract':CONTRACT,'legacy':legacy,'bindings':count,'committed':committed,'blocks_bytes':blocks,'recipes_bytes':recipes,'envelopes_bytes':envelopes,
          'reserved_receipt_bytes':reserved,'stored_receipt_bytes':stored,'charged_bytes':base+reserved,'stored_bytes':base+stored,
          'shared_bindings':prior_count+count,'pending_legacy':pending,'shared_charged_bytes':prior_bytes+base+reserved,
          'max_bindings':MAX_BINDINGS,'max_bytes':MAX_BYTES,'real_forward_days':0,'production_eligible':False}
 def quota(self,c):
  q=self.capacity(c);require(q['shared_bindings']+q['pending_legacy']<=MAX_BINDINGS,'SHARED_BINDING_BUDGET');require(q['shared_charged_bytes']<=MAX_BYTES,'SHARED_BYTE_BUDGET');return q
 def stats(self):
  with self.tx() as c:return self.capacity(c)
 def fingerprint(self):
  with self.tx() as c:return {n:sha(json.dumps(rows(c,n),default=lambda v:v.hex(),sort_keys=True).encode()) for n in DDL if not n.endswith(('_no_update','_no_delete'))}
 def _load(self,c,ref,expected):
  expected_shape(expected);scope=expected['scope']
  row=c.execute('SELECT * FROM bindings WHERE ref=?',(ref,)).fetchone();require(row is not None,'MISSING_BINDING')
  require((row['account'],row['run'],row['fence'])==(scope['account_id'],scope['run_id'],scope['fence']),'SCOPE')
  require(type(row['envelope']) is bytes and len(row['envelope'])<=4096,'ENVELOPE_SIZE')
  wanted={'contract':CONTRACT,'expected':expected,'recipe_sha256':row['recipe_sha']}
  require(row['envelope']==bounded(wanted) and ref==PREFIX+sha(row['envelope']) and row['reserved']==len(receipt(ref,expected)),'ENVELOPE_BINDING')
  recipe=c.execute('SELECT length(content) AS size FROM recipes WHERE account=? AND sha=?',(row['account'],row['recipe_sha'])).fetchone()
  require(recipe is not None and codec.HEADER.size<=recipe['size']<=codec.HEADER.size+codec.MAX_REFS*codec.REF.size,'RECIPE_SIZE')
  meta,body=c.execute('SELECT meta,content FROM recipes WHERE account=? AND sha=?',(row['account'],row['recipe_sha'])).fetchone()
  require(type(body) is bytes and sha(body)==row['recipe_sha'] and meta==bounded({'contract':CONTRACT,'account':row['account'],'sha256':row['recipe_sha']}),'RECIPE_SHA')
  magic,size,digest,count=codec.HEADER.unpack_from(body)
  require(magic==codec.MAGIC and 0<size<=inputs.MAX_BYTES and 0<count<=codec.MAX_REFS and len(body)==codec.HEADER.size+count*codec.REF.size,'RECIPE_HEADER')
  refs=[];total=0
  for i in range(count):
   key,length=codec.REF.unpack_from(body,codec.HEADER.size+i*codec.REF.size);total+=length
   require(0<length<=codec.MAX_BLOCK and total<=inputs.MAX_BYTES,'EXPANSION');refs.append((key.hex(),length))
  require(total==size and digest.hex()==expected['document_sha256'],'RECIPE_DOCUMENT')
  pieces=[]
  for key,length in refs:
   record=c.execute('SELECT length(meta),length(packed) FROM blocks WHERE account=? AND sha=?',(row['account'],key)).fetchone()
   require(record is not None and 0<record[0]<=4096 and 0<record[1]<=codec.MAX_BLOCK,'BLOCK_SIZE')
   meta,packed=c.execute('SELECT meta,packed FROM blocks WHERE account=? AND sha=?',(row['account'],key)).fetchone()
   raw=codec.unpack(row['account'],key,meta,packed,contract=CONTRACT);require(len(raw)==length,'REFERENCE_LENGTH');pieces.append(raw)
  raw=b''.join(pieces);require(len(raw)==size and sha(raw)==expected['document_sha256'],'WHOLE_DOCUMENT')
  require(identity(raw,expected['result_sha256'])==expected,'DOCUMENT_BINDING');return raw
 def read(self,ref,expected,verifier):
  with self.tx() as c:
   source_check(verifier,expected,'read');raw=self._load(c,ref,expected);source_check(verifier,expected,'read_final');return raw
 def reserve(self,raw,expected,verifier,checkpoint=lambda stage:None):
  expected_shape(expected);require(identity(raw,expected['result_sha256'])==expected,'DOCUMENT_BINDING')
  account=expected['scope']['account_id'];recipe,blocks=codec.prepare(account,raw,contract=CONTRACT);recipe_sha=sha(recipe)
  envelope=bounded({'contract':CONTRACT,'expected':expected,'recipe_sha256':recipe_sha});require(len(envelope)<=4096,'ENVELOPE_SIZE')
  ref=PREFIX+sha(envelope);reserved=len(receipt(ref,expected));scope=expected['scope']
  with self.tx() as c:
   source_check(verifier,expected,'reserve');old=c.execute('SELECT ref FROM bindings WHERE run=? AND fence=?',(scope['run_id'],scope['fence'])).fetchone()
   if old:
    require(old['ref']==ref and self._load(c,ref,expected)==raw,'REBIND');self.quota(c);source_check(verifier,expected,'reserve_final');return ref
   q=self.quota(c);require(q['shared_bindings']+q['pending_legacy']<MAX_BINDINGS,'SHARED_BINDING_BUDGET')
   for key,(meta,packed) in blocks.items():
    old=c.execute('SELECT meta,packed FROM blocks WHERE account=? AND sha=?',(account,key)).fetchone()
    if old:require(codec.unpack(account,key,old['meta'],old['packed'],contract=CONTRACT)==codec.unpack(account,key,meta,packed,contract=CONTRACT),'BLOCK_CONFLICT')
    else:c.execute('INSERT INTO blocks VALUES(?,?,?,?)',(account,key,meta,packed))
   checkpoint('blocks')
   meta=bounded({'contract':CONTRACT,'account':account,'sha256':recipe_sha});old=c.execute('SELECT meta,content FROM recipes WHERE account=? AND sha=?',(account,recipe_sha)).fetchone()
   if old:require(tuple(old)==(meta,recipe),'RECIPE_CONFLICT')
   else:c.execute('INSERT INTO recipes VALUES(?,?,?,?)',(account,recipe_sha,meta,recipe))
   c.execute('INSERT INTO bindings VALUES(?,?,?,?,?,?,?)',(ref,account,scope['run_id'],scope['fence'],recipe_sha,envelope,reserved))
   checkpoint('binding');self.quota(c);require(self._load(c,ref,expected)==raw,'EXACT_RECONSTRUCTION');source_check(verifier,expected,'reserve_final');return ref
 def commit(self,ref,expected,verifier,checkpoint=lambda stage:None):
  with self.tx() as c:
   source_check(verifier,expected,'commit');self._load(c,ref,expected);content=receipt(ref,expected)
   existing=c.execute('SELECT content FROM receipts WHERE ref=?',(ref,)).fetchone()
   if existing:
    require(existing[0]==content,'COMMIT_CONFLICT')
    require(tuple(c.execute('SELECT ref,result_sha FROM fixture_ledger WHERE run=?',(expected['scope']['run_id'],)).fetchone() or ())==(ref,expected['result_sha256']),'LEDGER_CONFLICT')
    self.quota(c);source_check(verifier,expected,'commit_final');return 'EXISTING'
   c.execute('INSERT INTO receipts VALUES(?,?)',(ref,content));checkpoint('receipt')
   c.execute('INSERT INTO fixture_ledger VALUES(?,?,?)',(expected['scope']['run_id'],ref,expected['result_sha256']));checkpoint('ledger')
   self.quota(c);source_check(verifier,expected,'commit_final');return 'COMMITTED'
