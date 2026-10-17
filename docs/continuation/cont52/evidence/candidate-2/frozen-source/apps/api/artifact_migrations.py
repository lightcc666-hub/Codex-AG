"""Explicit, backed-up legacy artifact adoption; never invent historical publication."""
from __future__ import annotations
import hashlib
import json
import os
import sqlite3
from pathlib import Path
from fastapi import HTTPException
from .core import database, now, uid
from . import artifact_publication as ap

JOURNAL = 'artifact_migrations.sqlite'
TARGETS = {**ap.DOMAIN_TARGETS, 'document_selection': ('research_catalog.sqlite','document_task','data')}


def _sha(raw): return hashlib.sha256(raw).hexdigest()
def _raw(value): return b'' if value is None else value.encode()
def _encode(value): return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _init(var_dir):
    with database(var_dir, JOURNAL) as conn:
        conn.execute('''CREATE TABLE IF NOT EXISTS migrations(
          id TEXT PRIMARY KEY,owner_kind TEXT NOT NULL,owner_id TEXT NOT NULL,
          status TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,
          snapshot_path TEXT NOT NULL,before_sha256 TEXT NOT NULL,after_sha256 TEXT,
          publication_id TEXT,backup_receipt TEXT NOT NULL,error_code TEXT)''')
        if 'expected_after_sha256' not in {r[1] for r in conn.execute('PRAGMA table_info(migrations)')}:
            conn.execute('ALTER TABLE migrations ADD COLUMN expected_after_sha256 TEXT')
        if 'before_is_null' not in {r[1] for r in conn.execute('PRAGMA table_info(migrations)')}:
            conn.execute('ALTER TABLE migrations ADD COLUMN before_is_null INTEGER NOT NULL DEFAULT 0')


def migration_status(var_dir):
    path = Path(var_dir).resolve()/JOURNAL
    if not path.is_file(): return {'items': []}
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as conn:
        conn.row_factory=sqlite3.Row
        return {'items':[dict(r) for r in conn.execute('SELECT * FROM migrations ORDER BY created_at,id')]}


def _update(var_dir, identifier, status, **fields):
    allowed={'after_sha256','publication_id','error_code','expected_after_sha256'}
    if set(fields)-allowed: raise ValueError('invalid migration field')
    with database(var_dir,JOURNAL) as conn:
        conn.execute('UPDATE migrations SET status=?,updated_at=?'+''.join(', '+k+'=?' for k in fields)+' WHERE id=?',
                     (status,now(),*fields.values(),identifier))


def _finalize(var_dir, identifier, current):
    record=next(r for r in migration_status(var_dir)['items'] if r['id']==identifier)
    checksum=_sha(current.encode()) if current is not None else None
    if checksum != record.get('expected_after_sha256'):
        ap.fail('MIGRATION_CONFLICT','迁移激活后对象发生修改，保留当前对象并等待核对')
    _update(var_dir,identifier,'APPLIED',after_sha256=checksum)


def _read(conn, table, column, identifier, key="id"):
    row=conn.execute(f'SELECT {column} FROM {table} WHERE {key}=?',(identifier,)).fetchone()
    return row[0] if row else None


def _backup_row(receipt, name, table, column, identifier, key="id"):
    path=Path(receipt['source'])/name
    # Receipt verifies the backup, but this comparison establishes row coverage.
    if not path.is_file(): ap.fail('MIGRATION_BACKUP_COVERAGE','备份未覆盖此数据库')
    with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True) as conn:
        row=conn.execute(f'SELECT {column} FROM {table} WHERE {key}=?',(identifier,)).fetchone()
        if row is None:ap.fail('MIGRATION_BACKUP_COVERAGE','备份未覆盖此对象')
        return row[0]


def _needs(kind,value):
    if kind=='document_selection': return isinstance(value,dict) and value.get('kind')=='document_translate' and 'segments' in value
    if kind in ('api_response','job_result'):
        return not isinstance(value,dict) or value.get('artifact_encoding')!='payload-reference-v1' or bool(value.get('publication_intent'))
    if value.get('publication_intent'): return True
    if kind=='manual_parse' and not value.get('sha256') and not value.get('publication_ref'): return False
    if kind.startswith('manual_'): return value.get('artifact_encoding')!='reference-v1'
    if kind=='dataset': return value.get('status')=='PASS' and not value.get('publication_ref')
    if kind=='model': return value.get('status')=='COMPLETED' and bool(value.get('artifact')) and not value.get('publication_ref')
    return not value.get('publication_ref')


def _validated_payload(var_dir,kind,value,status=None):
    if kind=='document_selection':
        from .document_jobs import translation_selection,published
        selected=translation_selection(var_dir,value)
        parsed=published(var_dir,'document_parse',value['parse_id'])
        converted={k:v for k,v in value.items() if k!='segments'}
        converted['segment_selection']={'parse_id':value['parse_id'],'parse_result_sha256':parsed['result_sha256'],'segment_ids':[s['id'] for s in selected]}
        return converted
    if kind=="api_response": return {"http_status":int(status),"body":value}
    if kind=="job_result": return {"result":value}
    if kind=='dataset':
        from .data import load_rows
        load_rows(var_dir,value['id'])
        return None
    if kind=='model':
        with database(var_dir) as conn:
            job=conn.execute('SELECT status FROM jobs WHERE id=?',(value.get('job_id'),)).fetchone()
        if not job or job[0]!='SUCCEEDED': ap.fail('MIGRATION_JOB_PENDING','模型任务尚未成功')
        artifact=value['artifact'];path=ap._path(Path(var_dir),artifact['path'])
        if not str(artifact['path']).startswith('models/') or ap._sha(path)!=artifact['sha256']:
            ap.fail('MODEL_ARTIFACT_INTEGRITY','旧模型摘要或路径异常')
        parsed=json.loads(path.read_text(),parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite')))
        if not isinstance(parsed,dict) or parsed.get('model_type')!='ridge' or not isinstance(parsed.get('feature_order'),list):
            ap.fail('ARTIFACT_STRUCTURE_INVALID','旧模型结构不可认领')
        return None
    if kind.startswith('manual_'):
        from .library import verify_manual_publication,verify_asset
        value=dict(value);verify_manual_publication(var_dir,value)
        if kind=='manual_parse': verify_asset(Path(var_dir),value)
        if not isinstance(value.get('segments'),list): ap.fail('ARTIFACT_STRUCTURE_INVALID','旧资料结构不完整')
    else:
        from .document_jobs import require_job_succeeded
        require_job_succeeded(var_dir,value.get('job_id'))
        if not isinstance(value.get('segments'),list): ap.fail('ARTIFACT_STRUCTURE_INVALID','旧任务产物结构不完整')
        # Existing result digest covers the original worker result only.
        from .models import digest
        unsigned={k:v for k,v in value.items() if k not in ('result_sha256','job_id','publication_status','created_at','publication_ref')}
        if digest(unsigned)!=value.get('result_sha256'): ap.fail('ARTIFACT_CONTENT_INTEGRITY','旧任务结果摘要不匹配')
    return {k:v for k,v in value.items() if k not in ('publication_ref','publication_status','artifact_encoding')}


def _adopt(var_dir,kind,value,identifier,payload,owner_id):
    if kind not in ('api_response','job_result') and value.get('publication_ref'):
        ap.verify_publication(var_dir,value['publication_ref'])
        return value['publication_ref']
    if kind in ('dataset','model'):
        artifact=value if kind=='dataset' else value['artifact']
        path=ap._path(Path(var_dir),artifact['path'])
        raw=path.read_bytes()
        def validate(candidate):
            if _sha(candidate.read_bytes())!=artifact['sha256']: ap.fail('ARTIFACT_CONTENT_INTEGRITY','认领字节发生变化')
        return ap.stage_file(var_dir,kind,value['id'],value.get('job_id') or identifier,
                             lambda p:p.write_bytes(raw),validate,artifact['path'],
                             provenance={'kind':'LEGACY_ADOPTION','verified_at':now(),'migration_id':identifier,'historical_publication_claimed':False})
    return ap.stage_json(var_dir,kind,owner_id,(value.get('job_id') if isinstance(value,dict) else None) or (owner_id if kind=='job_result' else identifier),payload,
                         provenance={'kind':'LEGACY_ADOPTION','verified_at':now(),'migration_id':identifier,'historical_publication_claimed':False})


def migrate_artifacts(var_dir, *, backup_id: str, limit=100):
    from .platform import verify_migration_backup
    from . import data, models, library, document_jobs, response_payloads  # Register read-only owner resolvers, no schema initialization.
    receipt=verify_migration_backup(var_dir,backup_id)
    if type(limit)!=int or not 1<=limit<=10000: raise ValueError('limit must be 1..10000')
    _init(var_dir)
    report={'completed':[],'skipped':[],'failed':[],'has_more':False}
    processed=0
    for kind,(name,table,column) in TARGETS.items():
        key=ap.TARGET_KEYS.get(kind,'id')
        path=Path(var_dir)/name
        if not path.is_file(): continue
        with database(var_dir,name) as conn:
            if not conn.execute('SELECT 1 FROM sqlite_master WHERE type="table" AND name=?',(table,)).fetchone(): continue
            status_column=',status' if kind in ('api_response','job_result') else ''
            condition=" WHERE status!=0" if kind=='api_response' else " WHERE status='SUCCEEDED' OR (status='FAILED' AND result IS NOT NULL)" if kind=='job_result' else ''
            rows=list(conn.execute(f'SELECT {key},{column}{status_column} FROM {table}{condition} ORDER BY {key}'))
        for row in rows:
            identifier=None
            try:
                value=json.loads(row[1]) if row[1] is not None else None
                if not _needs(kind,value):
                    prior=next((r for r in reversed(migration_status(var_dir)['items']) if r['owner_kind']==kind and r['owner_id']==row[0] and r['status'] in ('PREPARED','FAILED')),None)
                    if prior and prior.get('expected_after_sha256') == _sha(row[1].encode()):
                        if kind=='document_selection':
                            from .document_jobs import translation_selection
                            translation_selection(var_dir,value)
                        else:ap.verify_publication(var_dir,value['publication_ref'])
                        _update(var_dir,prior['id'],'APPLIED',after_sha256=_sha(row[1].encode()))
                        report['completed'].append(prior['id'])
                    continue
                if processed>=limit: report['has_more']=True;continue
                processed+=1
                previous=next((r for r in reversed(migration_status(var_dir)['items']) if r['owner_kind']==kind and r['owner_id']==row[0] and r['status'] not in ('ROLLED_BACK',)),None)
                if isinstance(value,dict) and value.get('publication_intent'):
                    if not previous: ap.fail('MIGRATION_PENDING_PUBLICATION','请先恢复现有发布意图')
                    snapshot=ap._path(Path(var_dir),previous['snapshot_path']).read_bytes()
                    if _sha(snapshot)!=previous['before_sha256'] or _backup_row(receipt,name,table,column,row[0],key)!=(None if previous.get('before_is_null') else snapshot.decode()):
                        ap.fail('MIGRATION_BACKUP_COVERAGE','恢复迁移的原始对象未被当前备份覆盖')
                    identifier=previous['id'];ap._publish_committed(var_dir,value['publication_intent'])
                    with database(var_dir,name) as conn: current=_read(conn,table,column,row[0],key)
                    _finalize(var_dir,identifier,current)
                    report['completed'].append(identifier);continue
                if _backup_row(receipt,name,table,column,row[0],key)!=row[1]:
                    ap.fail('MIGRATION_BACKUP_COVERAGE','当前对象与已验证备份不一致，请创建新备份')
                with database(var_dir),database(var_dir,'research_catalog.sqlite'):
                    with database(var_dir,name) as conn:
                        if _read(conn,table,column,row[0],key)!=row[1]: ap.fail('MIGRATION_CONFLICT','对象已改变，迁移停止')
                        payload=_validated_payload(var_dir,kind,value,row[2] if len(row)>2 else None)
                        identifier=uid('migration');snapshot=f'artifact_migration_snapshots/{identifier}.json'
                        destination=ap._path(Path(var_dir),snapshot);destination.parent.mkdir(parents=True,exist_ok=True)
                        with destination.open('xb') as stream: stream.write(_raw(row[1]));stream.flush();os.fsync(stream.fileno())
                        with database(var_dir,JOURNAL) as journal:
                            journal.execute('INSERT INTO migrations(id,owner_kind,owner_id,status,created_at,updated_at,snapshot_path,before_sha256,after_sha256,publication_id,backup_receipt,error_code,before_is_null) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                                (identifier,kind,row[0],'PREPARED',now(),now(),snapshot,_sha(_raw(row[1])),None,None,_encode(receipt),None,int(row[1] is None)))
                        reference=None if kind=='document_selection' else _adopt(var_dir,kind,value,identifier,payload,row[0])
                        result=({'artifact_encoding':'payload-reference-v1'} if kind in ('api_response','job_result') else dict(value));result['publication_ref']=reference
                        if kind=='document_selection':result=payload
                        if kind.startswith('manual_'):
                            from .library import reference_envelope
                            result=reference_envelope(result)
                        elif kind in ('document_parse','document_translation'):
                            result={k:result[k] for k in ('id','task_id','job_id','result_sha256','created_at','publication_ref') if k in result}
                        # Already-published CONT06 references need only reference-only conversion.
                        if reference and ap._record(var_dir,reference['publication_id'])['state']!='PUBLISHED':result=ap.pending_value(result)
                        encoded=_encode(result)
                        activated=json.loads(encoded)
                        activated.pop('publication_intent',None)
                        activated['publication_ref']=reference
                        if kind=='dataset':activated['publication_status']='PUBLISHED'
                        expected_after=_sha(json.dumps(activated,ensure_ascii=False).encode())
                        conn.execute(f'UPDATE {table} SET {column}=? WHERE {key}=? AND {column} IS ?',(encoded,row[0],row[1]))
                        if kind.startswith('manual_'):
                            from .library import _refresh_index
                            item_id=value.get('item_id')
                            if not item_id and value.get('version_id'):
                                parent=conn.execute('SELECT item_id FROM research_version WHERE id=?',(value['version_id'],)).fetchone()
                                item_id=parent[0] if parent else None
                            if item_id:_refresh_index(conn,item_id)
                        _update(var_dir,identifier,'PREPARED',publication_id=reference['publication_id'] if reference else None,after_sha256=_sha(encoded.encode()),expected_after_sha256=(expected_after if result.get('publication_intent') else _sha(encoded.encode())))
                        if reference:ap.bind_after_commit(var_dir,reference['publication_id'],name)
                with database(var_dir,name) as conn: current=_read(conn,table,column,row[0],key)
                _finalize(var_dir,identifier,current)
                report['completed'].append(identifier)
            except (HTTPException,ValueError,OSError,sqlite3.Error,KeyError,TypeError) as exc:
                code=exc.detail.get('code','MIGRATION_FAILED') if isinstance(exc,HTTPException) and isinstance(exc.detail,dict) else 'MIGRATION_FAILED'
                if identifier:_update(var_dir,identifier,'FAILED',error_code=code)
                report['failed'].append({'owner_kind':kind,'owner_id':row[0],'code':code})
    return report


def rollback_artifact_migration(var_dir,migration_id):
    record=next((x for x in migration_status(var_dir)['items'] if x['id']==migration_id),None)
    if not record: ap.fail('MIGRATION_NOT_FOUND','迁移记录不存在')
    if record['status']=='ROLLED_BACK':return {'id':migration_id,'status':'ROLLED_BACK'}
    original=ap._path(Path(var_dir),record['snapshot_path']).read_bytes()
    if _sha(original)!=record['before_sha256']:ap.fail('MIGRATION_SNAPSHOT_INTEGRITY','回滚快照摘要不匹配')
    name,table,column=TARGETS[record['owner_kind']]
    key=ap.TARGET_KEYS.get(record['owner_kind'],'id')
    with database(var_dir,name) as conn:
        row=conn.execute(f'SELECT {column} FROM {table} WHERE {key}=?',(record['owner_id'],)).fetchone()
        current=row[0] if row is not None else None
        if row is None or (current is None and not record.get('before_is_null')) or _sha(_raw(current)) not in (record['after_sha256'],record['before_sha256'],record.get('expected_after_sha256')):
            ap.fail('MIGRATION_ROLLBACK_CONFLICT','对象已发生后续修改，拒绝覆盖')
        conn.execute(f'UPDATE {table} SET {column}=? WHERE {key}=?',(None if record.get('before_is_null') else original.decode(),record['owner_id']))
    _update(var_dir,migration_id,'ROLLED_BACK')
    return {'id':migration_id,'status':'ROLLED_BACK'}
