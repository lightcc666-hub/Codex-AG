"""One owner-approved retry of a known failed, managed synthetic computation.

Never upgrades UNKNOWN. Trusted fixed project computation only; not arbitrary
rollback resistance, external-effect recovery, or real-market authorization.
"""
import copy
import json
from pathlib import Path
from contextlib import contextmanager
from .core import database,digest,require_running
from . import shadow_sessions as sessions

CONTRACT='managed-synthetic-once-v1'


def require_outermost(var):
    from .core import _local
    if str((Path(var)/'business.sqlite').resolve()) in getattr(_local,'connections',{}):
        sessions.fail('SHADOW_SESSION_OUTER_TRANSACTION')


def failure_sha(session):
    from .shadow_compute import sha
    return sha(session.failure_receipt)


def capture(session,c,stage):
    return {**session.capture(c),'stage':stage,'failure_sha256':failure_sha(session)}


def rpc_checked(session,op,wanted,expected_anchor,**fields):
    try:
        reply=session.rpc(op,**fields)
        if reply.get('state')!=wanted or reply.get('anchor')!=expected_anchor:
            sessions.fail('SHADOW_RETRY_ACK_UNKNOWN')
        session.owner();return reply
    except BaseException:
        session.state='UNKNOWN';raise


def control_prepare(session,c,kind,stage):
    expected=capture(session,c,stage)
    rpc_checked(session,kind+'_PREPARE',kind+'_PREPARED',expected,
                previous_anchor_sha256=digest(session.control_anchor or session.reservation),anchor=expected)
    session.control_anchor=expected;session.state=kind+'_PREPARED'


def control_commit(session,kind,stage,wanted):
    with database(session.var) as c:
        if capture(session,c,stage)!=session.control_anchor:sessions.fail('SHADOW_RETRY_COMMIT_CHANGED')
        rpc_checked(session,kind+'_COMMIT',wanted,session.control_anchor,anchor_sha256=digest(session.control_anchor))
        session.state=wanted


def persist_failure(var,run,data,evidence):
    from . import shadow_runtime as runtime
    require_outermost(var)
    session=sessions.get(var,run)
    with session.lock:
        try:
            if session.state!='FAILED_CLEAN' or session.binding.get('retry_contract')!=CONTRACT:sessions.fail('SHADOW_RETRY_FAILURE_UNPROVEN')
            session.owner()
            with database(var) as c:
                if session.capture(c)!=session.reservation:sessions.fail('SHADOW_RETRY_RESERVATION_CHANGED')
                rpc_checked(session,'FAILURE_CHECK','FAILED_CLEAN',session.reservation,anchor_sha256=digest(session.reservation))
                row=c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(run,)).fetchone()
                if row['status']!='RUNNING' or row['fence']!=session.binding['fence'] or json.loads(row['content']).get('result'):
                    sessions.fail('SHADOW_RETRY_FAILURE_UNPROVEN')
                data.update(compute_process=evidence,blocked_reason='SHADOW_COMPUTE_FAILED_VERIFIED',
                            failure_sha256=failure_sha(session),error={'code':'SHADOW_COMPUTE_FAILED_VERIFIED','message':'合成计算失败且未进入发表；仅可按有效预览由所有者批准一次原输入重试'})
                c.execute('UPDATE shadow_daily_runs SET lease_until=NULL WHERE id=?',(run,))
                runtime.save_run(c,row,data,'RUNNING')
                runtime.event(c,row['account_id'],'COMPUTE_FAILED_VERIFIED',{'run_id':run,'fence':row['fence'],'failure_sha256':failure_sha(session)})
                control_prepare(session,c,'FAILURE','FAILED_VERIFIED')
            control_commit(session,'FAILURE','FAILED_VERIFIED','FAILURE_CHECKPOINTED')
        except BaseException:
            session.state='UNKNOWN';raise


def verify_failure(session,c):
    if session.state!='FAILURE_CHECKPOINTED' or session.binding.get('retry_contract')!=CONTRACT:
        sessions.fail('SHADOW_RETRY_NOT_ELIGIBLE')
    try:return _verify_failure(session,c)
    except BaseException:
        session.state='UNKNOWN';raise


def _verify_failure(session,c):
    from . import shadow_runtime as runtime
    if session.state!='FAILURE_CHECKPOINTED' or session.binding.get('retry_contract')!=CONTRACT:
        sessions.fail('SHADOW_RETRY_NOT_ELIGIBLE')
    session.owner();require_running(session.var)
    if not runtime.execution_owner(session.var)['writer_sessions']:sessions.fail('SHADOW_RETRY_MANAGED_OWNER_REQUIRED')
    row=c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(session.run,)).fetchone()
    if row is None:sessions.fail('SHADOW_RETRY_RUN_MISSING')
    data=json.loads(row['content']);s=runtime.strategy(c,row['strategy_id'])
    runtime.current_guard(session.var,s);runtime._active_sources(c,session.var,s)
    if (row['status']!='RUNNING' or row['fence']!=session.binding['fence'] or data.get('mode')!='BACKFILL' or
            data.get('result') is not None or data.get('retry_authorization') or data.get('synthetic') is not True or
            digest(session.input_payload)!=session.binding['payload_sha256']):sessions.fail('SHADOW_RETRY_NOT_ELIGIBLE')
    from . import shadow_inputs
    if shadow_inputs.enabled(s):
        payload,_=shadow_inputs.for_run(c,s,row)
        if (session.binding.get('decision_input_ref')!=data.get('decision_input_ref')
                or session.binding.get('input_operation')!='advance'
                or digest(payload)!=session.binding['payload_sha256']):sessions.fail('SHADOW_RETRY_INPUT_CHANGED')
    if capture(session,c,'FAILED_VERIFIED')!=session.control_anchor:
        session.state='UNKNOWN';sessions.fail('SHADOW_RETRY_EVIDENCE_CHANGED')
    rpc_checked(session,'FAILURE_CHECK','FAILURE_CHECKPOINTED',session.control_anchor,anchor_sha256=digest(session.control_anchor))
    return row,data,s


def preview_value(session,row,data,strategy):
    obj={'schema_version':'known-synthetic-failure-retry-v1','run_id':session.run,'session_id':session.id,
         'status':'READY_FOR_EXPLICIT_RETRY','operation':'RETRY_ORIGINAL_SYNTHETIC_BACKFILL_ONCE',
         'source_fence':row['fence'],'next_fence':row['fence']+1,'input_sha256':session.binding['payload_sha256'],
         'failure_sha256':failure_sha(session),'anchor_sha256':digest(session.control_anchor),
         'account_id':row['account_id'],'strategy_id':row['strategy_id'],'trade_date':row['trade_date'],
         'recovery_allowed':True,'automatic_retry':False,'real_forward_days':0,'live_enabled':False,
         'trust_scope':'LIVE_MANAGED_WRITER_FIXED_SYNTHETIC_CODE_LOCAL_DESCENDANTS',
         'arbitrary_rollback_proven':False,'cross_restart_verified':False}
    if data.get('decision_input_ref'):
        obj.update(input_capture=strategy['content']['config']['input_capture'],decision_input_ref=data['decision_input_ref'])
    return {**obj,'preview_sha256':digest(obj)}


def preview(var,run):
    session=sessions.get(var,run)
    with session.lock:
        with database(var) as c:
            row,data,strategy=verify_failure(session,c)
            return preview_value(session,row,data,strategy)


def check_sealed(session):
    # A read during the active owner command must not reverse new→old lock order.
    if not session.lock.acquire(blocking=False):sessions.fail('SHADOW_RETRY_HANDOFF_BUSY')
    try:
        session.owner()
        if session.state!='RETRY_DISPATCHED':sessions.fail('SHADOW_RETRY_HANDOFF_INVALID')
        rpc_checked(session,'RETRY_SEALED_CHECK','RETRY_DISPATCHED',session.control_anchor,anchor_sha256=digest(session.control_anchor))
    finally:session.lock.release()


def verify_authorized(session,c,identifier,day):
    if session.state!='RETRY_AUTHORIZED':sessions.fail('SHADOW_RETRY_AUTHORIZATION_UNAVAILABLE')
    session.owner()
    row=c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(session.run,)).fetchone()
    if (row is None or row['strategy_id']!=identifier or row['trade_date']!=day or
            row['status']!='RETRY_AUTHORIZED' or row['fence']!=session.binding['fence']+1):sessions.fail('SHADOW_RETRY_AUTHORIZATION_CHANGED')
    if capture(session,c,'RETRY_AUTHORIZED')!=session.control_anchor:
        session.state='UNKNOWN';sessions.fail('SHADOW_RETRY_EVIDENCE_CHANGED')
    rpc_checked(session,'RETRY_CHECK','RETRY_AUTHORIZED',session.control_anchor,anchor_sha256=digest(session.control_anchor))
    return row


@contextmanager
def reservation_database(session,identifier,day):
    with session.lock:
        with database(session.var) as c:
            verify_authorized(session,c,identifier,day)
            yield c
            row=c.execute('SELECT status,fence FROM shadow_daily_runs WHERE id=?',(session.run,)).fetchone()
            if row['status']!='RUNNING' or row['fence']!=session.binding['fence']+1:
                sessions.fail('SHADOW_RETRY_RESERVATION_BLOCKED')


def seal(session):
    session.owner()
    if session.state!='RETRY_AUTHORIZED':sessions.fail('SHADOW_RETRY_ALREADY_CONSUMED')
    rpc_checked(session,'RETRY_SEAL','RETRY_DISPATCHED',session.control_anchor,anchor_sha256=digest(session.control_anchor))
    session.state='RETRY_DISPATCHED'


def execute(var,run,expected,reason,actor):
    from . import shadow_runtime as runtime
    if actor!='owner':runtime.fail('FORBIDDEN','仅所有者可以批准合成重试',403)
    require_outermost(var)
    session=sessions.get(var,run)
    with session.lock:
        if session.state!='FAILURE_CHECKPOINTED' or session.binding.get('retry_contract')!=CONTRACT:
            sessions.fail('SHADOW_RETRY_NOT_ELIGIBLE')
        try:
            with database(var) as c:
                row,data,s=verify_failure(session,c)
                preview=preview_value(session,row,data,s)
                if preview['preview_sha256']!=expected:runtime.fail('SHADOW_RETRY_PREVIEW_CHANGED','重试预览已变化，请重新检查')
                authorization={'id':'retry_'+digest({'preview':expected,'reason':reason,'actor':actor})[:24],
                    'preview_sha256':expected,'from_fence':row['fence'],'to_fence':row['fence']+1,'reason':reason,'actor':actor,
                    'approved_at':runtime.stamp(),'input_sha256':session.binding['payload_sha256'],'used':True}
                previous=copy.deepcopy(data)
                from . import shadow_inputs
                if shadow_inputs.enabled(s):
                    data['decision_input_ref']=shadow_inputs.authorize_retry(c,s,row,authorization,session.binding)
                data.update(retry_authorization=authorization,retry_history=[{'fence':row['fence'],'content':previous}],
                            blocked_reason='EXPLICIT_RETRY_AUTHORIZED_NOT_STARTED')
                changed=c.execute("UPDATE shadow_daily_runs SET fence=fence+1,status='RETRY_AUTHORIZED',lease_until=NULL WHERE id=? AND fence=? AND status='RUNNING'",(run,row['fence'])).rowcount
                if changed!=1:sessions.fail('SHADOW_RETRY_CAS_CONFLICT')
                runtime.save_run(c,row,data,'RETRY_AUTHORIZED')
                runtime.event(c,row['account_id'],'SYNTHETIC_RETRY_AUTHORIZED',{'run_id':run,**authorization,'failure_sha256':failure_sha(session)})
                control_prepare(session,c,'RETRY','RETRY_AUTHORIZED')
            control_commit(session,'RETRY','RETRY_AUTHORIZED','RETRY_AUTHORIZED')
            # This single call owns the in-memory grant. Restarted or ordinary
            # API/scheduler requests cannot consume RETRY_AUTHORIZED.
            return runtime.advance(var,s['id'],row['trade_date'],actor,_retry=session)
        except BaseException:
            if session.state not in ('FAILURE_CHECKPOINTED','CLOSED'):session.state='UNKNOWN'
            raise
