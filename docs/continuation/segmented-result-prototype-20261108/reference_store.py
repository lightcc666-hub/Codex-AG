"""New private synthetic reference ledger, never an application database.

Known-result fixture registration is NOT authentication/reservation for a real
worker. Atomicity covers ordinary SQLite process failures, not host rollback.
"""
import copy
import os
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import codec as w

MAX_LOGICAL_BYTES = 8*1024*1024
MAX_TASKS = 8
MAX_ACCOUNTS = 4
DDL = {
    'marker': 'CREATE TABLE marker(contract TEXT PRIMARY KEY)',
    'policies': 'CREATE TABLE policies(account TEXT PRIMARY KEY,body BLOB NOT NULL CHECK(length(body)<=4096))',
    'heads': 'CREATE TABLE heads(account TEXT PRIMARY KEY REFERENCES policies(account),body BLOB NOT NULL CHECK(length(body)<=4096))',
    'tasks': "CREATE TABLE tasks(run TEXT PRIMARY KEY,account TEXT NOT NULL REFERENCES policies(account),binding BLOB NOT NULL CHECK(length(binding)<=4096),status TEXT NOT NULL CHECK(status IN ('READY','COMMITTED')))",
    'parts': f'CREATE TABLE parts(run TEXT NOT NULL REFERENCES tasks(run),ordinal INTEGER NOT NULL CHECK(ordinal BETWEEN 0 AND {w.MAX_PARTS-1}),frame BLOB NOT NULL CHECK(length(frame) BETWEEN {w.HEADER.size+1} AND {w.HEADER.size+w.PART_BYTES}),PRIMARY KEY(run,ordinal))',
    'commits': f'CREATE TABLE commits(run TEXT PRIMARY KEY REFERENCES tasks(run),manifest BLOB NOT NULL CHECK(length(manifest)<={w.MAX_MANIFEST}),receipt BLOB NOT NULL CHECK(length(receipt)<=4096))',
    'ledger': 'CREATE TABLE ledger(account TEXT NOT NULL REFERENCES policies(account),sequence INTEGER NOT NULL CHECK(sequence>=0),event_id TEXT NOT NULL,body BLOB NOT NULL CHECK(length(body)<=65536),origin_run TEXT NOT NULL REFERENCES tasks(run),PRIMARY KEY(account,sequence),UNIQUE(account,event_id))',
}
for table in ('parts','commits','ledger'):
    for operation in ('UPDATE','DELETE'):
        name = table+'_no_'+operation.lower()
        DDL[name] = f"CREATE TRIGGER {name} BEFORE {operation} ON {table} BEGIN SELECT RAISE(ABORT,'prototype immutable'); END"
DDL['task_binding'] = "CREATE TRIGGER task_binding BEFORE UPDATE OF run,account,binding ON tasks BEGIN SELECT RAISE(ABORT,'prototype binding immutable'); END"
DDL['task_delete'] = "CREATE TRIGGER task_delete BEFORE DELETE ON tasks BEGIN SELECT RAISE(ABORT,'prototype tasks retained'); END"


def location(path):
    root = Path(os.environ['SEGMENTED_RESULT_TEST_ROOT']).resolve()
    path = Path(path).absolute()
    w.require(str(root).startswith('/tmp/ag-segmented-result-') and path.parent.resolve().is_relative_to(root)
        and not path.is_symlink() and path.name.endswith('.segmented.sqlite'), 'PRIVATE_TEST_PATH')
    return path


def schema(c):
    actual = {r[0]:r[1] for r in c.execute("SELECT name,sql FROM sqlite_master WHERE type IN ('table','trigger') AND name NOT LIKE 'sqlite_%'")}
    w.require(actual==DDL, 'REFERENCE_SCHEMA')
    w.require(c.execute('SELECT contract FROM marker').fetchall()==[(w.CONTRACT,)], 'REFERENCE_MARKER')


def connect(path, *, create=False):
    path = location(path)
    if create:
        fd = os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600); os.close(fd)
    w.require(path.is_file() and path.stat().st_size<=16*1024*1024, 'DB_MISSING_OR_SIZE')
    c = sqlite3.connect(path, isolation_level=None, timeout=5)
    if c.execute('PRAGMA page_size').fetchone()[0]!=4096:
        c.close(); raise w.Rejected('DB_PAGE_SIZE')
    c.execute('PRAGMA foreign_keys=ON')
    if create:
        c.execute('PRAGMA journal_mode=PERSIST'); c.execute('PRAGMA synchronous=FULL')
        c.execute('PRAGMA max_page_count=4096')  # Private test DB physical allocation <=16MiB.
        c.execute('BEGIN IMMEDIATE')
        try:
            for statement in DDL.values(): c.execute(statement)
            c.execute('INSERT INTO marker VALUES(?)',(w.CONTRACT,)); c.commit()
        except BaseException: c.rollback(); c.close(); raise
    schema(c)
    c.execute('PRAGMA journal_mode=PERSIST'); c.execute('PRAGMA synchronous=FULL')
    w.require(c.execute('PRAGMA max_page_count=4096').fetchone()[0]==4096,'DB_PAGE_LIMIT')
    return c


def charged(c):
    """All logical row bodies/keys/statuses and fixed-width integer accounting.

    Schema, index/page/journal overhead are separately bounded/monitored; not a
    physical byte claim or the application's shared 64/16MiB archive contract.
    """
    queries = {
        'marker':'length(cast(contract AS BLOB))', 'policies':'length(cast(account AS BLOB))+length(body)',
        'heads':'length(cast(account AS BLOB))+length(body)', 'tasks':'length(cast(run AS BLOB))+length(cast(account AS BLOB))+length(binding)+length(cast(status AS BLOB))',
        'parts':'length(cast(run AS BLOB))+8+length(frame)', 'commits':'length(cast(run AS BLOB))+length(manifest)+length(receipt)',
        'ledger':'length(cast(account AS BLOB))+8+length(cast(event_id AS BLOB))+length(body)+length(cast(origin_run AS BLOB))',
    }
    total = sum(c.execute(f'SELECT coalesce(sum({expression}),0) FROM {table}').fetchone()[0] for table,expression in queries.items())
    w.require(total <= MAX_LOGICAL_BYTES and c.execute('SELECT count(*) FROM tasks').fetchone()[0] <= MAX_TASKS
        and c.execute('SELECT count(*) FROM policies').fetchone()[0] <= MAX_ACCOUNTS, 'REFERENCE_QUOTA')
    return total


def transaction(c, work):
    w.require(not c.in_transaction, 'OUTER_TRANSACTION')
    c.execute('BEGIN IMMEDIATE')
    try:
        schema(c); charged(c); result = work(); charged(c); c.commit(); return result
    except BaseException: c.rollback(); raise


def policy(c, binding):
    row = c.execute('SELECT body FROM policies WHERE account=?',(binding['account_id'],)).fetchone()
    w.require(row is not None, 'ACCOUNT_FIXTURE_MISSING')
    value = w.old.decode(row[0])
    w.require(value=={'strategy_id':binding['strategy_id'],'source_sha256':binding['source_sha256'],
        'owner_sha256':binding['owner_sha256'],'active':True,'synthetic':True}, 'CONTROL_CHANGED')


def head(c, account):
    row = c.execute('SELECT body FROM heads WHERE account=?',(account,)).fetchone()
    return w.old.decode(row[0]) if row else None


def register_fixture(c, binding):
    """A caller-authored GOLDEN, not a live task reservation/authentication API."""
    w.check_binding(binding); binding = w.old.decode(w.old.encode(binding))
    def work():
        old = c.execute('SELECT binding FROM tasks WHERE run=?',(binding['run_id'],)).fetchone()
        if old:
            w.require(old[0]==w.old.encode(binding), 'TASK_CONFLICT'); policy(c,binding)
            validated_head(c,binding['account_id']); return
        account = binding['account_id']
        if not c.execute('SELECT 1 FROM policies WHERE account=?',(account,)).fetchone():
            w.require(binding['parent_commit_sha256'] is None, 'NO_PARENT_ACCOUNT')
            c.execute('INSERT INTO policies VALUES(?,?)',(account,w.old.encode({'strategy_id':binding['strategy_id'],
                'source_sha256':binding['source_sha256'],'owner_sha256':binding['owner_sha256'],'active':True,'synthetic':True})))
        policy(c,binding); current = validated_head(c,account)
        w.require((current['commit_sha256'] if current else None)==binding['parent_commit_sha256'], 'REGISTER_PARENT')
        c.execute('INSERT INTO tasks VALUES(?,?,?,?)',(binding['run_id'],account,w.old.encode(binding),'READY'))
    return transaction(c,work)


def control_fixture(c, account, **changes):
    w.require(set(changes) <= {'active','owner_sha256','source_sha256'}, 'CONTROL_FIELDS')
    if 'active' in changes: w.require(type(changes['active']) is bool, 'CONTROL_TYPE')
    for name in set(changes)-{'active'}: w.require(w.is_sha(changes[name]), 'CONTROL_SHA')
    def work():
        value = w.old.decode(c.execute('SELECT body FROM policies WHERE account=?',(account,)).fetchone()[0])
        value.update(changes); c.execute('UPDATE policies SET body=? WHERE account=?',(w.old.encode(value),account))
    return transaction(c,work)


def ledger_rows(c, account):
    count = c.execute('SELECT count(*) FROM ledger WHERE account=?',(account,)).fetchone()[0]
    w.require(count <= 2048, 'LEDGER_BOUNDS')
    rows = c.execute('SELECT sequence,event_id,body FROM ledger WHERE account=? ORDER BY sequence',(account,)).fetchall()
    values=[]
    for i,(seq,identity,body) in enumerate(rows):
        w.require(seq==i and type(body) is bytes and len(body)<=65536, 'STORED_LEDGER_SEQUENCE')
        value=w.old.decode(body); w.require(value.get('event_id')==identity,'STORED_LEDGER_ID'); values.append(value)
    return values


def receipt(binding, manifest, value):
    base = {'contract':w.CONTRACT,'binding_sha256':w.sha(w.old.encode(binding)),'manifest_sha256':w.sha(manifest),
        'result_sha256':binding['result_sha256'],'state_sha256':value['state_sha256'],
        'ledger_sha256':w.digest(value['canonical_ledger']),'ledger_count':len(value['canonical_ledger']),
        'parent_commit_sha256':binding['parent_commit_sha256'],'run_id':binding['run_id'],'real_forward_days':0,
        'scope_notice':'ISOLATED_REFERENCE_LEDGER_NOT_APPLICATION_COMMIT'}
    return {**base,'commit_sha256':w.sha(w.old.encode(base))}


def result_head(binding, value, committed):
    result={k:committed[k] for k in ('commit_sha256','ledger_sha256','ledger_count','state_sha256','run_id')}
    result.update(strategy_id=binding['strategy_id'],trade_date=binding['trade_date'],cash_cents=value['reconciliation']['cash_cents'])
    return result


def _audit(c, binding, *, with_value=False):
    charged(c)
    task = c.execute('SELECT binding,status FROM tasks WHERE run=?',(binding['run_id'],)).fetchone()
    w.require(task is not None and task==(w.old.encode(binding),'COMMITTED'), 'NOT_COMMITTED')
    row=c.execute('SELECT manifest,receipt FROM commits WHERE run=?',(binding['run_id'],)).fetchone()
    w.require(row is not None and len(row[0])<=w.MAX_MANIFEST and len(row[1])<=4096,'COMMIT_MISSING')
    sizes=c.execute('SELECT ordinal,length(frame) FROM parts WHERE run=? ORDER BY ordinal',(binding['run_id'],)).fetchall()
    w.require(0<len(sizes)<=w.MAX_PARTS and all(i==ordinal and w.HEADER.size<length<=w.HEADER.size+w.PART_BYTES for i,(ordinal,length) in enumerate(sizes)), 'STORED_PARTS')
    frames=[r[0] for r in c.execute('SELECT frame FROM parts WHERE run=? ORDER BY ordinal',(binding['run_id'],))]
    raw,value=w.reconstruct(row[0],frames,binding)
    expected=receipt(binding,row[0],value); w.require(row[1]==w.old.encode(expected),'STORED_RECEIPT')
    ledger=ledger_rows(c,binding['account_id']); proposed=value['canonical_ledger']
    w.require(ledger[:len(proposed)]==proposed,'AUDIT_LEDGER_PREFIX')
    return (raw,expected,value) if with_value else (raw,expected)


def validated_head(c, account):
    """Never overwrite unexplained head fields with a new apparently good head."""
    charged(c)
    current=head(c,account)
    if current is None:
        w.require(not ledger_rows(c,account) and not c.execute("SELECT 1 FROM tasks WHERE account=? AND status='COMMITTED' LIMIT 1",(account,)).fetchone(),'UNBOUND_HEAD')
        return None
    w.require(type(current) is dict and type(current.get('run_id')) is str,'HEAD_FIELDS')
    # At most eight retained tasks. Verify every ancestor, not only the latest
    # result, so a missing old audit cannot be hidden by a complete new head.
    by_sha={}
    for run,receipt_body in c.execute('SELECT run,receipt FROM commits'):
        body=w.old.decode(receipt_body); key=body.get('commit_sha256')
        w.require(w.is_sha(key) and key not in by_sha,'COMMIT_IDENTITY');by_sha[key]=run
    run=current['run_id']; seen=set(); later_date=None
    while run is not None:
        w.require(run not in seen and len(seen)<MAX_TASKS,'ANCESTOR_BUDGET_OR_CYCLE');seen.add(run)
        row=c.execute('SELECT binding FROM tasks WHERE run=?',(run,)).fetchone()
        w.require(row is not None,'HEAD_TASK');parent=w.old.decode(row[0]);w.check_binding(parent)
        w.require(parent['account_id']==account and parent['strategy_id']==current.get('strategy_id'),'HEAD_ACCOUNT')
        _,committed,value=_audit(c,parent,with_value=True)
        if later_date is None:
            w.require(w.old.encode(current)==w.old.encode(result_head(parent,value,committed)),'HEAD_FULL_BINDING')
            w.require(ledger_rows(c,account)==value['canonical_ledger'],'HEAD_LEDGER_FULL')
        else:w.require(parent['trade_date']<later_date,'ANCESTOR_DATE')
        later_date=parent['trade_date']; parent_sha=parent['parent_commit_sha256']
        if parent_sha is None:run=None
        else:
            w.require(parent_sha in by_sha,'ANCESTOR_MISSING');run=by_sha[parent_sha]
    return current


def audit(c, binding):
    w.check_binding(binding)
    # A single read snapshot, not multiple independent SELECT snapshots.
    w.require(not c.in_transaction,'OUTER_TRANSACTION'); c.execute('BEGIN')
    try:
        schema(c); policy(c,binding); validated_head(c,binding['account_id']); result=_audit(c,binding); c.commit(); return result
    except BaseException: c.rollback(); raise


def commit(c, manifest, frames, binding, *, fault=lambda stage,c:None):
    """Atomic reference transaction. No process/session/permission authority."""
    w.check_binding(binding); binding=w.old.decode(w.old.encode(binding))
    # Bounded consume/capture; immutable bytes below are exactly those verified/stored.
    manifest_spec=w.manifest_check(manifest,binding); frozen_frames=[]; wire_bytes=0
    for frame in frames:
        w.require(len(frozen_frames)<w.MAX_PARTS and type(frame) is bytes and w.HEADER.size<len(frame)<=w.HEADER.size+w.PART_BYTES,'FRAME_BUDGET')
        wire_bytes+=len(frame); w.require(wire_bytes<=w.MAX_WIRE_BYTES,'WIRE_BUDGET'); frozen_frames.append(frame)
    frozen_frames=tuple(frozen_frames)
    def work():
        policy(c,binding)
        task=c.execute('SELECT binding,status FROM tasks WHERE run=?',(binding['run_id'],)).fetchone()
        w.require(task is not None and task[0]==w.old.encode(binding),'TASK_BINDING')
        raw,value=w.reconstruct(manifest,frozen_frames,binding)
        previous=validated_head(c,binding['account_id'])
        if task[1]=='COMMITTED':
            stored,existing=_audit(c,binding)
            w.require(stored==raw and existing['manifest_sha256']==w.sha(manifest),'IDEMPOTENCY_CONFLICT')
            return existing
        w.require(task[1]=='READY','TASK_STATE')
        old=ledger_rows(c,binding['account_id'])
        w.require((previous['commit_sha256'] if previous else None)==binding['parent_commit_sha256'],'STALE_PARENT')
        if previous:
            w.require(previous['strategy_id']==binding['strategy_id'] and previous['trade_date']<binding['trade_date']
                and previous['ledger_count']==len(old) and previous['ledger_sha256']==w.digest(old),'HEAD_LEDGER_BINDING')
        else: w.require(not old,'UNBOUND_LEDGER')
        proposed=value['canonical_ledger']; w.require(proposed[:len(old)]==old,'LEDGER_PREFIX_CHANGED')
        committed=receipt(binding,manifest,value)
        next_head=result_head(binding,value,committed)
        encoded_ledger=[(event,w.old.encode(event)) for event in proposed[len(old):]]
        # Conservative pre-reservation includes full replacement head/status,
        # so it cannot undercharge UTF-8 keys or transient additions.
        run_bytes=len(binding['run_id'].encode()); account_bytes=len(binding['account_id'].encode())
        addition=sum(run_bytes+8+len(f) for f in frozen_frames)+run_bytes+len(manifest)+len(w.old.encode(committed))
        addition+=sum(account_bytes+8+len(event['event_id'].encode())+len(body)+run_bytes for event,body in encoded_ledger)
        addition+=account_bytes+len(w.old.encode(next_head))+len('COMMITTED')
        w.require(charged(c)+addition<=MAX_LOGICAL_BYTES,'REFERENCE_QUOTA_RESERVATION')
        for i,frame in enumerate(frozen_frames): c.execute('INSERT INTO parts VALUES(?,?,?)',(binding['run_id'],i,frame))
        fault('after_segments',c)
        for i,(event,body) in enumerate(encoded_ledger,len(old)):
            c.execute('INSERT INTO ledger VALUES(?,?,?,?,?)',(binding['account_id'],i,event['event_id'],body,binding['run_id']))
        fault('after_ledger',c)
        c.execute('INSERT INTO commits VALUES(?,?,?)',(binding['run_id'],manifest,w.old.encode(committed)))
        c.execute('INSERT INTO heads VALUES(?,?) ON CONFLICT(account) DO UPDATE SET body=excluded.body',(binding['account_id'],w.old.encode(next_head)))
        c.execute("UPDATE tasks SET status='COMMITTED' WHERE run=?",(binding['run_id'],))
        fault('after_head_receipt',c); policy(c,binding); charged(c)
        # Reconstruct the database material inside the transaction before COMMIT.
        stored,stored_receipt=_audit(c,binding)
        w.require(stored==raw and stored_receipt==committed,'ATOMIC_STORAGE_MISMATCH')
        fault('before_commit',c)
        policy(c,binding)
        return committed
    result=transaction(c,work)
    fault('after_commit',c)  # Response loss: state is committed; exact retry verifies it.
    return result
