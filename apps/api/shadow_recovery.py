"""Read-only recovery evidence. No proof producer exists for crashed process trees."""
import json
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import stat
from fastapi import HTTPException
from .core import digest
from .workbench_writer import owner_session, WriterUnavailable


def _pin_status(root,path):
    # Do not create a new pin and mistake it for continuity from before the crash.
    from .workbench_writer import _owners
    sessions=owner_session(root)
    if not sessions:return 'UNVERIFIABLE_NO_CURRENT_OWNER'
    for directory in (root,*root.parents):
        owner=_owners.get((os.getpid(),str(directory)))
        if owner is None:continue
        with owner.storage_lock:
            fd=owner.storage_handles.get(str(path))
            if fd is None:return 'UNVERIFIABLE_NO_EXISTING_PIN'
            opened=os.fstat(fd);named=path.stat(follow_symlinks=False)
            if (not stat.S_ISREG(named.st_mode) or named.st_nlink!=1 or opened.st_nlink!=1 or
                    (opened.st_dev,opened.st_ino)!=(named.st_dev,named.st_ino)):
                raise WriterUnavailable('WORKBENCH_STORAGE_IDENTITY_CHANGED')
    return 'CURRENT_SESSION_PIN_VERIFIED_ONLY'


def preview(var,run_id):
    from .shadow_runtime import check_history
    result={'schema_version':'shadow-crash-recovery-preview-v1','run_id':run_id,
            'status':'BLOCKED','recovery_allowed':False,'automatic_retry':False,
            'changes_applied':False,'live_enabled':False,'windows_native_verified':False,
            'old_process_tree_exit':'UNPROVEN_NO_CAPTURED_TREE_CONTAINER',
            'storage_rollback_protection':'UNPROVEN_NO_TRUSTED_ANCHOR',
            'ledger_integrity':'NOT_CHECKED','current_storage_identity':'UNVERIFIABLE',
            'blockers':['SHADOW_PROCESS_TREE_EXIT_UNPROVEN','SHADOW_STORAGE_ROLLBACK_UNPROVEN']}
    try:
        root=Path(var).absolute();path=root/'business.sqlite'
        if any(p.is_symlink() for p in (path,root,*root.parents)) or not path.is_file():
            raise WriterUnavailable('SHADOW_RECOVERY_STORAGE_UNSAFE')
        root=root.resolve();path=root/'business.sqlite'
        session=owner_session(root);pin=_pin_status(root,path);before=path.stat()
        if before.st_nlink!=1:raise WriterUnavailable('SHADOW_RECOVERY_STORAGE_UNSAFE')
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as c:
            c.row_factory=sqlite3.Row;c.execute('PRAGMA query_only=ON');c.execute('BEGIN')
            run=c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(run_id,)).fetchone()
            if run is None:raise HTTPException(404,{'code':'SHADOW_RUN_NOT_FOUND','message':'日运行不存在'})
            saved=dict(run);content=json.loads(saved['content'])
            if not isinstance(content,dict):raise ValueError('invalid run content')
            recorded_owner=content.get('execution_owner')
            if recorded_owner is not None and not isinstance(recorded_owner,dict):raise ValueError('invalid owner evidence')
            strategy=c.execute('SELECT * FROM shadow_strategies WHERE id=?',(run['strategy_id'],)).fetchone()
            account=c.execute('SELECT * FROM shadow_accounts WHERE id=?',(run['account_id'],)).fetchone()
            if strategy is None or account is None:raise ValueError('missing evidence')
            integrity=check_history(c,run['account_id'])
            snapshot=digest({'run':saved,'strategy':dict(strategy),'account':dict(account),'ledger':integrity})
            result.update(account_id=run['account_id'],strategy_id=run['strategy_id'],fence=run['fence'],
                run_status=run['status'],ledger_integrity='SAVED_LEDGER_INTERNALLY_VERIFIED',
                ledger_head_sha256=integrity['event_head_sha256'],snapshot_sha256=snapshot,
                current_storage_identity=pin,
                recorded_owner_present=isinstance(content.get('execution_owner'),dict),
                startup_binding_present=isinstance((recorded_owner or {}).get('startup_binding'),dict),
                owner_session_relation='SAME_WRITER_SESSION' if session and (recorded_owner or {}).get('writer_sessions')==session else 'NOT_PROVEN_SAME_SESSION')
            if run['status']!='RUNNING':result['blockers'].append('SHADOW_RECOVERY_NOT_UNRESOLVED_RUNNING')
            if not content.get('execution_owner'):result['blockers'].append('SHADOW_EXECUTION_OWNER_EVIDENCE_MISSING')
            if pin!='CURRENT_SESSION_PIN_VERIFIED_ONLY':result['blockers'].append('SHADOW_CURRENT_STORAGE_IDENTITY_UNPROVEN')
            after=path.stat()
            if (before.st_dev,before.st_ino)!=(after.st_dev,after.st_ino) or owner_session(root)!=session or _pin_status(root,path)!=pin:
                raise WriterUnavailable('SHADOW_RECOVERY_EVIDENCE_CHANGED')
    except HTTPException as exc:
        if exc.status_code==404:raise
        result['ledger_integrity']='FAILED'
        result['blockers'].append(exc.detail.get('code','SHADOW_LEDGER_EVIDENCE_INVALID') if isinstance(exc.detail,dict) else 'SHADOW_LEDGER_EVIDENCE_INVALID')
    except (WriterUnavailable,sqlite3.Error,OSError,ValueError,KeyError,TypeError):
        result['blockers'].append('SHADOW_RECOVERY_EVIDENCE_UNVERIFIABLE')
        result['current_storage_identity']='UNVERIFIABLE'
    result['blockers']=sorted(set(result['blockers']))
    result['preview_sha256']=digest(result)
    return result
