"""Read-only bounded recovery evidence. Caller must hold installation writer exclusion.

Per-database BEGIN snapshots include committed WAL; cross-database simultaneity
requires the controller's offline EX locks. No repair or API calls occur here.
"""
from __future__ import annotations
from contextlib import contextmanager, ExitStack
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
from scripts.application_releases import ReleaseError

MAX_TABLE_ROWS=100000
MAX_TOTAL_ROWS=300000
MAX_FILES=20000
MAX_FILE_BYTES=128*1024*1024
MAX_TOTAL_BYTES=512*1024*1024
ASSET_ROOTS=('datasets','raw_inputs','research_library','artifacts','experiments','models','artifact_staging','artifact_objects','artifact_manifests','artifact_quarantine','artifact_migration_snapshots','release-worker-history')
CONTROL_FILES={'auth_tokens.json','.application-binding.json','processes.json','release-stop.json','release-worker.json','lifecycle.lock','.account-write.lock','manifest.json','.workbench-writer.lock'}
CONTROL_DIRS={'logs','backups'}
REQUIRED={
 'business.sqlite':{'jobs','job_events','api_idempotency','runtime_controls','budgets','budget_reservations','training_attempts','training_reservations','training_process_bindings','training_reconciliations','shadow_accounts','shadow_daily_runs','shadow_events'},
 'research_catalog.sqlite':{'research_item','research_version'},
 'ledger_shadow.sqlite':{'accounts','orders','fills','lots','lot_reservations','ledger_events','reconciliations'},
 'artifact_publication.sqlite':{'artifact_schema','artifact_publications','artifact_events'},
}
OPTIONAL={'artifact_migrations.sqlite':{'migrations'}}


def _fail(code,message):raise ReleaseError(code,message)
def _canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def _sha(value):return hashlib.sha256(value if isinstance(value,bytes) else _canonical(value)).hexdigest()
def _quote(value):return '"'+value.replace('"','""')+'"'


def _root(path):
    path=Path(path).absolute()
    if any(p.is_symlink() for p in (path,*path.parents)):_fail('RECOVERY_UNSAFE_PATH','Symlink path is forbidden')
    if not path.is_dir():_fail('RECOVERY_INPUT_MISSING','Runtime directory is missing')
    return path.resolve()


class Budget:
    def __init__(self):self.rows=0;self.files=0;self.bytes=0
    def file(self,path):
        info=path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1:_fail('RECOVERY_UNSAFE_PATH','Nonregular or multiply-linked file is forbidden')
        self.files+=1;self.bytes+=info.st_size
        if self.files>MAX_FILES or info.st_size>MAX_FILE_BYTES or self.bytes>MAX_TOTAL_BYTES:_fail('RECOVERY_REVIEW_LIMIT','Recovery input exceeds fixed file budget')
        return info
    def row(self,count):
        self.rows+=1
        if count>MAX_TABLE_ROWS or self.rows>MAX_TOTAL_ROWS:_fail('RECOVERY_REVIEW_LIMIT','Recovery input exceeds fixed row budget')


def _walk(directory,budget,*,excluded=False):
    # Stream traversal so even an excluded tree cannot allocate an unbounded list.
    stack=[directory];entries=0
    while stack:
        current=stack.pop()
        with os.scandir(current) as iterator:
            for entry in iterator:
                entries+=1
                if entries>MAX_FILES:_fail('RECOVERY_REVIEW_LIMIT','Recovery tree exceeds fixed entry budget')
                path=Path(entry.path)
                if entry.is_symlink():_fail('RECOVERY_UNSAFE_PATH','Symlink in runtime tree')
                if entry.is_dir(follow_symlinks=False):stack.append(path);continue
                budget.file(path)
                yield path


def _layout(root,budget):
    dbs=[];assets={};excluded=[]
    for path in sorted(root.iterdir()):
        if path.is_symlink():_fail('RECOVERY_UNSAFE_PATH','Symlink runtime entry')
        name=path.name
        if path.is_file() and name.endswith('.sqlite'):
            budget.file(path);dbs.append(path)
        elif name in ASSET_ROOTS and path.is_dir():
            for file in _walk(path,budget):
                before=file.stat();hasher=hashlib.sha256();read_bytes=0
                with file.open('rb') as stream:
                    for chunk in iter(lambda:stream.read(1024*1024),b''):
                        read_bytes+=len(chunk)
                        if read_bytes>MAX_FILE_BYTES:_fail('RECOVERY_REVIEW_LIMIT','Asset grew beyond fixed file budget')
                        hasher.update(chunk)
                after=file.stat()
                if (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns)!=(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns):_fail('RECOVERY_SOURCE_CHANGED','Asset changed while reading')
                assets[file.relative_to(root).as_posix()]=hasher.hexdigest()
        elif name in CONTROL_FILES and path.is_file():
            budget.file(path);excluded.append(name)
        elif name in CONTROL_DIRS and path.is_dir():
            excluded.append(name+'/')
            for _ in _walk(path,budget,excluded=True):pass
        elif path.is_file() and name.endswith(('-wal','-shm')) and (root/name.rsplit('-',1)[0]).is_file() and name.rsplit('-',1)[0].endswith('.sqlite'):
            budget.file(path);excluded.append(name+' (logical SQLite snapshot includes committed WAL)')
        else:_fail('RECOVERY_UNKNOWN_ROOT_ENTRY','Unclassified runtime root entry: '+name)
    return dbs,assets,excluded


def _cell(value):
    if value is None:return ['NULL']
    if isinstance(value,bytes):return ['BLOB',hashlib.sha256(value).hexdigest(),len(value)]
    if isinstance(value,int):return ['INTEGER',str(value)]
    if isinstance(value,float):return ['REAL',value.hex()]
    return ['TEXT',value]


@contextmanager
def _snapshot(runtime):
    root=_root(runtime);budget=Budget();paths,assets,excluded=_layout(root,budget)
    with ExitStack() as stack:
        dbs={};versions={};summaries={};rows={}
        for path in paths:
            c=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=1)
            stack.callback(c.close);c.row_factory=sqlite3.Row
            c.execute('PRAGMA query_only=ON');c.execute('BEGIN')
            versions[path.name]=c.execute('PRAGMA data_version').fetchone()[0]
            if [r[0] for r in c.execute('PRAGMA integrity_check')]!=['ok']:_fail('RECOVERY_DATABASE_INTEGRITY','SQLite integrity check failed: '+path.name)
            if c.execute('PRAGMA foreign_key_check').fetchone():_fail('RECOVERY_FOREIGN_KEY','SQLite foreign key check failed: '+path.name)
            dbs[path.name]=c
            schema=[list(r) for r in c.execute('SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name,tbl_name')]
            schema_version=c.execute('PRAGMA user_version').fetchone()[0]
            application_id=c.execute('PRAGMA application_id').fetchone()[0]
            tables={};rows[path.name]={}
            for row in schema:
                kind,name,_,_=row
                if kind!='table':continue
                columns=[list(r) for r in c.execute('PRAGMA table_xinfo('+_quote(name)+')')]
                hashes=[];values=[];count=0
                if path.name=='business.sqlite' and name=='worker_presence':
                    excluded.append('business.sqlite:worker_presence:rows')
                else:
                    for item in c.execute('SELECT * FROM '+_quote(name)):
                        count+=1;budget.row(count)
                        hashes.append(_sha([_cell(v) for v in item]));values.append(dict(item))
                tables[name]={'count':count,'sha256':_sha(sorted(hashes))}
                rows[path.name][name]=values
                row.append(columns)
            summaries[path.name]={'schema_sha256':_sha({'objects':schema,'user_version':schema_version,'application_id':application_id}), 'tables':tables}
        try:
            yield root,dbs,rows,{'databases':summaries,'assets':assets,'excluded':sorted(excluded)}
            for name,c in dbs.items():
                c.rollback()
                if c.execute('PRAGMA data_version').fetchone()[0]!=versions[name]:_fail('RECOVERY_SOURCE_CHANGED','Database changed while reading: '+name)
        except sqlite3.Error:
            _fail('RECOVERY_DATABASE_UNREADABLE','Recovery database could not be read')


def facts(runtime):
    try:
        with _snapshot(runtime) as (_,_,_,result):
            result['digest']=_sha({'databases':result['databases'],'assets':result['assets']})
            return result
    except sqlite3.Error:_fail('RECOVERY_DATABASE_UNREADABLE','Recovery database could not be read')


def _add(output,code,scope,count=1,message=None):
    if count:output.append({'code':code,'scope':scope,'count':count,'message':message or code})


def _required(rows,output,connections):
    ledger_connection=connections.get('ledger_shadow.sqlite')
    if ledger_connection is not None and ledger_connection.execute('PRAGMA user_version').fetchone()[0] in (1,2,3,4):
        try:
            from apps.api.ledger_lifecycle_schema import validate_schema
            validate_schema(ledger_connection)
        except Exception:
            _add(output,'RECOVERY_REQUIRED_LIFECYCLE_SCHEMA_INVALID','ledger_shadow.sqlite')
    if ledger_connection is not None and ledger_connection.execute('PRAGMA user_version').fetchone()[0] in (2,3,4):
        try:
            from apps.api.research_simulation_schema import validate_schema as validate_bindings
            validate_bindings(ledger_connection)
        except Exception:
            _add(output,'RECOVERY_REQUIRED_BINDING_SCHEMA_INVALID','ledger_shadow.sqlite')
    if ledger_connection is not None and ledger_connection.execute('PRAGMA user_version').fetchone()[0] in (3,4):
        try:
            from apps.api.ledger_cash_flow_schema import validate_schema as validate_flows
            validate_flows(ledger_connection)
        except Exception:
            _add(output,'RECOVERY_REQUIRED_CASH_FLOW_SCHEMA_INVALID','ledger_shadow.sqlite')
    if ledger_connection is not None and ledger_connection.execute('PRAGMA user_version').fetchone()[0]==4:
        try:
            from apps.api.ledger_period_schema import validate_schema as validate_periods
            validate_periods(ledger_connection)
        except Exception:
            _add(output,'RECOVERY_REQUIRED_PERIOD_SCHEMA_INVALID','ledger_shadow.sqlite')
    for db,required in REQUIRED.items():
        if db not in rows:_add(output,'RECOVERY_REQUIRED_DATABASE_MISSING',db);continue
        for table in sorted(required-set(rows[db])):_add(output,'RECOVERY_REQUIRED_TABLE_MISSING',db+':'+table)
    for db,tables in rows.items():
        if db not in REQUIRED and db not in OPTIONAL:_add(output,'RECOVERY_UNKNOWN_DATABASE',db)
        if db in OPTIONAL:
            if set(tables)-OPTIONAL[db]-{'sqlite_sequence'}:_add(output,'RECOVERY_UNKNOWN_DATABASE_SCHEMA',db)
            for table in OPTIONAL[db]-set(tables):_add(output,'RECOVERY_REQUIRED_TABLE_MISSING',db+':'+table)
    columns={
      'business.sqlite':{
        'jobs':{'id','kind','status','attempt','fence','payload'},'api_idempotency':{'scope','status','request_hash'},
        'runtime_controls':{'id','stopped','reason','updated_at'},'budgets':{'category','limit_cents','spent_cents','reserved_cents'},
        'budget_reservations':{'id','category','estimate_cents','actual_cents','status'},
        'training_attempts':{'job_id','attempt','status'},'training_reservations':{'job_id','status','snapshot','sha256'},
        'training_process_bindings':{'job_id','attempt','fence','payload','sha256'},'training_reconciliations':{'job_id','payload','sha256'},
        'shadow_accounts':{'id','paused','enabled'},'shadow_daily_runs':{'id','status'},'shadow_events':{'seq','account_id','at','kind','data','previous_sha','sha'}},
      'ledger_shadow.sqlite':{
        'accounts':{'id','environment','initial_cash','cash','frozen_cash','restricted'},
        'orders':{'id','account_id','symbol','side','quantity','filled_quantity','filled_notional','commission','stamp_tax','reserved_cash','status'},
        'fills':{'id','account_id','order_id','execution_id','quantity','price','commission','stamp_tax'},
        'lots':{'id','account_id','symbol','quantity','cost','fill_id'},'lot_reservations':{'order_id','lot_id','quantity'},
        'ledger_events':{'sequence','id','account_id','event_type','order_id','symbol','trade_date','quantity_delta','cash_delta','frozen_cash_delta','frozen_quantity_delta','details','previous_hash','event_hash','created_at'},
        'reconciliations':{'id','account_id','status','differences','created_at'}},
      'artifact_publication.sqlite':{'artifact_publications':{'id','owner_kind','owner_id','task_id','state','manifest','manifest_sha256'}}}
    for db,tables in columns.items():
        if db not in connections:continue
        for table,required in tables.items():
            if table not in rows[db]:continue
            found={r[1] for r in connections[db].execute('PRAGMA table_info('+_quote(table)+')')}
            if not required<=found:_add(output,'RECOVERY_REQUIRED_COLUMNS_MISSING',db+':'+table)
    return bool(output)


def _ledger(rows,connections=None):
    """Reconstruct cash, stock and freezes from actual immutable event bodies."""
    output=[];summaries=[]
    if 'ledger_shadow.sqlite' not in rows:return [{'code':'LEDGER_MISSING','scope':'ledger_shadow.sqlite','count':1,'message':'Ledger database unavailable'}],[]
    tables=rows['ledger_shadow.sqlite']
    if not REQUIRED['ledger_shadow.sqlite']<=set(tables):return [{'code':'LEDGER_SCHEMA_MISSING','scope':'ledger_shadow.sqlite','count':1,'message':'Required ledger tables unavailable'}],[]
    accounts={r['id']:r for r in tables['accounts']};orders={r['id']:r for r in tables['orders']};fills={r['id']:r for r in tables['fills']};lots={r['id']:r for r in tables['lots']}
    for collection in ('orders','fills','lots','ledger_events','reconciliations'):
        _add(output,'LEDGER_ORPHAN_ACCOUNT',collection,sum(r['account_id'] not in accounts for r in tables[collection]))
    if 'research_simulation_commands' in tables:
        from apps.api.research_simulation_bindings import validate_command_coverage
        for aid in accounts:
            try:
                validate_command_coverage(connections['ledger_shadow.sqlite'],aid)
            except Exception:
                _add(output,'SIMULATION_COMMAND_REPLAY_MISMATCH','ledger_shadow.sqlite:account:'+aid)
    for account_id,account in accounts.items():
        scope='ledger_shadow.sqlite:account:'+account_id;issues=[];cash=0;frozen=0;quantity={};frozen_quantity={};previous='';event_fill_ids=[]
        lifecycle_accounts={r['account_id'] for r in tables.get('ledger_account_protocols',[])}
        if account_id in lifecycle_accounts:
            try:
                from apps.api.ledger_lifecycle_replay import build_lifecycle_bundle,verify_lifecycle_bundle
                if not connections:raise ValueError('Lifecycle needs a read-only source connection')
                bundle=build_lifecycle_bundle(connections['ledger_shadow.sqlite'],account_id)
                result=verify_lifecycle_bundle(bundle['snapshot'],bundle['expected_sha256'])
                if result['status']!='VERIFIED_HISTORICAL_ACCOUNTING':raise ValueError('Lifecycle replay failed')
                from apps.api.ledger_monthly_reports import build_monthly_history
                build_monthly_history(connections['ledger_shadow.sqlite'],account_id)
                if 'ledger_period_reports' in tables:
                    from apps.api.ledger_period_reports import load_report, validate_policy_history
                    validate_policy_history(connections['ledger_shadow.sqlite'],account_id)
                    for report in tables['ledger_period_reports']:
                        if report['account_id']==account_id:
                            load_report(connections['ledger_shadow.sqlite'],account_id,report['id'])
                binding_count=0
                if 'research_simulation_bindings' in tables:
                    from apps.api.research_simulation_replay import build_binding_bundle
                    for record in tables['research_simulation_bindings']:
                        if record['account_id']==account_id:
                            build_binding_bundle(connections['ledger_shadow.sqlite'],account_id,record['id'])
                            binding_count+=1
                summaries.append({'account_id':account_id,'status':'EXACT','scope':'FULL_LOCAL_ACCOUNT_LIFECYCLE',
                                  'event_head_sha256':bundle['snapshot']['event_head_sha256'],
                                  'replay_sha256':bundle['expected_sha256'],'verified_research_bindings':binding_count,'current_authority_restored':False,'issues':[]})
            except Exception:
                _add(output,'LIFECYCLE_REPLAY_MISMATCH',scope)
                summaries.append({'account_id':account_id,'status':'MISMATCH','issues':['LIFECYCLE_REPLAY_MISMATCH']})
            continue
        events=sorted((r for r in tables['ledger_events'] if r['account_id']==account_id),key=lambda r:r['sequence'])
        allowed={'ACCOUNT_OPENED','ORDER_ACCEPTED','FILL','CANCEL_CONFIRMED','RECONCILIATION'}
        if not events or events[0]['event_type']!='ACCOUNT_OPENED':issues.append('OPEN_EVENT_MISSING')
        replay_lots={};replay_reserved={}
        account_lots=[r for r in lots.values() if r['account_id']==account_id]
        for row in events:
            body={k:v for k,v in row.items() if k not in ('sequence','event_hash')}
            try:body['details']=json.loads(body['details'])
            except (ValueError,TypeError):issues.append('EVENT_JSON_INVALID');break
            if row['previous_hash']!=previous or _sha(body)!=row['event_hash']:issues.append('EVENT_HASH_CHAIN_MISMATCH')
            previous=row['event_hash']
            if row['event_type'] not in allowed:issues.append('UNKNOWN_EVENT_TYPE')
            if row['event_type']=='ACCOUNT_OPENED' and (row['cash_delta']!=account['initial_cash'] or row!=events[0]):issues.append('OPEN_EVENT_MISMATCH')
            cash+=row['cash_delta'];frozen+=row['frozen_cash_delta']
            symbol=row['symbol']
            if symbol:
                quantity[symbol]=quantity.get(symbol,0)+row['quantity_delta']
                frozen_quantity[symbol]=frozen_quantity.get(symbol,0)+row['frozen_quantity_delta']
            if cash<0 or frozen<0 or frozen>cash or any(v<0 for v in quantity.values()) or any(v<0 for v in frozen_quantity.values()):issues.append('NEGATIVE_REPLAY_BALANCE')
            order=orders.get(row['order_id'])
            if row['event_type']=='ORDER_ACCEPTED' and order and order['side']=='SELL':
                remaining=order['quantity'];reserved={}
                for lot_id in sorted(replay_lots,key=lambda key:(lots[key]['buy_date'],lots[key]['created_at'],key)):
                    lot=lots[lot_id]
                    if lot['symbol']!=order['symbol'] or lot['buy_date']>=order['trade_date']:continue
                    available=replay_lots[lot_id]['quantity']-sum(r.get(lot_id,0) for r in replay_reserved.values())
                    take=min(remaining,available)
                    if take>0:reserved[lot_id]=take;remaining-=take
                    if not remaining:break
                if remaining:issues.append('SELL_RESERVATION_REPLAY_MISMATCH')
                replay_reserved[order['id']]=reserved
            if row['event_type']=='CANCEL_CONFIRMED':replay_reserved.pop(row['order_id'],None)
            if row['event_type']=='FILL':
                fill_id=body['details'].get('fill_id');event_fill_ids.append(fill_id);fill=fills.get(fill_id);order=orders.get(row['order_id'])
                if not fill or not order:issues.append('FILL_REFERENCE_MISSING');continue
                side=order['side'];expected_cash=(1 if side=='SELL' else -1)*fill['price']*fill['quantity']-fill['commission']-fill['stamp_tax']
                if fill['order_id']!=row['order_id'] or fill['account_id']!=account_id or row['cash_delta']!=expected_cash or row['quantity_delta']!=(1 if side=='BUY' else -1)*fill['quantity'] or row['symbol']!=order['symbol']:issues.append('FILL_EVENT_MISMATCH')
                if side=='BUY':
                    matching=[lot for lot in account_lots if lot['fill_id']==fill_id]
                    if len(matching)!=1:issues.append('BUY_LOT_COVERAGE_MISMATCH')
                    else:
                        lot=matching[0]
                        if lot['id'] in replay_lots or lot['symbol']!=order['symbol'] or lot['buy_date']!=fill['trade_date']:issues.append('BUY_LOT_PROVENANCE_MISMATCH')
                        replay_lots[lot['id']]={'quantity':fill['quantity'],'cost':fill['quantity']*fill['price']+fill['commission']}
                    if fill['realized_pnl']!=0:issues.append('REALIZED_PNL_REPLAY_MISMATCH')
                elif side=='SELL':
                    remaining=fill['quantity'];consumed=0;reserved=replay_reserved.get(order['id'],{})
                    for lot_id in sorted(reserved,key=lambda key:(lots[key]['buy_date'],lots[key]['created_at'],key)):
                        state=replay_lots[lot_id];take=min(remaining,reserved[lot_id])
                        if take<=0:continue
                        if take>state['quantity'] or state['quantity']<=0:issues.append('SELL_LOT_REPLAY_MISMATCH');break
                        cost=state['cost'] if take==state['quantity'] else int((Decimal(state['cost'])*take/state['quantity']).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
                        state['quantity']-=take;state['cost']-=cost;reserved[lot_id]-=take;remaining-=take;consumed+=cost
                        if not remaining:break
                    if remaining:issues.append('SELL_LOT_REPLAY_MISMATCH')
                    if fill['realized_pnl']!=fill['quantity']*fill['price']-fill['commission']-fill['stamp_tax']-consumed:issues.append('REALIZED_PNL_REPLAY_MISMATCH')
        for lot in account_lots:
            if replay_lots.get(lot['id'])!={'quantity':lot['quantity'],'cost':lot['cost']}:issues.append('LOT_COST_REPLAY_MISMATCH')
        expected_reservations={(order_id,lot_id):qty for order_id,reserved in replay_reserved.items() for lot_id,qty in reserved.items() if qty}
        actual_reservations={(r['order_id'],r['lot_id']):r['quantity'] for r in tables['lot_reservations'] if r['order_id'] in orders and orders[r['order_id']]['account_id']==account_id}
        if expected_reservations!=actual_reservations:issues.append('LOT_RESERVATION_REPLAY_MISMATCH')
        actual_positions={};actual_frozen={}
        account_lots=[r for r in lots.values() if r['account_id']==account_id]
        for lot in account_lots:
            actual_positions[lot['symbol']]=actual_positions.get(lot['symbol'],0)+lot['quantity']
            if lot['quantity']<0 or lot['cost']<0 or lot['fill_id'] not in fills:issues.append('LOT_INVALID')
        for reservation in tables['lot_reservations']:
            lot=lots.get(reservation['lot_id']);order=orders.get(reservation['order_id'])
            if not lot or not order:issues.append('RESERVATION_ORPHAN');continue
            if lot['account_id']==account_id:
                if order['account_id']!=account_id or reservation['quantity']<=0 or reservation['quantity']>lot['quantity']:issues.append('RESERVATION_INVALID')
                actual_frozen[lot['symbol']]=actual_frozen.get(lot['symbol'],0)+reservation['quantity']
        nonzero=lambda value:{k:v for k,v in value.items() if v}
        if cash!=account['cash'] or frozen!=account['frozen_cash']:issues.append('CASH_REPLAY_MISMATCH')
        if nonzero(quantity)!=nonzero(actual_positions) or nonzero(frozen_quantity)!=nonzero(actual_frozen):issues.append('QUANTITY_REPLAY_MISMATCH')
        ownorders=[o for o in orders.values() if o['account_id']==account_id]
        if sum(o['reserved_cash'] for o in ownorders)!=account['frozen_cash']:issues.append('ORDER_FROZEN_CASH_MISMATCH')
        ownfills=[f for f in fills.values() if f['account_id']==account_id]
        if len({f['execution_id'] for f in ownfills})!=len(ownfills):issues.append('DUPLICATE_EXECUTION_ID')
        if any(f['quantity']<=0 or f['price']<=0 or f['commission']<0 or f['stamp_tax']<0 for f in ownfills):issues.append('FILL_VALUES_INVALID')
        if sorted(event_fill_ids)!=sorted(f['id'] for f in ownfills):issues.append('FILL_EVENT_COVERAGE_MISMATCH')
        from apps.api.ledger import fee,stamp
        for order in ownorders:
            if order['status']=='FILLED' and order['filled_quantity']!=order['quantity']:issues.append('ORDER_TERMINAL_QUANTITY_MISMATCH')
            if order['commission']!=fee(order['filled_notional']) or order['stamp_tax']!=(stamp(order['filled_notional']) if order['side']=='SELL' else 0):issues.append('ORDER_FEE_MISMATCH')
            subset=[f for f in ownfills if f['order_id']==order['id']]
            if order['side'] not in ('BUY','SELL') or order['quantity']<=0 or order['filled_quantity']<0 or order['filled_quantity']>order['quantity']:issues.append('ORDER_INVALID')
            for column,expected in [('filled_quantity',sum(f['quantity'] for f in subset)),('filled_notional',sum(f['quantity']*f['price'] for f in subset)),('commission',sum(f['commission'] for f in subset)),('stamp_tax',sum(f['stamp_tax'] for f in subset))]:
                if order[column]!=expected:issues.append('ORDER_FILL_TOTAL_MISMATCH')
        issues=sorted(set(issues))
        for issue in issues:_add(output,issue,scope)
        summaries.append({'account_id':account_id,'status':'MISMATCH' if issues else 'EXACT','event_count':len(events),'fill_count':len(ownfills),'event_head_sha256':previous,'replay_sha256':_sha({'cash':cash,'frozen_cash':frozen,'quantities':quantity,'frozen_quantities':frozen_quantity}),'issues':issues})
    return output,summaries


def reconcile_ledger(runtime):
    try:
        with _snapshot(runtime) as (_,connections,rows,_):
            issues,summaries=_ledger(rows,connections)
            return {'status':'MISMATCH' if issues else 'EXACT','accounts':summaries,'blockers':issues}
    except (sqlite3.Error,KeyError,TypeError,ValueError) as exc:
        if isinstance(exc,ReleaseError):raise
        _fail('RECOVERY_LEDGER_UNREADABLE','Ledger schema/data is invalid')


def blockers(runtime, cost_settlements=None):
    output=[]
    try:
        with _snapshot(runtime) as (root,connections,rows,_):
            _required(rows,output,connections)
            if any(x['code'].startswith('RECOVERY_REQUIRED_') for x in output):return output
            business=rows['business.sqlite'];ledger=rows['ledger_shadow.sqlite']
            def counts(table,code,predicate,db='business.sqlite'):
                _add(output,code,db+':'+table,sum(bool(predicate(r)) for r in rows[db][table]))
            counts('jobs','RECOVERY_JOBS_NONTERMINAL',lambda r:r['status'] not in ('SUCCEEDED','FAILED','CANCELLED'))
            counts('api_idempotency','RECOVERY_REQUEST_OUTCOME_UNKNOWN',lambda r:r['status']==0 or not isinstance(r['status'],int) or not 100<=r['status']<=599)
            controls=business['runtime_controls']
            if len(controls)!=1 or controls[0]['id']!=1 or controls[0]['stopped'] not in (0,1):
                _add(output,'RECOVERY_GLOBAL_STOP_STATE_INVALID','runtime_controls')
            reservations=business['budget_reservations'];budgets={r['category']:r for r in business['budgets']}
            counts('budget_reservations','RECOVERY_COST_INVALID',lambda r:not isinstance(r['estimate_cents'],int) or r['estimate_cents']<=0 or (r['actual_cents'] is not None and (not isinstance(r['actual_cents'],int) or r['actual_cents']<0 or r['actual_cents']>r['estimate_cents'])))
            counts('budget_reservations','RECOVERY_COST_UNKNOWN',lambda r:r['status']!='SETTLED' or r['actual_cents'] is None)
            for category,budget in budgets.items():
                rs=[r for r in reservations if r['category']==category]
                spent=sum(r['actual_cents'] for r in rs if r['status']=='SETTLED' and isinstance(r['actual_cents'],int))
                reserved=sum(r['estimate_cents'] for r in rs if r['status']!='SETTLED')
                if min(budget['spent_cents'],budget['reserved_cents'],budget['limit_cents'])<0 or budget['spent_cents']!=spent or budget['reserved_cents']!=reserved or spent+reserved>budget['limit_cents']:_add(output,'RECOVERY_BUDGET_TOTAL_MISMATCH','budget:'+category)
            _add(output,'RECOVERY_BUDGET_CATEGORY_MISSING','budget_reservations',sum(r['category'] not in budgets for r in reservations))
            counts('training_attempts','RECOVERY_TRAINING_EXECUTION_UNKNOWN',lambda r:r['status'] not in ('FINISHED','STOP_CONFIRMED'))
            counts('training_reservations','RECOVERY_TRAINING_RESERVATION_PENDING',lambda r:r['status'] not in ('SUCCEEDED','FAILED','CANCELLED','STOP_CONFIRMED'))
            attempts={(r['job_id'],r['attempt']):r for r in business['training_attempts']}
            jobs={r['id']:r for r in business['jobs']};training={r['job_id']:r for r in business['training_reservations']}
            for key,attempt in attempts.items():
                if key[0] not in jobs or key[0] not in training:_add(output,'RECOVERY_TRAINING_ORPHAN',key[0])
            for job in jobs.values():
                if job['kind']=='model_train' and job['id'] not in training:_add(output,'RECOVERY_TRAINING_BUDGET_MISSING',job['id'])
            from apps.api import training_cost_settlement as training_cost
            supplied_costs = list(cost_settlements or [])
            stored_costs = []
            for audit in business.get('audit_events', []):
                if audit['action'] == training_cost.ACTION:
                    stored = json.loads(audit['detail'])
                    try:
                        payload = stored['payload']
                        if (audit['resource'] != payload['context']['job_id'] or audit['actor'] != payload['declaration']['actor']
                                or audit['at'] != payload['at'] or audit['id'] != 'training_cost_' + stored['sha256']):
                            raise ValueError('Audit identity mismatch')
                        stored_costs.append(stored)
                    except (KeyError, TypeError, ValueError):
                        _add(output, 'RECOVERY_TRAINING_COST_SETTLEMENT_INVALID', 'audit_events')
            all_costs = stored_costs + supplied_costs
            settlements = {}
            for receipt in all_costs:
                try:
                    identifier = receipt['payload']['context']['job_id']
                    if identifier in settlements:
                        raise ValueError('Duplicate settlement evidence')
                    settlements[identifier] = receipt
                    if receipt in supplied_costs and receipt['payload']['source_binding']['source_facts_sha256'] != facts(runtime)['digest']:
                        raise ValueError('Settlement source facts changed')
                except (KeyError, TypeError, ValueError):
                    _add(output, 'RECOVERY_TRAINING_COST_SETTLEMENT_INVALID', 'training_cost_settlements')
            reconciliations={r['job_id']:r for r in business['training_reconciliations']}
            bindings={(r['job_id'],r['attempt']):r for r in business['training_process_bindings']}
            for job_id,reservation in training.items():
                snapshot=json.loads(reservation['snapshot'])
                if _sha(snapshot)!=reservation['sha256']:_add(output,'RECOVERY_TRAINING_SNAPSHOT_INVALID',job_id)
                declared_known = False
                if job_id in settlements:
                    try:
                        ctx = training_cost.context(jobs[job_id], reservation,
                            [a for (j, _), a in attempts.items() if j == job_id], reconciliations.get(job_id))
                        training_cost.validate_receipt(settlements[job_id], ctx)
                        declared_known = True
                    except (KeyError, TypeError, ValueError):
                        _add(output, 'RECOVERY_TRAINING_COST_SETTLEMENT_INVALID', job_id)
                if not declared_known and (not isinstance(snapshot,dict) or not isinstance(snapshot.get('cost_basis'),dict) or snapshot['cost_basis'].get('total_cost_status')!='KNOWN'):
                    _add(output,'RECOVERY_TRAINING_TOTAL_COST_UNKNOWN',job_id)
                if reservation['status']=='STOP_CONFIRMED':
                    receipt=reconciliations.get(job_id);job=jobs.get(job_id)
                    proof=json.loads(receipt['payload']) if receipt else None
                    binding=bindings.get((job_id,job['attempt'])) if job else None
                    binding_payload=json.loads(binding['payload']) if binding else None
                    valid=(isinstance(proof,dict) and isinstance(binding_payload,dict) and receipt and binding and job
                           and _sha(proof)==receipt['sha256'] and _sha(binding_payload)==binding['sha256']
                           and proof.get('job_id')==job_id and proof.get('binding_sha256')==binding['sha256']
                           and isinstance(proof.get('request'),dict)
                           and proof['request'].get('expected_attempt')==job['attempt']
                           and proof['request'].get('expected_fence')==job['fence']
                           and binding['fence']==job['fence']
                           and binding_payload.get('job_id')==job_id
                           and binding_payload.get('attempt')==job['attempt']
                           and binding_payload.get('fence')==job['fence']
                           and binding_payload.get('status')=='CAPTURED_MANAGED_PROCESS'
                           and isinstance(binding_payload.get('domain'),dict) and bool(binding_payload['domain'])
                           and isinstance(binding_payload.get('process'),dict)
                           and type(binding_payload['process'].get('pid')) is int
                           and binding_payload['process']['pid']>0
                           and type(binding_payload['process'].get('created')) in (int,float)
                           and proof.get('released')=='CONCURRENCY_ONLY' and type(proof.get('attempts_refunded')) is int
                           and proof['attempts_refunded']==0 and isinstance(proof.get('probe'),dict)
                           and proof['probe'].get('stopped_confirmed') is True
                           and proof['probe'].get('status') in ('DEAD','ZOMBIE','PID_REUSED')
                           and attempts.get((job_id,job['attempt']),{}).get('status')=='STOP_CONFIRMED')
                    if not valid:_add(output,'RECOVERY_TRAINING_STOP_PROOF_MISSING',job_id)
                    if not declared_known and (not isinstance(proof,dict) or proof.get('total_cost_status')!='KNOWN'):
                        _add(output,'RECOVERY_TRAINING_TOTAL_COST_UNKNOWN',job_id)
            for job_id in set(settlements) - set(training):
                _add(output, 'RECOVERY_TRAINING_COST_SETTLEMENT_ORPHAN', job_id)
            counts('orders','RECOVERY_ORDER_NOT_CLOSED',lambda r:r['status'] not in ('FILLED','CANCELLED'),db='ledger_shadow.sqlite')
            counts('orders','RECOVERY_ORDER_FROZEN',lambda r:r['reserved_cash']!=0,db='ledger_shadow.sqlite')
            counts('accounts','RECOVERY_ACCOUNT_RESTRICTED',lambda r:r['restricted']!=0 or r['environment']!='shadow' or r['frozen_cash']!=0,db='ledger_shadow.sqlite')
            _add(output,'RECOVERY_LOT_RESERVATIONS','ledger_shadow.sqlite:lot_reservations',len(ledger['lot_reservations']))
            last={}
            for row in ledger['reconciliations']:
                if row['account_id'] not in last or (row['created_at'],row['id'])>(last[row['account_id']]['created_at'],last[row['account_id']]['id']):last[row['account_id']]=row
            for account_id,row in last.items():
                if row['status']!='MATCH' or json.loads(row['differences']):_add(output,'RECOVERY_RECONCILIATION_MISMATCH','account:'+account_id)
            if 'ledger_account_restrictions' in ledger:
                counts('ledger_account_restrictions','RECOVERY_ACCOUNT_REASON_RESTRICTED',lambda r:r['status']=='ACTIVE',db='ledger_shadow.sqlite')
            if 'ledger_exit_intents' in ledger:
                counts('ledger_exit_intents','RECOVERY_PENDING_EXIT_UNRESOLVED',lambda r:r['status']!='COMPLETED' or r['remaining_qty']!=0,db='ledger_shadow.sqlite')
            if 'ledger_obligations' in ledger:
                counts('ledger_obligations','RECOVERY_ACCOUNT_OBLIGATION_UNSETTLED',lambda r:r['remaining']!=0,db='ledger_shadow.sqlite')
            issues,_=_ledger(rows,connections);output.extend(issues)
            counts('shadow_accounts','RECOVERY_SHADOW_PAUSED_OR_ENABLED',lambda r:r['paused']!=0 or r['enabled']!=0)
            counts('shadow_daily_runs','RECOVERY_SHADOW_RUN_UNRESOLVED',lambda r:r['status'] not in ('COMPLETED','RECONCILED_MISSING'))
            shadow_heads={}
            for row in sorted(business['shadow_events'],key=lambda r:r['seq']):
                body={k:row[k] for k in ('account_id','at','kind','previous_sha')};body['data']=json.loads(row['data'])
                if row['previous_sha']!=shadow_heads.get(row['account_id'],'') or _sha(body)!=row['sha']:_add(output,'RECOVERY_SHADOW_HASH_MISMATCH','shadow_account:'+row['account_id'])
                shadow_heads[row['account_id']]=row['sha']
            for publication in rows['artifact_publication.sqlite']['artifact_publications']:
                if publication['state']!='PUBLISHED':_add(output,'RECOVERY_ARTIFACT_UNRESOLVED','publication:'+publication['id']);continue
                from apps.api import artifact_publication as ap
                try:
                    manifest=ap._manifest(root,publication)  # Read-only actual bytes/manifest hash validation.
                    target=ap.DOMAIN_TARGETS.get(publication['owner_kind'])
                    if not target:raise ValueError('Unknown owner')
                    db,table,column=target;key=ap.TARGET_KEYS.get(publication['owner_kind'],'id')
                    owner=connections[db].execute('SELECT * FROM '+_quote(table)+' WHERE '+_quote(key)+'=?',(publication['owner_id'],)).fetchone()
                    value=json.loads(owner[column]) if owner else None
                    if not isinstance(value,dict) or ap.owner_reference(value).get('publication_id')!=publication['id']:raise ValueError('Owner reference mismatch')
                    if publication['owner_kind']=='job_result' and owner['status'] not in ('SUCCEEDED','FAILED'):raise ValueError('Nonterminal owner')
                    if publication['owner_kind']=='api_response' and owner['status']==0:raise ValueError('Unknown outcome')
                except Exception:_add(output,'RECOVERY_ARTIFACT_OWNER_OR_HASH_INVALID','publication:'+publication['id'])
            if 'artifact_migrations.sqlite' in rows:
                for row in rows['artifact_migrations.sqlite'].get('migrations',[]):
                    if row['status'] not in ('APPLIED','ROLLED_BACK'):_add(output,'RECOVERY_ARTIFACT_MIGRATION_UNRESOLVED','migration:'+row['id'])
        return output
    except ReleaseError as exc:
        return output+[{'code':exc.code,'scope':'runtime','count':1,'message':str(exc)}]
    except (sqlite3.Error,KeyError,TypeError,ValueError):
        return output+[{'code':'RECOVERY_SCHEMA_OR_DATA_INVALID','scope':'runtime','count':1,'message':'Required recovery facts could not be safely interpreted'}]
