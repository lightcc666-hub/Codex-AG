"""Foreground root supervision. Unknown descendant exit permanently blocks reuse."""
import signal
import threading
import time
from apps.api.workbench_writer import RuntimeWriter,require_owner


def supervise(root,pidfile):
    from scripts.manage import _start_services,lifecycle_lock,write_process_record
    stop=threading.Event();previous={};children=[];state=None
    def cancel(*_):stop.set()
    control=root.parent/('.'+root.name+'-lifecycle')
    # The main thread is both signal receiver and direct parent of the roots.
    with RuntimeWriter(control):
        try:
            for sig in (signal.SIGTERM,signal.SIGINT):
                previous[sig]=signal.signal(sig,cancel)
            with lifecycle_lock(root):
                children,state=_start_services(root,pidfile,persistent=True,cancel_requested=stop.is_set)
            while not stop.wait(.1):
                require_owner(control)
                if any(child.poll() is not None for _,child in children):
                    state['reason']='ROOT_EXITED';break
        finally:
            try:
                if state is not None:
                    state['status']='SUPERVISION_STOPPING';state['tree_exit_proven']=False
                    # Even if the record cannot be written, attempt root cleanup.
                    try:write_process_record(pidfile,state)
                    finally:
                        for _,child in reversed(children):
                            try:
                                if child.poll() is None:child.terminate()
                            except OSError:pass
                        for _,child in reversed(children):
                            try:child.wait(timeout=10)
                            except Exception:pass
                    state['status']='SUPERVISION_STOPPED_TREE_UNPROVEN' if all(p.poll() is not None for _,p in children) else 'CLEANUP_REQUIRED'
                    state['roots_exited']=all(p.poll() is not None for _,p in children)
                    write_process_record(pidfile,state)
            finally:
                for sig,handler in previous.items():signal.signal(sig,handler)
    # Never remove the record: root exit is not descendant containment evidence.
    raise SystemExit('SUPERVISION_TREE_EXIT_UNPROVEN：监督已结束，记录保留，禁止自动恢复。')


def supervise_job_candidates(services, stop_event, *, interval=0.1):
    """Existing Windows Job candidates; never native admission or recovery proof.

    Keep every Job handle until all scopes are observed empty on normal shutdown.
    Fault cleanup may close/kill, but cannot turn an unknown scope into exit proof.
    """
    import os
    from contextlib import ExitStack
    from scripts.windows_job_supervisor import SupervisorBlocked
    if not services or not isinstance(interval,(int,float)) or not .01<=interval<=5:
        raise SupervisorBlocked('JOB_GROUP_INVALID')
    roles=[s.role for s in services]
    if len(set(roles))!=len(roles) or set(roles)-{'api','worker'}:
        raise SupervisorBlocked('JOB_GROUP_ROLES_INVALID')
    first=services[0]
    for s in services:
        if (s.pid!=os.getpid() or s.supervisor.api.backend_kind!='TEST_DOUBLE'
                or s.control!=first.control or s.runtime!=first.runtime or s.owner!=first.owner):
            raise SupervisorBlocked('JOB_GROUP_SCOPE_INVALID')
    ordered=sorted(services,key=lambda s:s.role)
    with ExitStack() as stack:
        for s in ordered:stack.enter_context(s.lock)
        for s in ordered:
            if s.serving or s.failed or s.supervisor.state!='RUNNING':
                raise SupervisorBlocked('WORKER_SERVICE_NOT_RUNNABLE')
        for s in ordered:s.serving=True
    observations={};cleanup={};cancelled=False;completed=False
    try:
        while True:
            if stop_event.is_set():cancelled=True
            for s in ordered:
                s._check()
                if observations.get(s.role,{}).get('state')=='JOB_EMPTY_OBSERVED':continue
                if cancelled and s.supervisor.state=='RUNNING':result=s.cancel()
                else:result=s.poll()
                observations[s.role]=result
                if result.get('root_exited') or result['state']=='JOB_EMPTY_OBSERVED':cancelled=True
            if all(observations.get(s.role,{}).get('state')=='JOB_EMPTY_OBSERVED' for s in ordered):
                completed=True;break
            time.sleep(interval)
    finally:
        for s in ordered:
            try:
                if not completed:s.supervisor.abort()
                cleanup[s.role]=s.close()
            except BaseException:
                cleanup[s.role]={'state':'CLEANUP_REQUIRED','recovery_allowed':False}
            finally:
                with s.lock:s.serving=False
    return {'observations':observations,'cleanup':cleanup,'native_windows_verified':False,
            'tree_exit_proven':False,'recovery_allowed':False,'backend':'TEST_DOUBLE'}


def start_job_candidates(services, requests):
    """Closed two-role controller: only restricted synthetic handshake channels.

    Native backends and business entry points remain blocked independently.
    Durable role intents refuse adoption after restart; no recovery override.
    """
    from scripts.windows_job_supervisor import SupervisorBlocked
    if (len(services)!=2 or {s.role for s in services}!={'api','worker'}
            or set(requests)!={'api','worker'}):raise SupervisorBlocked('JOB_CONTROLLER_ROLES_INVALID')
    import os
    if any(s.pid!=os.getpid() or s.supervisor.pid!=os.getpid() for s in services):
        raise SupervisorBlocked('JOB_SUPERVISOR_PROCESS_CHANGED')
    from contextlib import ExitStack
    with ExitStack() as locks:
        for s in sorted(services,key=lambda s:s.role):locks.enter_context(s.lock)
        return _start_locked_job_candidates(services,requests)


def _start_locked_job_candidates(services,requests):
    from scripts.windows_job_supervisor import SupervisorBlocked
    first=services[0]
    for s in services:
        if (s.channel is None or s.request is not None or s.serving or s.failed
                or s.supervisor.state!='NEW' or s.control!=first.control
                or s.runtime!=first.runtime or s.owner!=first.owner):
            raise SupervisorBlocked('JOB_CONTROLLER_SCOPE_INVALID')
    try:
        for s in sorted(services,key=lambda s:s.role):
            s._check()
            s.start(**requests[s.role])
            if not s.ready:raise SupervisorBlocked('JOB_CONTROLLER_UNBOUND')
        for s in services:s._check()
        return {'state':'SYNTHETIC_READY','roles':['api','worker'],'backend':'TEST_DOUBLE',
                'tree_exit_proven':False,'native_windows_verified':False,'recovery_allowed':False}
    except BaseException:
        for s in services:
            try:s.supervisor.abort()
            except BaseException:pass
            try:s.close()
            except BaseException:pass
        raise


def candidate_queue_call(services, operation, **arguments):
    """Internal synthetic integration only, not an authenticated HTTP endpoint.

    Reuse existing API models/transactions under one short held-owner scope.
    No caller-supplied runtime, request, clock sample, or recovery operation.
    """
    from types import SimpleNamespace
    from starlette.requests import Request
    from apps.api import jobs, queue_clock
    from scripts.windows_job_supervisor import SupervisorBlocked
    fields={'submit':{'kind','payload'},'claim':{'body'},'heartbeat':{'job_id','body'},
            'complete':{'job_id','body'},'cancel':{'job_id'},'get':{'job_id'}}
    if operation not in fields or set(arguments)!=fields[operation]:
        raise SupervisorBlocked('QUEUE_CANDIDATE_OPERATION_INVALID')
    with queue_clock.candidate_session(services):
        runtime=services[0].runtime
        # check before even submit/cancel/get: these existing handlers are not
        # individually clock-guarded; production normally has outer admission.
        queue_clock.require_healthy(runtime)
        request=Request({'type':'http','app':SimpleNamespace(state=SimpleNamespace(var_dir=runtime))})
        if operation=='submit':
            if not isinstance(arguments['kind'],str) or not isinstance(arguments['payload'],dict):
                raise SupervisorBlocked('QUEUE_CANDIDATE_PAYLOAD_INVALID')
            return jobs.enqueue(request,arguments['kind'],arguments['payload'])
        if operation=='claim':return jobs.claim(jobs.Claim.model_validate(arguments['body']),request)
        if operation=='heartbeat':return jobs.heartbeat(arguments['job_id'],jobs.Lease.model_validate(arguments['body']),request)
        if operation=='complete':return jobs.complete(arguments['job_id'],jobs.Completion.model_validate(arguments['body']),request)
        if operation=='cancel':return jobs.cancel(arguments['job_id'],request)
        return jobs.get_job(arguments['job_id'],request)
