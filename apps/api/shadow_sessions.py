"""Live per-task checkpoints; never recovery permission or a cross-restart anchor."""
import os
import json
from contextlib import contextmanager, nullcontext
from pathlib import Path
import threading
import time
import uuid
from fastapi import HTTPException
from .core import database,digest

_sessions={}
_registry_lock=threading.RLock()
_closing=set()
MAX_SESSIONS=4


def fail(code):raise HTTPException(409,{'code':code,'message':'监督会话证据不可用或状态已变化；保持阻断，不授予恢复'})


def _snapshot_body(c,run_id):
    from .shadow_runtime import check_history
    row=c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(run_id,)).fetchone()
    if row is None:fail('SHADOW_SESSION_RUN_MISSING')
    strategy=c.execute('SELECT * FROM shadow_strategies WHERE id=?',(row['strategy_id'],)).fetchone()
    account=c.execute('SELECT * FROM shadow_accounts WHERE id=?',(row['account_id'],)).fetchone()
    control=c.execute('SELECT * FROM runtime_controls WHERE id=1').fetchone()
    body={'run':dict(row),'strategy':dict(strategy),'account':dict(account),
          'history':check_history(c,row['account_id']),'runtime_control':dict(control)}
    from . import shadow_inputs
    from .shadow_runtime import strategy as read_strategy
    selected=read_strategy(c,row['strategy_id'])
    if shadow_inputs.enabled(selected):
        body['frozen_input']=shadow_inputs.checkpoint(c,selected,row)
    return body


def snapshot(c,run_id):
    body=_snapshot_body(c,run_id);row=body['run']
    return {'snapshot_sha256':digest(body),'run_id':run_id,'fence':row['fence'],'status':row['status']}


def key(var,run):
    # Runtime paths were canonicalized at app creation. Never follow a later
    # replacement symlink when looking up cleanup responsibility.
    return (os.getpid(),os.path.abspath(var),run)


class Session:
    def __init__(self,var,run,binding):
        from .workbench_writer import ResearchStoragePin
        self.var=Path(var).resolve();self.run=run;self.binding=binding
        self.id=uuid.uuid4().hex;self.lock=threading.RLock();self.state='STARTING'
        self.child=None;self.working=None;self.reservation=None;self.anchor=None;self.seq=0
        self.result_sha=None
        self.prepared=None
        self.failure_receipt=None;self.control_anchor=None;self.input_payload=None
        self.retry_parent=None
        self.storage=ResearchStoragePin(self.var)
        self.binding['storage_identity']=self.storage.identity

    def owner(self):
        from .shadow_runtime import execution_owner
        from .workbench_writer import WriterUnavailable
        try:self.storage.verify()
        except (OSError,WriterUnavailable):
            self.state='UNKNOWN';fail('SHADOW_SESSION_STORAGE_CHANGED')
        if digest(execution_owner(self.var))!=self.binding['execution_owner_sha256']:
            self.state='UNKNOWN';fail('SHADOW_SESSION_OWNER_CHANGED')
        if self.retry_parent is not None:
            from .shadow_retry import check_sealed
            check_sealed(self.retry_parent)

    def attach(self,child,working,evidence,response):
        self.child=child;self.working=working;self.result_sha=response.get('result_sha256')
        self.state='RESULT_READY' if response.get('state')=='RESULT' else 'UNKNOWN'
        evidence.update(persistent_session=True,session_id=self.id)

    def rpc(self,op,**fields):
        from .shadow_compute import _send,_receive,encoded
        if self.child is None or self.child.poll() is not None:
            self.state='UNKNOWN';fail('SHADOW_SESSION_EXITED')
        self.seq+=1;nonce=uuid.uuid4().hex
        request={'op':op,'seq':self.seq,'nonce':nonce,'binding':self.binding,**fields}
        try:
            deadline=time.monotonic()+3
            _send(self.child.stdin.fileno(),encoded(request)+b'\n',deadline)
            value=_receive(self.child.stdout.fileno(),deadline)
            if value.get('seq')!=self.seq or value.get('nonce')!=nonce or value.get('binding')!=self.binding:
                raise ValueError('reply binding')
            return value
        except Exception:
            self.state='UNKNOWN';fail('SHADOW_SESSION_ACK_UNKNOWN')

    def capture(self,c):
        self.owner()
        value={**snapshot(c,self.run),'storage_identity':self.storage.identity}
        self.owner();return value

    def committed_anchor(self,c):
        from .shadow_compute import sha
        anchor={**self.capture(c),'stage':'COMMITTED','result_sha256':self.result_sha}
        if anchor['status'] not in ('COMPLETED','RECONCILED_MISSING'):fail('SHADOW_SESSION_NOT_COMMITTED')
        row=c.execute('SELECT s.state FROM shadow_strategies s JOIN shadow_daily_runs r ON s.id=r.strategy_id WHERE r.id=?',(self.run,)).fetchone()
        if sha(json.loads(row['state'])['engine_result'])!=self.result_sha:
            self.state='UNKNOWN';fail('SHADOW_SESSION_RESULT_CHANGED')
        return anchor

    def begin_publication(self,c):
        self.owner()
        if self.state!='RESULT_READY':fail('SHADOW_SESSION_PUBLICATION_ORDER')
        if self.capture(c)!=self.reservation:fail('SHADOW_SESSION_RESERVATION_CHANGED')
        reply=self.rpc('VERIFY_RESERVATION',anchor_sha256=digest(self.reservation))
        if reply.get('state')!='RESULT_READY' or reply.get('anchor')!=self.reservation:
            fail('SHADOW_SESSION_ACK_UNKNOWN')
        self.owner()

    def prepare(self,c):
        anchor=self.committed_anchor(c)
        reply=self.rpc('PREPARE',previous_anchor_sha256=digest(self.reservation),anchor=anchor)
        if reply.get('state')!='PREPARED' or reply.get('anchor')!=anchor:fail('SHADOW_SESSION_ACK_UNKNOWN')
        self.owner();self.prepared=anchor;self.state='PREPARED'

    def checkpoint(self):
        with self.lock:
            self.owner()
            if self.state!='PREPARED':self.state='UNKNOWN';fail('SHADOW_SESSION_CHECKPOINT_ORDER')
            with database(self.var) as c:
                anchor=self.committed_anchor(c)
                if anchor!=self.prepared:fail('SHADOW_SESSION_COMMIT_CHANGED')
                reply=self.rpc('COMMIT',anchor_sha256=digest(anchor))
                if reply.get('state')!='CHECKPOINTED' or reply.get('anchor')!=anchor:fail('SHADOW_SESSION_ACK_UNKNOWN')
                self.owner();self.anchor=anchor;self.state='CHECKPOINTED'

    def prepare_report(self,c,before,identifier,event_kind):
        """Only one derived-report audit append; no financial/control mutation."""
        from .shadow_runtime import _read_report
        after=_snapshot_body(c,self.run)
        if after==before:return False # disabled report, no write
        if ({k:v for k,v in after.items() if k!='history'}!=
                {k:v for k,v in before.items() if k!='history'} or
                after['history']['events']!=before['history']['events']+1):
            fail('SHADOW_SESSION_REPORT_MUTATION')
        audit=c.execute('SELECT * FROM shadow_events WHERE account_id=? ORDER BY seq DESC LIMIT 1',
                        (before['run']['account_id'],)).fetchone()
        payload=json.loads(audit['data'])
        kind={'REPORT_CREATED':'REPORT','SHADOW_REVIEW_CREATED':'REVIEW'}.get(event_kind)
        if (kind is None or audit['kind']!=event_kind or
                audit['previous_sha']!=before['history']['event_head_sha256'] or
                payload.get('strategy_version')!=identifier):fail('SHADOW_SESSION_REPORT_MUTATION')
        report=_read_report(c,payload.get('id'),kind)
        expected={'id':report['id'],'strategy_version':identifier}
        if kind=='REPORT':expected['period']=report['content']['period']
        if payload!=expected or report['content']['strategy_version']!=identifier:
            fail('SHADOW_SESSION_REPORT_MUTATION')
        anchor=self.committed_anchor(c)
        reply=self.rpc('REPORT_PREPARE',previous_anchor_sha256=digest(self.anchor),anchor=anchor)
        if reply.get('state')!='PREPARED' or reply.get('anchor')!=anchor:fail('SHADOW_SESSION_ACK_UNKNOWN')
        self.owner();self.prepared=anchor;self.state='PREPARED'
        return True

    def validate_control(self,c,before,kind,reason,actor):
        """A fixed account flag/reason and one audit append; never a financial edit."""
        after=_snapshot_body(c,self.run)
        expected={**before['account'],'paused':int(kind=='PAUSED'),
                  'reason':reason if kind=='PAUSED' else ''}
        if (kind not in ('PAUSED','RESUMED') or after['account']!=expected or
                {k:v for k,v in after.items() if k not in ('account','history')}!=
                {k:v for k,v in before.items() if k not in ('account','history')} or
                after['history']['events']!=before['history']['events']+1):
            fail('SHADOW_SESSION_CONTROL_MUTATION')
        audit=c.execute('SELECT * FROM shadow_events WHERE account_id=? ORDER BY seq DESC LIMIT 1',
                        (before['run']['account_id'],)).fetchone()
        payload={'reason':reason,'actor':actor}
        if kind=='RESUMED':payload['integrity']=before['history']
        if (audit is None or audit['kind']!=kind or json.loads(audit['data'])!=payload or
                audit['previous_sha']!=before['history']['event_head_sha256']):
            fail('SHADOW_SESSION_CONTROL_MUTATION')

    def prepare_control(self,c):
        anchor=self.committed_anchor(c)
        reply=self.rpc('CONTROL_PREPARE',previous_anchor_sha256=digest(self.anchor),anchor=anchor)
        if reply.get('state')!='PREPARED' or reply.get('anchor')!=anchor:fail('SHADOW_SESSION_ACK_UNKNOWN')
        self.owner();self.prepared=anchor;self.state='PREPARED'

    def verify(self):
        with self.lock:
            if self.state!='CHECKPOINTED':fail('SHADOW_SESSION_NOT_CHECKPOINTED')
            try:
                with database(self.var) as c:return self.verify_transaction(c)
            except BaseException as exc:
                if isinstance(exc,HTTPException) and isinstance(exc.detail,dict) and exc.detail.get('code')=='SHADOW_RETRY_HANDOFF_BUSY':raise
                self.state='UNKNOWN';raise

    def verify_transaction(self,c):
        """Caller holds session lock before the database transaction, including reservation."""
        self.owner()
        if self.state!='CHECKPOINTED':fail('SHADOW_SESSION_NOT_CHECKPOINTED')
        try:current={**self.capture(c),'stage':'COMMITTED','result_sha256':self.result_sha}
        except BaseException:
            self.state='UNKNOWN';raise
        reply=self.rpc('CHECK')
        self.owner()
        if reply.get('state')!='CHECKPOINTED' or reply.get('anchor')!=self.anchor:
            self.state='UNKNOWN';fail('SHADOW_SESSION_ACK_UNKNOWN')
        if current!=self.anchor:
            self.state='UNKNOWN';fail('SHADOW_SESSION_STATE_CHANGED')
        return {'state':'MATCHED_AT_CHECK','session_id':self.id,'supervisor_pid':self.child.pid,
                'anchor':self.anchor,'reservation':self.reservation,'seq':self.seq,
                'scope':'RUN_ACCOUNT_STRATEGY_SHADOW_HISTORY_RUNTIME_CONTROL',
                'storage_identity':self.storage.identity,'commit_protocol':'PREPARE_COMMIT_ACK',
                'recovery_allowed':False,'real_forward_days':0,'cross_restart_verified':False}

    def close(self):
        with self.lock:
            errors=[]
            try:
                if self.child is not None and self.child.poll() is None:
                    self.rpc('CLOSE');self.child.wait(timeout=3)
            except Exception:errors.append('CLOSE_UNCONFIRMED')
            finally:
                if self.child is not None:
                    try:
                        if self.child.poll() is None:self.child.kill()
                        self.child.wait(timeout=3)
                    except Exception:errors.append('ROOT_EXIT_UNCONFIRMED')
                    for stream in (self.child.stdin,self.child.stdout):
                        try:
                            if stream is not None and not stream.closed:stream.close()
                        except Exception:errors.append('PIPE_CLOSE_UNCONFIRMED')
                if self.working is not None:
                    try:self.working.cleanup()
                    except Exception:errors.append('TEMP_CLEANUP_UNCONFIRMED')
                if not errors:
                    try:self.storage.close()
                    except Exception:errors.append('STORAGE_PIN_CLOSE_UNCONFIRMED')
                self.state='CLOSED' if not errors else 'UNKNOWN'
            return {'state':self.state,'session_id':self.id,'errors':errors,'recovery_allowed':False}


def allocate(var,run,binding,*,predecessor=None):
    identity=key(var,run)
    with _registry_lock:
        if identity[:2] in _closing:fail('SHADOW_SESSION_SCOPE_CLOSING')
        if identity in _sessions and (predecessor is None or _sessions[identity] is not predecessor):fail('SHADOW_SESSION_ALREADY_REGISTERED')
        if sum(k[:2]==identity[:2] for k in _sessions)>=MAX_SESSIONS:fail('SHADOW_SESSION_LIMIT')
        if predecessor is not None:
            if predecessor.state!='RETRY_DISPATCHED' or binding['fence']!=predecessor.binding['fence']+1:fail('SHADOW_RETRY_HANDOFF_INVALID')
        session=Session(var,run,binding)
        if predecessor is not None:
            _sessions.pop(identity)
            _sessions[key(var,run+'#previous:'+predecessor.id)]=predecessor
            session.retry_parent=predecessor
        _sessions[identity]=session;return session


def get(var,run):
    with _registry_lock:session=_sessions.get(key(var,run))
    if session is None:fail('SHADOW_SESSION_UNAVAILABLE')
    return session


def close(var,run):
    session=get(var,run)
    return _close_registered(key(var,run),session)


def _close_registered(identity,session):
    result=session.close()
    if result['state']=='CLOSED':
        with _registry_lock:
            if _sessions.get(identity) is session:_sessions.pop(identity)
    return result


def retire(session):
    with _registry_lock:identity=next((k for k,v in _sessions.items() if v is session),None)
    if identity is None:fail('SHADOW_SESSION_UNAVAILABLE')
    return _close_registered(identity,session)


def close_all(var):
    prefix=key(var,'')[:2]
    with _registry_lock:
        _closing.add(prefix)
        rows=[(k,s) for k,s in _sessions.items() if k[:2]==prefix]
    for identity,session in rows:
        _close_registered(identity,session)


def open_scope(var):
    prefix=key(var,'')[:2]
    with _registry_lock:
        if any(k[:2]==prefix for k in _sessions):fail('SHADOW_SESSION_SCOPE_NOT_CLOSED')
        _closing.discard(prefix)


def previous(c,identifier):
    from .shadow_runtime import strategy
    s=strategy(c,identifier)
    if s['content']['config'].get('compute_mode')!='SESSION_SYNTHETIC' or not s['state']:return None
    row=c.execute('SELECT id FROM shadow_daily_runs WHERE strategy_id=? AND trade_date=?',(identifier,s['state']['session_date'])).fetchone()
    if row is None:fail('SHADOW_SESSION_RUN_MISSING')
    return row['id']


@contextmanager
def reservation_database(var,identifier):
    """Check the prior anchor and reserve under the same SQLite write transaction.

    Initial lookup holds no session lock. Recheck its identity after acquiring the
    session lock, always before the database lock; never adopt a changed predecessor.
    """
    with database(var) as c:run=previous(c,identifier)
    session=get(var,run) if run is not None else None
    with session.lock if session is not None else nullcontext():
        with database(var) as c:
            if previous(c,identifier)!=run:fail('SHADOW_SESSION_PREDECESSOR_CHANGED')
            if session is not None:session.verify_transaction(c)
            yield c


@contextmanager
def publication_database(var,strategy,run_id):
    """Freeze the full prospective snapshot before committing, then confirm it.

    No mutation of covered state may follow PREPARE within the transaction.
    Any exception, including an uncertain commit or lost acknowledgement, poisons
    this live session. There is no retry or recovery command for this transition.
    """
    if strategy['content']['config'].get('compute_mode')!='SESSION_SYNTHETIC':
        with database(var) as c:yield c
        return
    from .core import _local
    if str((Path(var)/'business.sqlite').resolve()) in getattr(_local,'connections',{}):
        fail('SHADOW_SESSION_OUTER_TRANSACTION')
    session=get(var,run_id)
    with session.lock:
        try:
            session.owner()
            with database(var) as c:
                session.begin_publication(c)
                yield c
                session.prepare(c)
            session.checkpoint()
        except BaseException:
            session.state='UNKNOWN';raise


def _report_predecessor(c,identifier):
    from .shadow_runtime import strategy
    account_id=strategy(c,identifier)['account_id']
    # A report for an older version still appends to this account's audit chain.
    # Check the current account owner, not only the requested report's strategy.
    active=c.execute('SELECT id,content FROM shadow_strategies WHERE account_id=? AND active=1',
                     (account_id,)).fetchall()
    if len(active)>1:fail('SHADOW_SESSION_PREDECESSOR_CHANGED')
    if not active or json.loads(active[0]['content'])['config'].get('compute_mode')!='SESSION_SYNTHETIC':return None
    if c.execute("SELECT 1 FROM shadow_daily_runs WHERE account_id=? AND status IN ('RUNNING','RETRY_AUTHORIZED')",(account_id,)).fetchone():
        fail('SHADOW_SESSION_REPORT_BUSY')
    return previous(c,active[0]['id'])


@contextmanager
def report_database(var,identifier,event_kind):
    """Publish a derived report without silently invalidating a live daily anchor.

    PREPARE/COMMIT acknowledges the exact audit append. Uncertain transitions
    remain blocked. This cannot authorize policy edits, recovery or old sessions.
    """
    from .shadow_retry import require_outermost
    require_outermost(var)
    with database(var) as c:run=_report_predecessor(c,identifier)
    session=get(var,run) if run is not None else None
    with session.lock if session is not None else nullcontext():
        try:
            with database(var) as c:
                if _report_predecessor(c,identifier)!=run:fail('SHADOW_SESSION_PREDECESSOR_CHANGED')
                if session is not None:
                    session.verify_transaction(c);before=_snapshot_body(c,run)
                yield c
                changed=session.prepare_report(c,before,identifier,event_kind) if session is not None else False
            if changed:session.checkpoint()
        except BaseException as exc:
            if session is not None:
                session.state='UNKNOWN'
                if isinstance(exc,Exception) and not isinstance(exc,HTTPException):
                    fail('SHADOW_SESSION_REPORT_OUTCOME_UNRESOLVED')
            raise


def _control_predecessor(c,var,identifier):
    from .shadow_runtime import account,strategy
    from .shadow_inputs import require_session_owner,enabled
    account(c,identifier)
    active=c.execute('SELECT id,content FROM shadow_strategies WHERE account_id=? AND active=1',
                     (identifier,)).fetchall()
    if len(active)>1:fail('SHADOW_SESSION_PREDECESSOR_CHANGED')
    if not active:return None
    config=json.loads(active[0]['content'])['config']
    if config.get('compute_mode')!='SESSION_SYNTHETIC':return None
    selected=strategy(c,active[0]['id'])
    if not enabled(selected):return None
    require_session_owner(var,selected)
    if c.execute("SELECT 1 FROM shadow_daily_runs WHERE account_id=? AND status IN ('RUNNING','RETRY_AUTHORIZED')",(identifier,)).fetchone():
        fail('SHADOW_SESSION_CONTROL_BUSY')
    return (active[0]['id'],previous(c,active[0]['id']))


def _control_result(value,state):
    return {**value,'supervisor_control':{'status':state,'real_forward_days':0,
        'message':('合成控制已持久记录，并由原存活监督者确认。' if state=='CHECKPOINTED' else
                   '暂停已持久记录；监督证据不足，继续运行仍被阻断。不得通过重启或修改数据库接管。')}}


def _pause_without_handoff(var,identifier,reason,actor):
    # No caller callback here: missing authority permits only a persistent stop.
    from .shadow_runtime import account,event
    with database(var) as c:
        account(c,identifier)
        c.execute('UPDATE shadow_accounts SET paused=1,reason=? WHERE id=?',(reason,identifier))
        event(c,identifier,'PAUSED',{'reason':reason,'actor':actor})
        value=account(c,identifier)
    return _control_result(value,'BLOCKED_CONTINUATION')


def account_control(var,identifier,kind,reason,actor,apply):
    """Hand off supported frozen controls, with the original live session.

    Pause persists even if authority is missing/busy. Resume never falls back.
    No unknown commit is retried and no new session adopts an old checkpoint.
    The trusted apply callback must make exactly the whitelisted change.
    """
    from .shadow_retry import require_outermost
    require_outermost(var)
    stopping=kind=='PAUSED'
    try:
        with database(var) as c:selected=_control_predecessor(c,var,identifier)
        session=get(var,selected[1]) if selected and selected[1] else None
    except HTTPException:
        if stopping:return _pause_without_handoff(var,identifier,reason,actor)
        raise
    if session is None:
        with database(var) as c:
            if _control_predecessor(c,var,identifier)!=selected:fail('SHADOW_SESSION_PREDECESSOR_CHANGED')
            return apply(c)
    # Never hold a DB lock while waiting for the session lock. A stop must not
    # wait for a busy computation or use its pipe concurrently.
    if not session.lock.acquire(blocking=not stopping):
        return _pause_without_handoff(var,identifier,reason,actor)
    verified=False;prepared=False
    try:
        with database(var) as c:
            if _control_predecessor(c,var,identifier)!=selected:fail('SHADOW_SESSION_PREDECESSOR_CHANGED')
            session.verify_transaction(c);before=_snapshot_body(c,session.run);verified=True
            value=apply(c)
            session.validate_control(c,before,kind,reason,actor)
            try:
                session.prepare_control(c);prepared=True
            except Exception:
                session.state='UNKNOWN'
                if not stopping:raise
                # Only the validated fixed pause may commit after a failed RPC.
        if prepared:
            try:session.checkpoint()
            except Exception:
                session.state='UNKNOWN'
                if not stopping:raise
                return _control_result(value,'BLOCKED_CONTINUATION')
        return _control_result(value,'CHECKPOINTED' if prepared else 'BLOCKED_CONTINUATION')
    except BaseException as exc:
        session.state='UNKNOWN'
        if stopping and not verified and isinstance(exc,HTTPException):
            return _pause_without_handoff(var,identifier,reason,actor)
        if verified:
            # Includes commit ambiguity: do not claim rollback or retry the write.
            raise HTTPException(409,{'code':'SHADOW_SESSION_CONTROL_OUTCOME_UNRESOLVED',
                'message':'控制变更或监督确认未完成；请查询账户暂停状态与事件。继续运行保持阻断，不要盲目重试。'}) from exc
        raise
    finally:session.lock.release()
