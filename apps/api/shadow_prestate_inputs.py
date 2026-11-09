"""Independent bounded prestate + committed segmented-result reference archive.

Only new managed synthetic accounts. The API reauthenticates full parents on
EVERY read/publication; worker authority remains the existing READY/GO binding.
No automatic migration, recovery, cross-request memo or external data authority.
"""
import json
import os
import sys
import threading
import zlib

from . import shadow_inputs as inputs, shadow_unique_inputs as unique
from . import shadow_parent_chain as chain, shadow_prestate_compute as prestate
from . import shadow_segmented_result as segments
from .core import digest

CONTRACT = 'FROZEN_PRESTATE_REF_V1'
PREFIX = 'spr1_'
MAPPING = 'COMPACT_PRESTATE_COMMITTED_SEGMENTS_V1'
DOCS = 'shadow_prestate_documents_v1'
BINDINGS = 'shadow_prestate_bindings_v1'
COMMITS = 'shadow_prestate_commits_v1'
MAX_BINDINGS = 64
MAX_STORED_BYTES = 16 * 1024 * 1024
SERIALIZED_HANDOFF = 'SERIALIZED_V1'
DIRECT_HANDOFF = 'DIRECT_SYNTHETIC_V1'
DDL = {
    DOCS: f"CREATE TABLE {DOCS}(account TEXT NOT NULL,sha TEXT NOT NULL,raw_bytes INTEGER NOT NULL CHECK(raw_bytes BETWEEN 1 AND 2097152),packed BLOB NOT NULL CHECK(typeof(packed)='blob' AND length(packed) BETWEEN 1 AND 2097152),PRIMARY KEY(account,sha))",
    BINDINGS: f'CREATE TABLE {BINDINGS}(ref TEXT PRIMARY KEY,run_id TEXT NOT NULL REFERENCES shadow_daily_runs(id),fence INTEGER NOT NULL CHECK(fence>0),account TEXT NOT NULL,doc_sha TEXT NOT NULL,receipt_bytes INTEGER NOT NULL CHECK(receipt_bytes BETWEEN 1 AND 4096),UNIQUE(run_id,fence),FOREIGN KEY(account,doc_sha) REFERENCES {DOCS}(account,sha))',
    COMMITS: f'CREATE TABLE {COMMITS}(run_id TEXT PRIMARY KEY REFERENCES shadow_daily_runs(id),ref TEXT NOT NULL UNIQUE REFERENCES {BINDINGS}(ref),content BLOB NOT NULL CHECK(typeof(content)=\'blob\' AND length(content)<=4096))',
}
for table in tuple(DDL):
    for action in ('UPDATE','DELETE'):
        DDL[table+'_no_'+action.lower()]=f"CREATE TRIGGER {table}_no_{action.lower()} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,'prestate input immutable'); END"


def require(ok, code):
    if not ok: inputs.reject('PRESTATE_REF_'+code)


def selected(config):return config.get('input_capture')==CONTRACT


def require_mode(s):
    require(s['content']['config'].get('parent_handoff',SERIALIZED_HANDOFF) in
            (SERIALIZED_HANDOFF,DIRECT_HANDOFF),'HANDOFF_MODE')
    require(selected(s['content']['config']) and segments.enabled(s),'MODE')
    prestate.require_mode(s)


def handoff_mode(s):
    """Frozen strategy choice only; missing old field preserves serialized mode."""
    mode=s['content']['config'].get('parent_handoff',SERIALIZED_HANDOFF)
    require(mode in (SERIALIZED_HANDOFF,DIRECT_HANDOFF),'HANDOFF_MODE')
    if mode==DIRECT_HANDOFF:require_mode(s)
    return mode


def schema(c, *, create=False):
    require(c.in_transaction,'TRANSACTION')
    found={r[0]:r[1] for r in c.execute('SELECT name,sql FROM sqlite_master') if r[0] in DDL}
    if not found and create:
        for sql in DDL.values():c.execute(sql)
        found=DDL
    require(found==DDL,'SCHEMA')


def receipt(run,ref,sha):
    return inputs.encode({'contract':CONTRACT,'run_id':run,'input_ref':ref,'result_sha256':sha,'real_forward_days':0})


def receipt_size(run):return len(receipt(run,PREFIX+'0'*64,'0'*64))


def capacity(c, *, replacing_account=None, proposed_sessions=0, consuming_run=None):
    from .shadow_runtime import strategy
    present=bool(c.execute('SELECT 1 FROM sqlite_master WHERE name IN ('+','.join('?' for _ in DDL)+')',tuple(DDL)).fetchone())
    count=stored=reserved=actual=committed=0;covered=set()
    if present:
        schema(c)
        count,reserved=c.execute(f'SELECT count(*),coalesce(sum(receipt_bytes),0) FROM {BINDINGS}').fetchone()
        # All text/blob columns plus fixed-width INTEGER reservations. Receipts
        # reserve their final row keys as well as actual canonical body bytes.
        stored=c.execute(f'SELECT coalesce(sum(length(CAST(account AS BLOB))+length(CAST(sha AS BLOB))+8+length(packed)),0) FROM {DOCS}').fetchone()[0]
        stored+=c.execute(f'SELECT coalesce(sum(length(CAST(ref AS BLOB))+length(CAST(run_id AS BLOB))+length(CAST(account AS BLOB))+length(CAST(doc_sha AS BLOB))+16+length(CAST(run_id AS BLOB))+length(CAST(ref AS BLOB))),0) FROM {BINDINGS}').fetchone()[0]
        committed,actual=c.execute(f'SELECT count(*),coalesce(sum(length(content)),0) FROM {COMMITS}').fetchone()
        covered={tuple(r) for r in c.execute(f'SELECT DISTINCT r.strategy_id,r.trade_date FROM {BINDINGS} b JOIN shadow_daily_runs r ON r.id=b.run_id')}
    if consuming_run:
        row=c.execute('SELECT strategy_id,trade_date FROM shadow_daily_runs WHERE id=?',(consuming_run,)).fetchone()
        require(row is not None,'SCOPE');covered.add(tuple(row))
    pending=proposed_sessions
    for row in c.execute('SELECT id,account_id FROM shadow_strategies WHERE active=1'):
        s=strategy(c,row['id'],hydrate=False)
        if not selected(s['content']['config']) or row['account_id']==replacing_account:continue
        require_mode(s);require(present,'SCHEMA')
        pending+=sum((s['id'],day) not in covered for day in chain._dates(s))
    require(actual<=reserved,'RECEIPT_ACCOUNTING')
    return {'contract':CONTRACT,'archive_schema':'PRESENT' if present else 'ABSENT','used_bindings':count,
            'charged_content_bytes':stored+reserved,'pending_first_attempts':pending,'committed_runs':committed,
            'single_document_bytes':inputs.MAX_BYTES,'real_forward_days':0}


def _arguments(c,doc,*,budget=None,_handoff=None):
    require(type(doc) is dict and set(doc)=={'contract','mapping','scope','provenance','parent','input','parent_result_ref'},'DOCUMENT')
    require(doc['contract']==CONTRACT and doc['mapping']==MAPPING,'CONTRACT')
    inputs.validate_scope(doc['scope'])
    from .shadow_runtime import strategy
    s=strategy(c,doc['scope']['strategy_id'],hydrate=False);require_mode(s)
    require(s['account_id']==doc['scope']['account_id'],'SCOPE')
    body=doc['input'];parent=doc['parent'];ref=doc['parent_result_ref']
    require(type(body) is dict and set(body)==prestate.compact_keys(doc['scope']['operation']),'INPUT_FIELDS')
    if parent is None:
        require(ref is None and body['previous'] is None,'GENESIS');full=None
    else:
        require(type(parent) is dict and set(parent)==chain.PARENT_KEYS and type(ref) is dict,'PARENT')
        require(parent['account_id']==s['account_id'] and parent['strategy_id']==s['id']
                and parent['run_id']!=doc['scope']['run_id'] and parent['trade_date']<body['session_date'],'PARENT_SCOPE')
        row=unique._row(c,parent['run_id'],budget or chain.Budget())
        require(row['status'] in chain.TERMINAL and row['account_id']==s['account_id'] and row['strategy_id']==s['id'],'PARENT_STATUS')
        data=json.loads(row['content'])
        require(inputs.encode(data.get('result_ref'))==inputs.encode(ref),'PARENT_REFERENCE')
        full=segments.load(c,s,row,budget=budget)
        public=inputs.public_result(full)
        require(parent==chain._identity(row,data,public),'PARENT_IDENTITY')
        verify_commit(c,row['id'],data['decision_input_ref'],digest(public))
        require(inputs.encode(body['previous'])==inputs.encode(prestate.projection(full,segmented=True)),'PROJECTION')
    # Rebuild the legacy call byte-for-byte for original reservation and audit;
    # no complete 2MiB encoding is attempted on this independent contract.
    old={k:doc[k] for k in ('scope','provenance','parent')}
    old.update(contract=unique.CONTRACT,mapping=unique.MAPPING,input={**body,'previous':full})
    payload=unique.arguments(old)
    if _handoff is not None and parent is not None:
        _handoff.remember(c,s,row,public,budget)
    return payload


def read(c,ref,expected,*,budget=None,_handoff=None):
    schema(c);inputs.validate_scope(expected)
    require(type(ref) is str and ref.startswith(PREFIX) and len(ref)==len(PREFIX)+64,'REFERENCE')
    row=c.execute(f'SELECT b.*,d.raw_bytes,length(d.packed) AS packed_bytes FROM {BINDINGS} b JOIN {DOCS} d ON d.account=b.account AND d.sha=b.doc_sha WHERE b.ref=?',(ref,)).fetchone()
    require(row is not None and (row['run_id'],row['fence'],row['account'],row['receipt_bytes'])==
            (expected['run_id'],expected['fence'],expected['account_id'],receipt_size(expected['run_id']))
            and ref==PREFIX+row['doc_sha'],'BINDING')
    require(0<row['raw_bytes']<=inputs.MAX_BYTES and 0<row['packed_bytes']<=inputs.MAX_BYTES,'BOUNDS')
    if budget is not None:budget.nodes+=1;budget.charge(row['raw_bytes']+row['packed_bytes'],1)
    packed=c.execute(f'SELECT packed FROM {DOCS} WHERE account=? AND sha=?',(row['account'],row['doc_sha'])).fetchone()[0]
    require(type(packed) is bytes and len(packed)==row['packed_bytes'],'BOUNDS')
    try:
        dec=zlib.decompressobj();raw=dec.decompress(packed,row['raw_bytes']+1)
        require(len(raw)==row['raw_bytes'] and dec.eof and not dec.unused_data and not dec.unconsumed_tail,'STREAM')
    except zlib.error:inputs.reject('PRESTATE_REF_STREAM')
    require(digest(raw)==row['doc_sha'],'DOCUMENT_SHA');doc=inputs.decode(raw)
    require(doc.get('scope')==expected,'SCOPE')
    payload=_arguments(c,doc,budget=budget,_handoff=_handoff)
    if budget is not None:budget.charge()
    return payload,{**expected,**doc['provenance'],'contract':CONTRACT,'payload_sha256':digest(raw),
                    'parent_chain':{'contract':CONTRACT,'parent':doc['parent']}}


def store(c,doc):
    from .shadow_packed_inputs import require_capacity
    schema(c);full=doc['input']['previous'];parent=doc['parent'];ref=None
    if full is not None:
        row=chain._row(c,parent['run_id']);ref=json.loads(row['content']).get('result_ref')
        require(type(ref) is dict and ref.get('full_sha256')==digest(segments.encode(full)),'FULL_PARENT_BYTES')
    compact={**doc,'contract':CONTRACT,'mapping':MAPPING,'parent_result_ref':ref,
             'input':{**doc['input'],'previous':prestate.projection(full,segmented=True)}}
    raw=inputs.encode(compact);sha=digest(raw);key=PREFIX+sha;scope=doc['scope'];account=scope['account_id']
    _arguments(c,compact)
    old=c.execute(f'SELECT ref FROM {BINDINGS} WHERE run_id=? AND fence=?',(scope['run_id'],scope['fence'])).fetchone()
    if old:
        require(old[0]==key,'REBIND');read(c,key,scope);require_capacity(c);return key
    packed=zlib.compress(raw,6);require(0<len(packed)<=inputs.MAX_BYTES,'PACKED_BOUNDS')
    found=c.execute(f'SELECT raw_bytes,packed FROM {DOCS} WHERE account=? AND sha=?',(account,sha)).fetchone()
    require(found is None or tuple(found)==(len(raw),packed),'DOCUMENT_CONFLICT')
    reserved=receipt_size(scope['run_id'])
    added=2*len(key.encode())+2*len(scope['run_id'].encode())+len(account.encode())+len(sha)+16+reserved
    if found is None:added+=len(account.encode())+len(sha)+8+len(packed)
    require_capacity(c,consuming_run=scope['run_id'],adding_bindings=1,adding_bytes=added)
    if found is None:c.execute(f'INSERT INTO {DOCS} VALUES(?,?,?,?)',(account,sha,len(raw),packed))
    c.execute(f'INSERT INTO {BINDINGS} VALUES(?,?,?,?,?,?)',(key,scope['run_id'],scope['fence'],account,sha,reserved))
    value,_=read(c,key,scope);require(digest(value)==digest(unique.arguments(doc)),'EXACT_RECONSTRUCTION')
    return key


def commit(c,run,ref,sha):
    from .shadow_packed_inputs import require_capacity
    schema(c);raw=receipt(run,ref,sha)
    row=c.execute(f'SELECT run_id,receipt_bytes FROM {BINDINGS} WHERE ref=?',(ref,)).fetchone()
    require(row is not None and tuple(row)==(run,len(raw)),'RECEIPT_RESERVATION')
    require_capacity(c);c.execute(f'INSERT INTO {COMMITS} VALUES(?,?,?)',(run,ref,raw))


def verify_commit(c,run,ref,sha):
    schema(c);row=c.execute(f'SELECT ref,content FROM {COMMITS} WHERE run_id=?',(run,)).fetchone()
    require(row is not None and tuple(row)==(ref,receipt(run,ref,sha)),'COMMIT')


def validate_attempt(s,row,data,payload,env):
    require(not data.get('retry_authorization') and not env.get('source_ref'),'RETRY_UNSUPPORTED')


def _public(c,row,data,*,budget=None):return unique._public(c,row,data,_archive=sys.modules[__name__],budget=budget)
def _node(c,s,row,budget):return unique._node(c,s,row,budget,_archive=sys.modules[__name__])
class _ParentHandoff:
    """One traversal, at most two immutable public projections, consumed once.

    Full parent bytes were already reconstructed by _arguments. Only its public
    projection is needed by the following node's _public. No input, source,
    receipt, authorization or ancestor-complete verdict is cached here.
    """
    CONTRACT=CONTRACT
    COMMITS=COMMITS
    require_mode=staticmethod(require_mode)
    schema=staticmethod(schema)
    validate_attempt=staticmethod(validate_attempt)
    verify_commit=staticmethod(verify_commit)

    def __init__(self,c,s,budget):
        require(c.in_transaction,'HANDOFF_TRANSACTION')
        self.connection=c;self.strategy_sha=s['sha'];self.budget=budget
        self.changes=c.total_changes
        self.schema_version=c.execute('PRAGMA schema_version').fetchone()[0]
        self.pending={};self.closed=False

    def check(self,c,budget):
        require(not self.closed and c is self.connection and budget is self.budget
                and c.in_transaction and c.total_changes==self.changes
                and c.execute('PRAGMA schema_version').fetchone()[0]==self.schema_version,'HANDOFF_CONTEXT')

    def remember(self,c,s,row,public,budget):
        self.check(c,budget)
        require(s['sha']==self.strategy_sha and row['id'] not in self.pending
                and len(self.pending)<2,'HANDOFF_SCOPE')
        raw=segments.encode(public)
        budget.charge(len(raw))  # additional canonical projection serialization
        require(sum(len(item[1]) for item in self.pending.values())+len(raw)<=2*segments.MAX_BYTES,'HANDOFF_BOUNDS')
        self.pending[row['id']]=(unique._history_identity(row),raw)

    def read(self,c,ref,expected,*,budget=None):
        self.check(c,budget)
        return read(c,ref,expected,budget=budget,_handoff=self)

    def _public(self,c,row,data,*,budget=None):
        self.check(c,budget)
        item=self.pending.pop(row['id'],None)
        if item is None:return _public(c,row,data,budget=budget)
        from .shadow_runtime import strategy
        s=strategy(c,row['strategy_id'],hydrate=False)
        require(s['sha']==self.strategy_sha and unique._history_identity(row)==item[0]
                and segments.enabled(s),'HANDOFF_IDENTITY')
        raw=item[1]
        # Charge the repeated projection decoding work. Only the absent second
        # SQL/block read and full-history decompression disappear from the bill.
        budget.charge(len(raw))
        require(digest(raw)==data.get('result_ref',{}).get('public_sha256'),'HANDOFF_SHA')
        public=segments.decode(raw)
        result=unique._check_public(c,row,data,public,segmented=True,_archive=self,budget=budget)
        budget.charge();return result

    def close(self):
        self.pending.clear();self.closed=True


class _DirectParentHandoff(_ParentHandoff):
    """Opt-in private, synchronous transfer; no persisted/cross-call proof.

    Only _arguments supplies these projections of fully checked <=3MiB results.
    At most two are retained. Values share mutable nested objects: consume-time
    canonical/hash checks and the complete original parent-edge checks remain.
    No callback or transaction restart is allowed within this fixed read graph;
    in_transaction/data_version are not reliable transaction-generation fences.
    """
    def __init__(self,c,s,budget):
        require(handoff_mode(s)==DIRECT_HANDOFF,'DIRECT_NOT_SELECTED')
        super().__init__(c,s,budget)
        self.owner=(os.getpid(),threading.get_ident())
        self.data_version=c.execute('PRAGMA data_version').fetchone()[0]

    def check(self,c,budget):
        require(self.owner==(os.getpid(),threading.get_ident()),'DIRECT_OWNER')
        super().check(c,budget)
        require(c.execute('PRAGMA data_version').fetchone()[0]==self.data_version,'DIRECT_DATA_VERSION')

    def remember(self,c,s,row,public,budget):
        self.check(c,budget)
        require(s['sha']==self.strategy_sha and row['id'] not in self.pending
                and len(self.pending)<2 and type(public) is dict,'HANDOFF_SCOPE')
        self.pending[row['id']]=(unique._history_identity(row),public)

    def _public(self,c,row,data,*,budget=None):
        self.check(c,budget)
        item=self.pending.pop(row['id'],None)
        if item is None:return _public(c,row,data,budget=budget)
        from .shadow_runtime import strategy
        s=strategy(c,row['strategy_id'],hydrate=False)
        require(s['sha']==self.strategy_sha and unique._history_identity(row)==item[0]
                and segments.enabled(s),'HANDOFF_IDENTITY')
        manifest,_=segments._record(c,s,row,budget=budget);public=item[1]
        # Exactly one bounded encoding is performed here and fully charged.
        # Only the old early encode and later decode actually disappear.
        raw=segments.encode(public);budget.charge(len(raw))
        require(digest(raw)==manifest['public_sha256']==data.get('result_ref',{}).get('public_sha256'),'HANDOFF_SHA')
        value=unique._check_public(c,row,data,public,segmented=True,_archive=self,budget=budget)
        budget.charge();return value


def _verify(c,s,row,*,admission_var=None,budget=None,history_rows=None):
    budget=chain.Budget() if budget is None else budget
    collected=history_rows is not None
    selected_handoff=_DirectParentHandoff if handoff_mode(s)==DIRECT_HANDOFF else _ParentHandoff
    handoff=selected_handoff(c,s,budget)
    try:
        value=unique.for_run(c,s,row,admission_var=admission_var,_archive=handoff,_budget=budget,
                             _reuse_public=True,_collect_verified=collected)
        require(not handoff.pending,'HANDOFF_UNCONSUMED')
    finally:handoff.close()
    if collected:
        value,verified=value
        # Match order AND count: even a valid older head, detached terminal or
        # a different current fence/content cannot certify this whole history.
        require(verified==tuple(unique._history_identity(r) for r in history_rows),'HISTORY_COVERAGE')
    # Verify original business commit event chain too, without recursive
    # check_history -> input -> check_history calls or cross-request caching.
    sizes=c.execute('SELECT count(*),coalesce(sum(length(CAST(data AS BLOB))),0),coalesce(max(length(CAST(data AS BLOB))),0) FROM shadow_events WHERE account_id=?',(s['account_id'],)).fetchone()
    require(sizes[0]<=4096 and sizes[2]<=16384,'EVENT_BOUNDS');budget.charge(sizes[1],sizes[0])
    previous='GENESIS';commits={}
    for event in c.execute('SELECT * FROM shadow_events WHERE account_id=? ORDER BY seq',(s['account_id'],)):
        body={k:event[k] for k in ('account_id','at','kind','previous_sha')};body['data']=json.loads(event['data'])
        require(event['previous_sha']==previous and digest(body)==event['sha'],'EVENT_CHAIN');previous=event['sha']
        if event['kind'] in ('DAILY_RUN_COMMITTED','GAP_RECOVERY_COMMITTED'):
            item=body['data'];require(item['run_id'] not in commits,'EVENT_DUPLICATE');commits[item['run_id']]=(event['kind'],item)
    for prior in c.execute("SELECT * FROM shadow_daily_runs WHERE account_id=? AND strategy_id=?",(s['account_id'],s['id'])):
        if prior['status'] not in chain.TERMINAL:
            require(prior['id'] not in commits,'UNCOMMITTED_EVENT');continue
        data=json.loads(prior['content']);ref=data.get('result_ref');entry=commits.get(prior['id'])
        expected='DAILY_RUN_COMMITTED' if prior['status']=='COMPLETED' else 'GAP_RECOVERY_COMMITTED'
        require(type(ref) is dict and entry is not None and entry[0]==expected and entry[1]['fence']==prior['fence']
                and entry[1]['result_sha256']==ref.get('public_sha256'),'COMMIT_EVENT')
    budget.charge();return value


def for_run(c,s,row,*,admission_var=None):
    return _verify(c,s,row,admission_var=admission_var)


def verify_history(c,s):
    """One synchronous transaction, exact terminal coverage; no retained cache.

    The old per-row verify_existing receipt check also runs inside each visited
    node's _public: full result bytes and archive.verify_commit are both checked.
    Source admission outside check_history and publication verification remain
    separate fresh checks; this function grants neither of those authorities.
    """
    require(c.in_transaction,'HISTORY_TRANSACTION');require_mode(s);schema(c)
    budget=chain.Budget()
    sizes=c.execute("SELECT count(*),coalesce(sum(length(CAST(content AS BLOB))),0),coalesce(max(length(CAST(content AS BLOB))),0) FROM shadow_daily_runs WHERE strategy_id=? AND status IN ('COMPLETED','RECONCILED_MISSING')",(s['id'],)).fetchone()
    require(0<sizes[0]<=chain.MAX_NODES and sizes[2]<=chain.MAX_RUN_BYTES,'HISTORY_BOUNDS')
    # Charge this extra current-row query too, before fetching/hashing content.
    budget.charge(sizes[1],sizes[0])
    rows=c.execute("SELECT * FROM shadow_daily_runs WHERE strategy_id=? AND status IN ('COMPLETED','RECONCILED_MISSING') ORDER BY trade_date DESC,id DESC",(s['id'],)).fetchall()
    require(len(rows)==sizes[0],'HISTORY_CHANGED')
    _verify(c,s,rows[0],budget=budget,history_rows=rows)


def freeze(c,s,row,fence,data,payload,operation):return unique.freeze(c,s,row,fence,data,payload,operation,_archive=sys.modules[__name__])
