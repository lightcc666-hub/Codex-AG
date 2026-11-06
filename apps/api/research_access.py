"""Append-only research access history and trusted API-level holdout read bounds.

This is not OS isolation: an owner already possessing source files can inspect them.
"""
from __future__ import annotations
import json,sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date,timedelta
from pathlib import Path
from fastapi import HTTPException
from .core import database,digest,now
from .data import aware,SHANGHAI
_scope=ContextVar('walkforward_trusted_read_scope',default=None)

def fail(code,message):raise HTTPException(409,{'code':code,'message':message})
def init_db(var):
    with database(var) as c:
        c.executescript('''CREATE TABLE IF NOT EXISTS research_access_events(
          sequence INTEGER PRIMARY KEY,payload TEXT NOT NULL,sha256 TEXT NOT NULL);
        CREATE TRIGGER IF NOT EXISTS research_access_update BEFORE UPDATE ON research_access_events BEGIN SELECT RAISE(ABORT,'research access history immutable'); END;
        CREATE TRIGGER IF NOT EXISTS research_access_delete BEFORE DELETE ON research_access_events BEGIN SELECT RAISE(ABORT,'research access history retained'); END;
        CREATE TABLE IF NOT EXISTS walkforward_registrations(
          id TEXT PRIMARY KEY,dataset_id TEXT NOT NULL,dataset_sha256 TEXT NOT NULL,
          start_date TEXT NOT NULL,development_end TEXT NOT NULL,holdout_start TEXT NOT NULL,holdout_end TEXT NOT NULL,created_at TEXT NOT NULL);
        CREATE TRIGGER IF NOT EXISTS walkforward_registration_update BEFORE UPDATE ON walkforward_registrations BEGIN SELECT RAISE(ABORT,'walkforward registration immutable'); END;
        CREATE TRIGGER IF NOT EXISTS walkforward_registration_delete BEFORE DELETE ON walkforward_registrations BEGIN SELECT RAISE(ABORT,'walkforward registration retained'); END;''')

def _read(var):
    path=Path(var).resolve()/'business.sqlite'
    if not path.exists():return [],[],[]
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as c:
        c.row_factory=sqlite3.Row
        if not c.execute("SELECT 1 FROM sqlite_master WHERE name='research_access_events'").fetchone():return [],[],[]
        events=[];previous=None
        for ordinal,row in enumerate(c.execute('SELECT * FROM research_access_events ORDER BY sequence'),1):
            item=json.loads(row['payload'])
            if row['sequence']!=ordinal or item['sequence']!=ordinal or item['previous_sha256']!=previous or digest(item)!=row['sha256']:
                fail('RESEARCH_ACCESS_HISTORY_INTEGRITY','研究访问历史序号、摘要或前序链不一致')
            events.append({**item,'sha256':row['sha256']});previous=row['sha256']
        registrations=[dict(row) for row in c.execute('SELECT * FROM walkforward_registrations ORDER BY created_at,id')]
        legacy=[dict(row) for row in c.execute('SELECT * FROM model_holdout_access ORDER BY accessed_at,id')] if c.execute("SELECT 1 FROM sqlite_master WHERE name='model_holdout_access'").fetchone() else []
    return registrations,events,legacy

def record_event(var,kind,*,plan_id=None,dataset_id=None,start_date=None,end_date=None,actor='trusted_api',details=None):
    with database(var) as c:
        rows=c.execute('SELECT * FROM research_access_events ORDER BY sequence').fetchall();previous=None
        for n,row in enumerate(rows,1):
            value=json.loads(row['payload'])
            if row['sequence']!=n or value['sequence']!=n or value['previous_sha256']!=previous or digest(value)!=row['sha256']:fail('RESEARCH_ACCESS_HISTORY_INTEGRITY','访问记录链不一致')
            previous=row['sha256']
        item={'sequence':len(rows)+1,'kind':kind,'plan_id':plan_id,'dataset_id':dataset_id,'start_date':start_date,'end_date':end_date,'actor':actor,'recorded_at':now(),'details':details or {},'previous_sha256':previous}
        c.execute('INSERT INTO research_access_events VALUES(?,?,?)',(item['sequence'],json.dumps(item,ensure_ascii=False),digest(item)))
    return {**item,'sha256':digest(item)}

def _overlap(a,b,c,d):return a<=d and c<=b

def state(var,identifier):
    regs,events,legacy=_read(var);reg=next((r for r in regs if r['id']==identifier),None)
    if not reg:fail('WALKFORWARD_REGISTRATION_MISSING','逐折计划的永久登记缺失')
    start,end=reg['holdout_start'],reg['holdout_end']
    relevant=[e for e in events if e['start_date'] and e['end_date'] and _overlap(start,end,e['start_date'],e['end_date'])]
    old=[r for r in legacy if _overlap(start,end,r['start_date'],r['end_date'])]
    final=[e for e in relevant if e['kind']=='FINAL_ACCESS_RESERVED']
    reads=[e for e in relevant if e['kind'] in ('DATA_READ','LEGACY_MODEL_ACCESS_RESERVED','DEVELOPMENT_ACCESS_RESERVED')]
    return {'holdout_range':{'start':start,'end':end},'api_seal_status':'FINAL_ACCESS_RESERVED_OR_EXPOSED' if final else 'SEALED_FOR_SELECTION',
            'overlapping_final_reservations':len(final),'legacy_overlapping_reservations':len(old),'legacy_access_ids':[r['id'] for r in old],'other_recorded_exposures':len(reads),
            'overlapping_plan_ids':[r['id'] for r in regs if _overlap(start,end,r['holdout_start'],r['holdout_end'])],
            'events':relevant,'event_head_sha256':events[-1]['sha256'] if events else None,
            'assessment':'PREVIOUSLY_EXPOSED_EXPLORATORY' if final or old or reads else 'OWNER_HELD_HISTORICAL_DATA_EXPLORATORY',
            'prior_exposure_detected':bool(final or old or reads),'fresh_unbiased_evidence':False,'blind_test':False,'scope':'TRUSTED_API_READ_BOUNDARY_NOT_OS_OR_OWNER_FILE_ISOLATION',
            'scope_matching':'CONSERVATIVE_DATE_OVERLAP_ACROSS_SNAPSHOTS_AND_NAMES','failed_and_cancelled_reservations_retained':True}

def lineage(var,identifier):
    regs,events,legacy=_read(var);view=state(var,identifier)
    return {'events':[e for e in events if e['plan_id']==identifier or e in view['events']],
            'legacy_accesses':[r for r in legacy if r['id'] in view['legacy_access_ids']], 'access_state':view}

def _covered(start,end,exposures):
    cursor=date.fromisoformat(start);last=date.fromisoformat(end)
    for a,b in sorted(exposures):
        low,high=date.fromisoformat(a),date.fromisoformat(b)
        if high<cursor:continue
        if low>cursor:return False
        cursor=max(cursor,high+timedelta(days=1))
        if cursor>last:return True
    return cursor>last

@contextmanager
def bounded_access(var,identifier,phase,*,start_date=None):
    regs,events,_=_read(var);reg=next((r for r in regs if r['id']==identifier),None)
    if not reg or phase not in ('DEVELOPMENT','FINAL'):fail('WALKFORWARD_ACCESS_CONTEXT','未知研究读取上下文')
    if phase=='FINAL' and not any(e['kind']=='FINAL_ACCESS_RESERVED' and e['plan_id']==identifier for e in events):fail('WALKFORWARD_FINAL_NOT_RESERVED','最终数据读取必须先持久预约，失败也保留')
    scope={'var':str(Path(var).resolve()),'plan_id':identifier,'dataset_id':reg['dataset_id'],'start':start_date or (reg['holdout_start'] if phase=='FINAL' else reg['start_date']),
           'end':reg['development_end'] if phase=='DEVELOPMENT' else reg['holdout_end'],'phase':phase}
    token=_scope.set(scope)
    try:yield scope
    finally:_scope.reset(token)

def read_bounds(var,meta,as_of=None):
    """Called before Parquet semantic reads; returns a registered projection bound."""
    regs,events,_=_read(var)
    if not regs:return None
    scope=_scope.get();start,end=meta['start_date'],meta['end_date']
    # Unrelated historical datasets retain their full normalization integrity
    # checks. Use the complete file interval, never an as-of truncated interval:
    # returning None permits the legacy loader to read the whole file.
    if not scope and not any(_overlap(start,end,r['holdout_start'],r['holdout_end']) for r in regs):
        return None
    if scope:
        if scope['var']!=str(Path(var).resolve()) or scope['dataset_id']!=meta['id']:fail('WALKFORWARD_ACCESS_CONTEXT','数据读取越过固定计划上下文')
        start=max(start,scope['start']);end=min(end,scope['end'])
    elif as_of is not None:end=min(end,aware(as_of).astimezone(SHANGHAI).date().isoformat())
    exposures=[(e['start_date'],e['end_date']) for e in events if e['kind']=='FINAL_ACCESS_RESERVED']
    for reg in regs:
        if not _overlap(start,end,reg['holdout_start'],reg['holdout_end']):continue
        a,b=max(start,reg['holdout_start']),min(end,reg['holdout_end'])
        if not _covered(a,b,exposures):fail('SEALED_HOLDOUT_ACCESS','该日期范围已封存；开发或旧入口不能读取最终保留集，请使用已冻结选择的独立最终评价')
    if not scope and as_of is None:return None
    return {'start':start,'end':end,'plan_id':scope['plan_id'] if scope else None,'phase':scope['phase'] if scope else 'PUBLIC_ALREADY_EXPOSED'}


def model_exposure(var, experiment_id, reservation_id):
    """Current read overlay; never rewrites a model's frozen run-time evidence."""
    _, events, legacy = _read(var)
    # The append-only event must not disappear from the current projection if a
    # mutable legacy reservation row is deleted or its immutable identity changes.
    by_id = {row['id']: row for row in legacy}
    for event in events:
        if event['kind'] != 'LEGACY_MODEL_ACCESS_RESERVED':
            continue
        row = by_id.get(event['details'].get('legacy_access_id'))
        if row is None or any(row[key] != event[key] for key in ('dataset_id','start_date','end_date')) or row['experiment_id'] != event['details'].get('experiment_id'):
            fail('RESEARCH_ACCESS_HISTORY_INTEGRITY','模型预约与不可变访问记录不一致，不能判为未复用')
    own = next((r for r in legacy if r['id'] == reservation_id and r['experiment_id'] == experiment_id), None)
    base = {'assessment': 'EXPLORATORY', 'blind_test': False, 'fresh_unbiased_evidence': False,
            'scope_matching': 'CONSERVATIVE_FULL_SNAPSHOT_DATE_OVERLAP_ACROSS_NAMES_AND_DATASETS',
            'failed_and_cancelled_reservations_retained': True,
            'history_limit': 'TRUSTED_LOCAL_RECORDS_NOT_OS_ISOLATION_OR_ANTI_ROLLBACK_PROOF',
            'event_head_sha256': events[-1]['sha256'] if events else None}
    if own is None:
        return {**base, 'status': 'HISTORY_UNAVAILABLE' if reservation_id else 'NOT_RESERVED',
                'current_reuse_detected': None, 'reason': 'Own reservation not verifiable; absence is not unexposed evidence.'}
    start, end = own['start_date'], own['end_date']
    others = [r for r in legacy if r['id'] != own['id'] and _overlap(start,end,r['start_date'],r['end_date'])]
    wf = [e for e in events if e['kind'] in ('FINAL_ACCESS_RESERVED','DEVELOPMENT_ACCESS_RESERVED')
          and e['start_date'] and e['end_date'] and _overlap(start,end,e['start_date'],e['end_date'])]
    reused = bool(others or wf)
    return {**base, 'status': 'OVERLAPPING_RESEARCH_REUSE' if reused else 'NO_OTHER_RESERVATION_RECORDED',
            'current_reuse_detected': reused, 'own_access_id': own['id'],
            'observed_range': {'start': start, 'end': end},
            'other_model_reservations': len(others),
            'other_model_accesses': [{k:r[k] for k in ('id','experiment_id','dataset_id','start_date','end_date','purpose')} for r in others],
            'walkforward_reservations': len(wf),
            'walkforward_events': [{k:e[k] for k in ('sequence','kind','plan_id','start_date','end_date')} for e in wf],
            'warning': 'Reservations include failed/cancelled attempts and full input windows, not proven final-label reads. External or unrecorded use remains unknown.'}
