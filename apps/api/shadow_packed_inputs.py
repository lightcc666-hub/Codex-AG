"""Independent, opt-in synthetic archive. Never an authentication/recovery grant.

All calls use the application's existing owner-controlled SQLite transaction.
V1 and V2 primary archives share the old 64 binding / 16 MiB logical budget.
The separate V0 dual audit remains extra; it is not accepted with this mode.
"""
import json
import sys

from . import shadow_packed_audit as codec

CONTRACT='FROZEN_PACKED_V2'
PREFIX='sdp2_'
MAX_BINDINGS=64
MAX_STORED_BYTES=16*1024*1024
CHUNKS='shadow_input_chunks_v2'
RECIPES='shadow_input_recipes_v2'
BINDINGS='shadow_input_bindings_v2'
COMMITS='shadow_input_commits_v2'
DDL={
 CHUNKS:f'CREATE TABLE {CHUNKS}(account TEXT NOT NULL, sha TEXT NOT NULL, meta BLOB NOT NULL CHECK(length(meta)<=4096), packed BLOB NOT NULL CHECK(length(packed)<=16384), PRIMARY KEY(account,sha))',
 RECIPES:f'CREATE TABLE {RECIPES}(account TEXT NOT NULL, sha TEXT NOT NULL, meta BLOB NOT NULL CHECK(length(meta)<=4096), content BLOB NOT NULL CHECK(length(content)<={codec.HEADER.size+codec.MAX_REFS*codec.REF.size}), PRIMARY KEY(account,sha))',
 BINDINGS:f'CREATE TABLE {BINDINGS}(ref TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES shadow_daily_runs(id), fence INTEGER NOT NULL CHECK(fence>0), account TEXT NOT NULL, envelope BLOB NOT NULL CHECK(length(envelope)<=2097152), recipe_sha TEXT NOT NULL, receipt_bytes INTEGER NOT NULL CHECK(receipt_bytes>0 AND receipt_bytes<=4096), UNIQUE(run_id,fence), FOREIGN KEY(account,recipe_sha) REFERENCES {RECIPES}(account,sha))',
 COMMITS:f'CREATE TABLE {COMMITS}(run_id TEXT PRIMARY KEY REFERENCES shadow_daily_runs(id), ref TEXT NOT NULL UNIQUE REFERENCES {BINDINGS}(ref), content BLOB NOT NULL CHECK(length(content)<=4096))',
}
for table in tuple(DDL):
 for action in ('UPDATE','DELETE'):
  name=table+'_no_'+action.lower()
  DDL[name]=f"CREATE TRIGGER {name} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,'packed input immutable'); END"


def fail(code):
    from .shadow_inputs import reject
    reject('V2_'+code)


def require(condition,code):
    if not condition:fail(code)


def require_mode(s):
    from .shadow_compute_wire import selected
    content=s['content'];cfg=content['config']
    require(cfg.get('input_capture')==CONTRACT and sys.platform=='linux'
            and (cfg.get('compute_mode','IN_PROCESS') in ('IN_PROCESS','SESSION_SYNTHETIC') or selected(cfg))
            and cfg.get('packed_archive_check','OFF')=='OFF'
            and content.get('account_mode')=='BACKFILL' and content.get('synthetic') is True,'SYNTHETIC_MODE_REQUIRED')


def schema(c,*,create=False):
    require(c.in_transaction,'TRANSACTION_REQUIRED')
    query='SELECT name,sql FROM sqlite_master WHERE name IN ('+','.join('?' for _ in DDL)+')'
    rows={r['name']:r['sql'] for r in c.execute(query,tuple(DDL))}
    if not rows and create:
        for sql in DDL.values():c.execute(sql)
        rows={r['name']:r['sql'] for r in c.execute(query,tuple(DDL))}
    require(rows==DDL,'SCHEMA')


def capacity(c,*,replacing_account=None,proposed_sessions=0,consuming_run=None):
    from .shadow_runtime import strategy
    present=bool(c.execute('SELECT 1 FROM sqlite_master WHERE name IN ('+','.join('?' for _ in DDL)+') LIMIT 1',tuple(DDL)).fetchone())
    count=blocks=recipes=envelopes=reserved=receipts=committed=0;covered=set()
    if present:
        schema(c)
        blocks=c.execute(f'SELECT coalesce(sum(length(meta)+length(packed)),0) FROM {CHUNKS}').fetchone()[0]
        recipes=c.execute(f'SELECT coalesce(sum(length(meta)+length(content)),0) FROM {RECIPES}').fetchone()[0]
        count,envelopes,reserved=c.execute(f'SELECT count(*),coalesce(sum(length(envelope)),0),coalesce(sum(receipt_bytes),0) FROM {BINDINGS}').fetchone()
        committed,receipts=c.execute(f'SELECT count(*),coalesce(sum(length(content)),0) FROM {COMMITS}').fetchone()
        covered={(r[0],r[1]) for r in c.execute(f'SELECT DISTINCT r.strategy_id,r.trade_date FROM {BINDINGS} b JOIN shadow_daily_runs r ON r.id=b.run_id')}
    if consuming_run is not None:
        row=c.execute('SELECT strategy_id,trade_date FROM shadow_daily_runs WHERE id=?',(consuming_run,)).fetchone()
        require(row is not None,'SCOPE');covered.add(tuple(row))
    plans=0;pending=proposed_sessions
    for row in c.execute('SELECT id,account_id FROM shadow_strategies WHERE active=1'):
        s=strategy(c,row['id'])
        if s['content']['config'].get('input_capture')!=CONTRACT or row['account_id']==replacing_account:continue
        require_mode(s);require(present,'SCHEMA');days=s['content']['scheduled_sessions']
        require(type(days) is list and len(days)==len(set(days)),'PLAN');plans+=1
        pending+=sum((s['id'],day) not in covered for day in days)
    base=blocks+recipes+envelopes
    require(receipts<=reserved,'RECEIPT_ACCOUNTING')
    return {'contract':CONTRACT,'archive_schema':'PRESENT' if present else 'ABSENT','used_bindings':count,
        'charged_content_bytes':base+reserved,'stored_content_bytes':base+receipts,'blocks_bytes':blocks,
        'recipes_bytes':recipes,'envelopes_bytes':envelopes,'reserved_receipt_bytes':reserved,
        'stored_receipt_bytes':receipts,'committed_runs':committed,'active_frozen_plans':plans,
        'pending_first_attempts':pending,'single_input_bytes':2097152,'real_forward_days':0}


def shared_capacity(c,*,replacing_account=None,proposed_contract=None,proposed_sessions=0,consuming_run=None):
    """One authorizing snapshot in the existing write transaction, never a grant."""
    from . import shadow_inputs as v1,shadow_unique_inputs as unique,shadow_unique_packed as compressed,shadow_prestate_inputs as referenced
    require(c.in_transaction,'TRANSACTION_REQUIRED')
    require(proposed_contract in (None,v1.CONTRACT,CONTRACT,unique.CONTRACT,compressed.CONTRACT,referenced.CONTRACT),'CONTRACT')
    first=v1.capacity(c,replacing_account=replacing_account,
        proposed_sessions=proposed_sessions if proposed_contract==v1.CONTRACT else 0,consuming_run=consuming_run)
    second=capacity(c,replacing_account=replacing_account,
        proposed_sessions=proposed_sessions if proposed_contract==CONTRACT else 0,consuming_run=consuming_run)
    third=unique.capacity(c,replacing_account=replacing_account,
        proposed_sessions=proposed_sessions if proposed_contract==unique.CONTRACT else 0,consuming_run=consuming_run)
    fourth=compressed.capacity(c,replacing_account=replacing_account,
        proposed_sessions=proposed_sessions if proposed_contract==compressed.CONTRACT else 0,consuming_run=consuming_run)
    fifth=referenced.capacity(c,replacing_account=replacing_account,
        proposed_sessions=proposed_sessions if proposed_contract==referenced.CONTRACT else 0,consuming_run=consuming_run)
    from . import shadow_result_archive,shadow_segmented_result
    result_audit=shadow_result_archive.capacity(c)
    segmented_result=shadow_segmented_result.capacity(c)
    count=sum(v['used_bindings'] for v in (first,second,third,fourth,fifth));pending=sum(v['pending_first_attempts'] for v in (first,second,third,fourth,fifth))
    charged=first['used_content_bytes']+second['charged_content_bytes']+third['charged_content_bytes']+fourth['charged_content_bytes']+result_audit['charged_content_bytes']
    charged+=segmented_result['charged_content_bytes']+fifth['charged_content_bytes']
    max_count=min(v1.MAX_BINDINGS,MAX_BINDINGS,unique.MAX_BINDINGS,compressed.MAX_BINDINGS);max_bytes=min(v1.MAX_STORED_BYTES,MAX_STORED_BYTES,unique.MAX_STORED_BYTES,compressed.MAX_STORED_BYTES)
    value={'schema_version':'shadow-primary-capacity-v2','scope':'WHOLE_RUNTIME_DATABASE_V1_AND_V2_PRIMARY',
        'max_bindings':max_count,'used_bindings':count,'pending_first_attempts':pending,
        'remaining_bindings':max(0,max_count-count),'unallocated_bindings':max(0,max_count-count-pending),
        'plan_binding_shortfall':max(0,count+pending-max_count),'max_content_bytes':max_bytes,
        'charged_content_bytes':charged,'remaining_content_bytes':max(0,max_bytes-charged),
        'v1':first,'packed_v2':second,'real_forward_days':0,'live_enabled':False,
        'notice':'V1与独立压缩V2主档共用64次/16MiB上限；V2已预留每次结果收据空间，失败尝试不释放。V0双存副本仍另占空间。未来输入未知；次数足够不保证60日。逻辑额度不含页、索引、WAL，不是磁盘硬限额或恢复授权。'}
    if third['archive_schema']=='PRESENT' or proposed_contract==unique.CONTRACT:
        value.update(schema_version='shadow-primary-capacity-v3',scope='WHOLE_RUNTIME_DATABASE_ALL_PRIMARY',unique_v1=third,
            notice='V1、压缩V2和独立唯一输入共用64次/16MiB；失败尝试和预留结果收据均计费。唯一输入全文含元数据仍限2MiB，原样存储不承诺60日；额度不是磁盘硬限制或恢复授权。')
    if fourth['archive_schema']=='PRESENT' or proposed_contract==compressed.CONTRACT:
        value.update(schema_version='shadow-primary-capacity-v4',scope='WHOLE_RUNTIME_DATABASE_ALL_PRIMARY',unique_v1=third,unique_packed_v1=fourth,
            notice='四种冻结主档共用64次/16MiB；压缩唯一输入仍全文限2MiB，块/配方元数据、完整绑定和预留收据均计费，失败尝试保留。仅受管Linux进程内合成补算；不支持持续监督重试。逻辑额度不是磁盘或恢复授权，未证明60日。')
    if result_audit['archive_schema']=='PRESENT':
        value.update(result_audit=result_audit,schema_version='shadow-primary-capacity-v5',
            notice=value['notice']+' 结果CAS核验副本所有列额外计入共享16MiB，另限64条/8MiB，不额外消耗主档次数、不替代完整结果或授予恢复。')
    if segmented_result['archive_schema']=='PRESENT':
        value.update(segmented_result=segmented_result,schema_version='shadow-primary-capacity-v6',
            notice='四种冻结主档与分段权威结果共用64次/16MiB；分段结果另限64份/8MiB，完整输出最多24×128KiB。原完整输入仍限2MiB。仅API显式选择的受管Linux合成模式，无持续恢复授权，不代表60日通过；逻辑额度不是物理磁盘限额。')
    if fifth['archive_schema']=='PRESENT' or proposed_contract==referenced.CONTRACT:
        value.update(prestate_reference=fifth,schema_version='shadow-primary-capacity-v7',scope='WHOLE_RUNTIME_DATABASE_ALL_PRIMARY',
            notice='独立紧凑前态与提交引用输入共用原64次/16MiB；文档及计算体仍限2MiB，完整父结果按分段合同重建核验、最多3MiB。与旧完整输入计量对象不同，无自动迁移、恢复或60日承诺。仅受管Linux合成API。')
    return value


def require_capacity(c,*,adding_bindings=0,adding_bytes=0,**kwargs):
    value=shared_capacity(c,**kwargs)
    if value['used_bindings']+value['pending_first_attempts']+adding_bindings>value['max_bindings']:
        from fastapi import HTTPException
        raise HTTPException(409,{'code':'SHADOW_INPUT_SHARED_PLAN_BUDGET','message':'所有已启用冻结主档共用绑定额度；本计划或新增尝试会占用其他待首次会话额度，已阻断且不清理旧记录。请查询共享容量。'})
    if value['charged_content_bytes']+adding_bytes>value['max_content_bytes']:fail('SHARED_BYTE_BUDGET')
    return value


def receipt(run,ref,result_sha):
    return codec.encode({'contract':CONTRACT,'run_id':run,'input_ref':ref,'result_sha256':result_sha,'real_forward_days':0})


def receipt_size(run):return len(receipt(run,PREFIX+'0'*64,'0'*64))


def read(c,ref,expected):
    from . import shadow_inputs as v1
    schema(c);v1.validate_scope(expected)
    require(type(ref) is str and ref.startswith(PREFIX) and len(ref)==len(PREFIX)+64,'REFERENCE_VERSION')
    row=c.execute(f'SELECT * FROM {BINDINGS} WHERE ref=?',(ref,)).fetchone();require(row is not None,'MISSING')
    envelope=v1.decode(row['envelope'])
    require(type(envelope) is dict and envelope.get('contract')==CONTRACT and PREFIX+codec.sha(row['envelope'])==ref,'BINDING')
    require(all(envelope.get(k)==v for k,v in expected.items()),'SCOPE')
    require((envelope['run_id'],envelope['fence'],envelope['account_id'],envelope.get('recipe_sha256'),envelope.get('receipt_reserved_bytes'))
            ==(row['run_id'],row['fence'],row['account'],row['recipe_sha'],row['receipt_bytes']),'BINDING')
    require(row['receipt_bytes']==receipt_size(row['run_id']),'RECEIPT_RESERVATION')
    account=row['account'];key=row['recipe_sha']
    found=c.execute(f'SELECT meta,content FROM {RECIPES} WHERE account=? AND sha=?',(account,key)).fetchone()
    require(found is not None and type(found['content']) is bytes and codec.HEADER.size<=len(found['content'])<=codec.HEADER.size+codec.MAX_REFS*codec.REF.size,'RECIPE_BOUNDS')
    recipe=found['content'];require(codec.sha(recipe)==key and found['meta']==codec.encode({'contract':CONTRACT,'account':account,'sha256':key}),'RECIPE_IDENTITY')
    magic,size,digest,count=codec.HEADER.unpack_from(recipe)
    require(magic==codec.MAGIC and 0<size<=v1.MAX_BYTES and 0<count<=codec.MAX_REFS and len(recipe)==codec.HEADER.size+count*codec.REF.size,'RECIPE_HEADER')
    refs=[];total=0
    for n in range(count):
        part,length=codec.REF.unpack_from(recipe,codec.HEADER.size+n*codec.REF.size);total+=length
        require(0<length<=codec.MAX_BLOCK and total<=v1.MAX_BYTES,'RECIPE_EXPANSION');refs.append((part.hex(),length))
    require(total==size and digest.hex()==envelope.get('payload_sha256'),'RECIPE_INPUT')
    parts=[]
    for part,length in refs:
        block=c.execute(f'SELECT meta,packed FROM {CHUNKS} WHERE account=? AND sha=?',(account,part)).fetchone();require(block is not None,'BLOCK_MISSING')
        raw=codec.unpack(account,part,block['meta'],block['packed'],contract=CONTRACT)
        require(len(raw)==length,'REFERENCE_LENGTH');parts.append(raw)
    raw=b''.join(parts);require(len(raw)==size and codec.sha(raw)==digest.hex(),'INPUT_DIGEST')
    payload=v1.decode(raw)
    try:require(v1.reserved_hash(payload,expected['operation'])==envelope['reserved_input_sha256'],'RESERVATION')
    except (KeyError,TypeError):fail('RESERVATION')
    return payload,envelope


def store(c,envelope,raw):
    schema(c);require(envelope.get('contract')==CONTRACT and envelope.get('real_forward_days')==0 and envelope.get('live_enabled') is False,'CONTRACT')
    account=envelope['account_id'];recipe,parts=codec.prepare(account,raw,contract=CONTRACT);key=codec.sha(recipe)
    reserved=receipt_size(envelope['run_id']);require(0<reserved<=4096,'RECEIPT_BOUNDS')
    envelope={**envelope,'recipe_sha256':key,'receipt_reserved_bytes':reserved};encoded=codec.encode(envelope);ref=PREFIX+codec.sha(encoded)
    expected={k:envelope[k] for k in ('account_id','strategy_id','run_id','fence','operation')}
    old=c.execute(f'SELECT ref FROM {BINDINGS} WHERE run_id=? AND fence=?',(envelope['run_id'],envelope['fence'])).fetchone()
    if old:
        require(old[0]==ref,'REBIND');payload,_=read(c,ref,expected);require(codec.encode(payload)==raw,'INPUT_DIGEST');return ref
    additions=[];extra=len(encoded)+reserved
    for part,(meta,packed) in parts.items():
        previous=c.execute(f'SELECT meta,packed FROM {CHUNKS} WHERE account=? AND sha=?',(account,part)).fetchone()
        if previous:require(codec.unpack(account,part,previous['meta'],previous['packed'],contract=CONTRACT)==codec.unpack(account,part,meta,packed,contract=CONTRACT),'SHARED_BLOCK_CHANGED')
        else:additions.append((account,part,meta,packed));extra+=len(meta)+len(packed)
    meta=codec.encode({'contract':CONTRACT,'account':account,'sha256':key})
    previous=c.execute(f'SELECT meta,content FROM {RECIPES} WHERE account=? AND sha=?',(account,key)).fetchone()
    if previous:require(previous['meta']==meta and previous['content']==recipe,'RECIPE_CONFLICT')
    else:extra+=len(meta)+len(recipe)
    require_capacity(c,consuming_run=envelope['run_id'],adding_bindings=1,adding_bytes=extra)
    c.executemany(f'INSERT INTO {CHUNKS} VALUES(?,?,?,?)',additions)
    if previous is None:c.execute(f'INSERT INTO {RECIPES} VALUES(?,?,?,?)',(account,key,meta,recipe))
    c.execute(f'INSERT INTO {BINDINGS}(ref,run_id,fence,account,envelope,recipe_sha,receipt_bytes) VALUES(?,?,?,?,?,?,?)',
              (ref,envelope['run_id'],envelope['fence'],account,encoded,key,reserved))
    rebuilt,_=read(c,ref,expected);require(codec.encode(rebuilt)==raw,'EXACT_BYTES')
    return ref


def link(c,run,ref,result_sha):
    schema(c);row=c.execute(f'SELECT run_id,receipt_bytes FROM {BINDINGS} WHERE ref=?',(ref,)).fetchone()
    content=receipt(run,ref,result_sha)
    require(row is not None and row['run_id']==run and len(content)==row['receipt_bytes'],'RECEIPT_RESERVATION')
    require_capacity(c)
    c.execute(f'INSERT INTO {COMMITS} VALUES(?,?,?)',(run,ref,content))


def verify_commit(c,run,ref,result_sha):
    schema(c);row=c.execute(f'SELECT ref,content FROM {COMMITS} WHERE run_id=?',(run,)).fetchone()
    require(row is not None and row['ref']==ref and row['content']==receipt(run,ref,result_sha),'COMMIT_MISSING')
