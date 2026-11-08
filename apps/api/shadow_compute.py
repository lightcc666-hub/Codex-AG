"""Linux synthetic computation over bounded pipes; API remains the sole publisher.

Trusted project code, not an OS sandbox. Root exit never proves descendant exit.
No database/runtime import, vendor access or recovery authority in the worker.
"""
import hashlib
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import time
import uuid

LIMIT=32*1024*1024
TIMEOUT_SECONDS=30
PROTOCOL='synthetic-shadow-compute-v1'


class ComputeUnresolved(Exception):
    def __init__(self,evidence):
        self.evidence=evidence
        super().__init__('SHADOW_COMPUTE_OUTCOME_UNRESOLVED')


class CleanComputeFailure(ComputeUnresolved):
    """Complete supervised failure receipt; never used for transport uncertainty."""


def clean_failure_eligible(binding,scope):
    worker=scope.get('worker_exit',{})
    return (binding.get('retry_contract')=='managed-synthetic-once-v1' and
            scope.get('local_descendants_empty') is True and scope.get('kernel_observation')=='ECHILD' and
            worker.get('root_exited') is True and worker.get('exit_code')==0 and worker.get('failure_receipt_verified') is True and
            not worker.get('cleanup_errors') and type(scope.get('worker_pid')) is int)


def encoded(value):
    raw=json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    if len(raw)>LIMIT:raise ValueError('COMPUTE_MESSAGE_LIMIT')
    return raw


def sha(value):return hashlib.sha256(encoded(value)).hexdigest()


def _send(fd,raw,deadline):
    os.set_blocking(fd,False)
    offset=0
    while offset<len(raw):
        remaining=deadline-time.monotonic()
        if remaining<=0 or not select.select([],[fd],[],remaining)[1]:raise TimeoutError()
        try:offset+=os.write(fd,raw[offset:offset+65536])
        except BlockingIOError:continue


def _receive(fd,deadline):
    raw=bytearray()
    while True:
        remaining=deadline-time.monotonic()
        if remaining<=0 or not select.select([fd],[],[],remaining)[0]:raise TimeoutError()
        block=os.read(fd,min(65536,LIMIT+2-len(raw)))
        if not block:raise ValueError('COMPUTE_PIPE_CLOSED')
        raw.extend(block)
        if len(raw)>LIMIT+1:raise ValueError('COMPUTE_MESSAGE_LIMIT')
        if b'\n' in raw:
            if not raw.endswith(b'\n') or raw.count(b'\n')!=1:raise ValueError('COMPUTE_MESSAGE_FRAMING')
            return json.loads(raw)


def _validate_result(result,operation,payload):
    from .core import digest
    from .shadow_admission import require_synthetic_result
    require_synthetic_result(result)
    previous=payload.get('previous')
    mode=payload['mode'] if operation=='advance' else previous['mode']
    if (result.get('state_sha256')!=digest({k:v for k,v in result.items() if k!='state_sha256'}) or
            result.get('business_date')!=payload['session_date'] or result.get('mode')!=mode or
            result.get('strategy_version')!=payload['frozen']['strategy_version'] or
            result.get('frozen_sha256')!=digest(payload['frozen']) or
            result.get('reconciliation',{}).get('status')!='EXACT' or
            result.get('observation_state')!=('OBSERVED' if operation=='advance' else 'MISSING_SESSION_RECONCILED_NO_DECISION')):
        raise ValueError('COMPUTE_STATE_BINDING')
    for key,identifier in (('canonical_ledger','event_id'),('canonical_fills','fill_id')):
        values=result[key]
        if not isinstance(values,list) or len(values)!=len({v[identifier] for v in values}):raise ValueError('COMPUTE_DUPLICATE_FACT')
        if previous is not None and values[:len(previous[key])]!=previous[key]:raise ValueError('COMPUTE_PREFIX_CHANGED')
    if previous is not None and result['risk_observations'][:len(previous['risk_observations'])]!=previous['risk_observations']:
        raise ValueError('COMPUTE_RISK_PREFIX_CHANGED')


def transport_codec(value, *, protocol=False):
    from apps.api import shadow_compute_wire as wire, shadow_compute_dedup as dedup
    choices = {wire.PROTOCOL if protocol else wire.OPTION: wire,
               dedup.PROTOCOL if protocol else dedup.OPTION: dedup,
               PROTOCOL if protocol else 'JSON_V1': None}
    if value not in choices: raise ValueError('COMPUTE_TRANSPORT')
    return choices[value]


def validate_unique_input(payload,binding,operation):
    if 'prestate' in binding:
        from apps.api.shadow_prestate_compute import validate
        validate(payload,binding,operation)
        return
    if binding.get('input_capture')=='FROZEN_UNIQUE_V1':
        from apps.api.shadow_unique_inputs import validate_compute
        validate_compute(payload,binding,operation)


def validate_unique_output(result,binding):
    from apps.api import shadow_segmented_result as segments
    if segments.wire_selected(binding):
        segments.encode(result);segments.checked_result(result)
        return
    if binding.get('input_capture')=='FROZEN_UNIQUE_V1' or 'prestate' in binding:
        from apps.api.shadow_inputs import encode
        encode(result)  # Complete result, including histories, before IPC/publication.


def execute(operation,payload,binding,started,*,_direct=False,_session=None,transport='JSON_V1',parent_relation=None):
    """Fixed executable/code only; no caller-selected command, path, env or timeout."""
    if sys.platform!='linux':raise ValueError('SHADOW_COMPUTE_PLATFORM_UNVERIFIED')
    if operation not in ('advance','gap'):raise ValueError('COMPUTE_OPERATION')
    from . import shadow_compute_dedup as dedup
    wire=transport_codec(transport)
    packed=wire is not None
    if parent_relation is not None and wire is not dedup:raise ValueError('COMPUTE_UNEXPECTED_PARENT')
    if packed and _session is not None:raise ValueError('COMPUTE_WIRE_SESSION_UNSUPPORTED')
    packet=wire.pack(payload,binding,operation,**({'relation':parent_relation} if wire is dedup else {})) if packed else payload
    if packed:payload=wire.unpack(packet,binding,operation)
    validate_unique_input(payload,binding,operation)
    protocol=wire.PROTOCOL if packed else PROTOCOL
    request={'protocol':protocol,'nonce':uuid.uuid4().hex,'operation':operation,'payload':packet,'binding':binding}
    if _session is not None:
        _session.owner()
        request['storage_descriptors']=list(_session.storage.descriptors)
    raw=encoded(request)+b'\n';request_sha=sha(request)
    evidence={'backend':'SUBPROCESS_SYNTHETIC','protocol':protocol,'request_sha256':request_sha,
              'binding':binding,'root_exited':False,'tree_exit_proven':False,'recovery_allowed':False}
    if packed:evidence['input_transport']=wire.evidence(packet)
    if _session is not None:evidence.update(persistent_session=True,session_id=_session.id)
    child=None;working=None;deadline=time.monotonic()+(20 if _direct else TIMEOUT_SECONDS)
    # No inherited runtime location, bearer tokens, PYTHONPATH or external client configuration.
    env={'OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1','PYTHONIOENCODING':'utf-8'}
    try:
        working=tempfile.TemporaryDirectory(prefix='synthetic-shadow-compute-')
        child=subprocess.Popen([sys.executable,'-I','-B',str(Path(__file__).resolve()),'--worker' if _direct else ('--session-supervisor' if _session is not None else '--supervised-worker')],
            cwd=working.name,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,close_fds=True,
            **({'pass_fds':_session.storage.descriptors} if _session is not None else {}))
        if _session is not None:
            # Ownership precedes READY/GO and survives any unconfirmed startup failure.
            _session.child=child;_session.working=working
        evidence['pid']=child.pid
        _send(child.stdin.fileno(),raw,deadline)
        ready=_receive(child.stdout.fileno(),deadline)
        expected={'state':'READY','protocol':protocol,'request_sha256':request_sha,'pid':child.pid}
        if ready!=expected:raise ValueError('COMPUTE_READY_BINDING')
        # Persist the actual root binding under the original API owner/fence before GO.
        reservation=started(dict(evidence))
        go={'state':'GO','request_sha256':request_sha}
        if _session is not None:
            _session.reservation=reservation;go['anchor']=reservation
        _send(child.stdin.fileno(),encoded(go)+b'\n',deadline)
        if _session is None:child.stdin.close()
        response=_receive(child.stdout.fileno(),deadline)
        if _session is None:
            child.wait(timeout=max(.001,deadline-time.monotonic()))
            evidence.update(root_exited=True,exit_code=child.returncode)
            if child.returncode!=0:raise ValueError('COMPUTE_CHILD_FAILED')
        elif child.poll() is not None:raise ValueError('COMPUTE_SESSION_EXITED')
        if response.get('protocol')!=protocol or response.get('request_sha256')!=request_sha or response.get('binding')!=binding:
            raise ValueError('COMPUTE_RESPONSE_BINDING')
        if _direct and response.get('state')=='COMPUTATION_FAILED':
            if (set(response)!={'state','protocol','request_sha256','binding','failure_kind'} or
                    not isinstance(response['failure_kind'],str)):raise ValueError('COMPUTE_FAILURE_BINDING')
            evidence.update(failure_receipt_verified=True,failure_kind=response['failure_kind'])
            raise CleanComputeFailure(evidence)
        if not _direct:
            scope=response.pop('process_scope',None)
            if (not isinstance(scope,dict) or scope.get('supervisor_pid')!=child.pid or
                    scope.get('tree_exit_proven') is not False or scope.get('recovery_allowed') is not False):
                raise ValueError('COMPUTE_SCOPE_BINDING')
            evidence['process_scope']=scope
            if _session is not None:_session.attach(child,working,evidence,response)
            if scope.get('local_descendants_empty') is not True or scope.get('kernel_observation')!='ECHILD':
                raise ValueError('COMPUTE_SCOPE_UNCONFIRMED')
        if response.get('state')=='FAILED_CLEAN':
            if (_session is None or not clean_failure_eligible(binding,scope) or
                    set(response)!={'state','protocol','request_sha256','binding','failure_kind'} or
                    not isinstance(response['failure_kind'],str)):
                raise ValueError('COMPUTE_FAILURE_BINDING')
            receipt={**response,'process_scope':scope}
            _session.failure_receipt=receipt;_session.state='FAILED_CLEAN'
            evidence['clean_failure']=receipt
            raise CleanComputeFailure(evidence)
        from apps.api import shadow_segmented_result as segments
        result_key='result_segments' if segments.wire_selected(binding) else 'result'
        if set(response)!={'state','protocol','request_sha256','binding',result_key,'result_sha256'}:
            raise ValueError('COMPUTE_RESULT_FORMAT')
        if result_key=='result_segments':
            response['result']=segments.unpack(response.pop(result_key),binding)
        if (set(response)!={'state','protocol','request_sha256','binding','result','result_sha256'} or
                response['state']!='RESULT' or response['protocol']!=protocol or
                response['request_sha256']!=request_sha or response['binding']!=binding or
                response['result_sha256']!=sha(response['result'])):raise ValueError('COMPUTE_RESULT_BINDING')
        _validate_result(response['result'],operation,payload)
        validate_unique_output(response['result'],binding)
        evidence['result_sha256']=response['result_sha256']
        return response['result'],evidence
    except Exception as exc:
        if isinstance(exc,CleanComputeFailure):raise
        if child is None:raise
        if _session is not None:_session.state='UNKNOWN'
        evidence['failure_kind']=type(exc).__name__ # no exception text / paths / input disclosure
        raise ComputeUnresolved(evidence) from None
    finally:
        retained=_session is not None and _session.child is child and child is not None
        cleanup=[]
        if child is not None and not retained:
            try:
                if child.poll() is None:child.kill() # exact root only, not tree containment
            except Exception as exc:cleanup.append(type(exc).__name__)
            try:child.wait(timeout=3)
            except Exception as exc:cleanup.append(type(exc).__name__)
            try:evidence.update(root_exited=child.poll() is not None,exit_code=child.poll())
            except Exception as exc:cleanup.append(type(exc).__name__)
            for stream in (child.stdin,child.stdout):
                try:
                    if stream is not None and not stream.closed:stream.close()
                except Exception as exc:cleanup.append(type(exc).__name__)
        if working is not None and not retained:
            try:working.cleanup()
            except Exception as exc:cleanup.append(type(exc).__name__)
        if cleanup:
            evidence['cleanup_errors']=cleanup
            raise ComputeUnresolved(evidence) from None


def worker():
    # -I excludes user path configuration; only the fixed project root is inserted.
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    from apps.api.shadow_engine import advance_shadow,recover_missing_session
    raw=sys.stdin.buffer.readline(LIMIT+2)
    if len(raw)>LIMIT+1 or not raw.endswith(b'\n'):raise ValueError('COMPUTE_INPUT_LIMIT')
    request=json.loads(raw)
    if set(request)!={'protocol','nonce','operation','payload','binding'}:raise ValueError('COMPUTE_PROTOCOL')
    protocol=request['protocol'];wire=transport_codec(protocol,protocol=True)
    payload=wire.unpack(request['payload'],request['binding'],request['operation']) if wire is not None else request['payload']
    validate_unique_input(payload,request['binding'],request['operation'])
    request_sha=sha(request)
    print(encoded({'state':'READY','protocol':protocol,'request_sha256':request_sha,'pid':os.getpid()}).decode(),flush=True)
    go=json.loads(sys.stdin.buffer.readline(1024))
    if go!={'state':'GO','request_sha256':request_sha}:raise ValueError('COMPUTE_NOT_RELEASED')
    functions={'advance':advance_shadow,'gap':recover_missing_session}
    try:
        result=functions[request['operation']](**payload)
        validate_unique_output(result,request['binding'])
        from apps.api import shadow_segmented_result as segments
        body={'result_segments':segments.pack(result,request['binding'])} if segments.wire_selected(request['binding']) else {'result':result}
        response={'state':'RESULT','protocol':protocol,'request_sha256':request_sha,'binding':request['binding'],**body,'result_sha256':sha(result)}
    except Exception as exc:
        response={'state':'COMPUTATION_FAILED','protocol':protocol,'request_sha256':request_sha,'binding':request['binding'],'failure_kind':type(exc).__name__}
    print(encoded(response).decode(),flush=True)


def supervised_worker(*,persistent=False):
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    from apps.api import shadow_process_scope as scope
    from apps.api.shadow_compute import execute as compute
    scope.enable() # before business release or creating any computation child
    raw=sys.stdin.buffer.readline(LIMIT+2)
    if len(raw)>LIMIT+1 or not raw.endswith(b'\n'):raise ValueError('COMPUTE_INPUT_LIMIT')
    request=json.loads(raw)
    keys={'protocol','nonce','operation','payload','binding'}|({'storage_descriptors'} if persistent else set())
    from apps.api import shadow_compute_dedup as dedup
    if set(request)!=keys or persistent and request['protocol']!=PROTOCOL:raise ValueError('COMPUTE_PROTOCOL')
    protocol=request['protocol'];wire=transport_codec(protocol,protocol=True);packed=wire is not None
    payload=wire.unpack(request['payload'],request['binding'],request['operation']) if packed else request['payload']
    validate_unique_input(payload,request['binding'],request['operation'])
    descriptors=request.get('storage_descriptors')
    if persistent:
        from apps.api.workbench_writer import check_research_storage_fds
        if not isinstance(descriptors,list) or len(descriptors)!=2:raise ValueError('COMPUTE_STORAGE_DESCRIPTORS')
        check_research_storage_fds(*descriptors,request['binding']['storage_identity'])
    request_sha=sha(request)
    print(encoded({'state':'READY','protocol':protocol,'request_sha256':request_sha,'pid':os.getpid()}).decode(),flush=True)
    go=json.loads(sys.stdin.buffer.readline(1024))
    reservation=go.get('anchor') if persistent else None
    expected={'state':'GO','request_sha256':request_sha,**({'anchor':reservation} if persistent else {})}
    if go!=expected or (persistent and not isinstance(reservation,dict)):raise ValueError('COMPUTE_NOT_RELEASED')
    child_evidence={};result=None;failure=None
    def started(evidence):child_evidence.update(evidence)
    try:
        result,child_evidence=compute(request['operation'],payload,request['binding'],started,_direct=True,
                                     **({'transport':wire.OPTION,**({'parent_relation':request['payload']['parent_chain']} if wire is dedup else {})} if packed else {}))
    except Exception as exc:
        failure=type(exc).__name__
        if isinstance(getattr(exc,'evidence',None),dict):child_evidence=exc.evidence
    try:cleanup=scope.reap_descendants()
    except Exception as exc:
        cleanup={'schema':'local-subreaper-cleanup-v1','supervisor_pid':os.getpid(),
                 'local_descendants_empty':False,'kernel_observation':'UNKNOWN','failure_kind':type(exc).__name__,
                 'tree_exit_proven':False,'recovery_allowed':False}
        failure=failure or type(exc).__name__
    cleanup['worker_pid']=child_evidence.get('pid')
    cleanup['worker_exit']={k:child_evidence[k] for k in ('root_exited','exit_code','failure_kind','cleanup_errors','failure_receipt_verified') if k in child_evidence}
    storage_valid=True
    if persistent:
        try:check_research_storage_fds(*descriptors,request['binding']['storage_identity'])
        except Exception as exc:storage_valid=False;failure=failure or type(exc).__name__
    response={'state':'ERROR' if failure else 'RESULT','protocol':protocol,'request_sha256':request_sha,
              'binding':request['binding'],'process_scope':cleanup}
    if failure:response['failure_kind']=failure
    else:
        from apps.api import shadow_segmented_result as segments
        body={'result_segments':segments.pack(result,request['binding'])} if segments.wire_selected(request['binding']) else {'result':result}
        response.update(**body,result_sha256=sha(result))
    if persistent and storage_valid and failure and clean_failure_eligible(request['binding'],cleanup):response['state']='FAILED_CLEAN'
    print(encoded(response).decode(),flush=True)
    if persistent:serve_session(request['binding'],reservation,response,descriptors)


def serve_session(binding,reservation,result,descriptors):
    from apps.api.core import digest
    from apps.api.workbench_writer import check_research_storage_fds
    from apps.api.shadow_process_scope import confirm_empty
    state='RESULT_READY' if result['state']=='RESULT' else ('FAILED_CLEAN' if result['state']=='FAILED_CLEAN' else 'UNKNOWN')
    anchor=reservation;sequence=0
    failure_sha=sha(result) if state=='FAILED_CLEAN' else None
    while True:
        try:
            # An idle session lives with its pipe owner; EOF ends it. Only a
            # partially supplied control message has a bounded framing deadline.
            select.select([sys.stdin.fileno()],[],[])
            request=_receive(sys.stdin.fileno(),time.monotonic()+3)
        except Exception:return
        sequence+=1
        if (request.get('seq')!=sequence or request.get('binding')!=binding or
                not isinstance(request.get('nonce'),str)):return
        op=request.get('op')
        storage_valid=True
        if op!='CLOSE':
            try:
                check_research_storage_fds(*descriptors,binding['storage_identity'])
                if op.startswith(('FAILURE_','RETRY_')):confirm_empty()
            except Exception:storage_valid=False
        if op=='CLOSE':state='CLOSED'
        elif not storage_valid:state='UNKNOWN'
        elif op in ('FAILURE_CHECK','RETRY_CHECK','RETRY_SEALED_CHECK'):
            wanted={'FAILURE_CHECK':('FAILED_CLEAN','FAILURE_CHECKPOINTED'),'RETRY_CHECK':('RETRY_AUTHORIZED',),'RETRY_SEALED_CHECK':('RETRY_DISPATCHED',)}[op]
            if state not in wanted or request.get('anchor_sha256')!=digest(anchor):state='UNKNOWN'
        elif op in ('FAILURE_PREPARE','RETRY_PREPARE'):
            proposed=request.get('anchor');is_failure=op=='FAILURE_PREPARE'
            if (state!=('FAILED_CLEAN' if is_failure else 'FAILURE_CHECKPOINTED') or
                    request.get('previous_anchor_sha256')!=digest(anchor) or not isinstance(proposed,dict) or
                    proposed.get('run_id')!=binding['run_id'] or
                    proposed.get('fence')!=binding['fence']+(0 if is_failure else 1) or
                    proposed.get('storage_identity')!=binding['storage_identity'] or
                    proposed.get('failure_sha256')!=failure_sha or
                    proposed.get('stage')!=('FAILED_VERIFIED' if is_failure else 'RETRY_AUTHORIZED') or
                    proposed.get('status')!=('RUNNING' if is_failure else 'RETRY_AUTHORIZED')):state='UNKNOWN'
            else:anchor=proposed;state='FAILURE_PREPARED' if is_failure else 'RETRY_PREPARED'
        elif op in ('FAILURE_COMMIT','RETRY_COMMIT'):
            wanted='FAILURE_PREPARED' if op=='FAILURE_COMMIT' else 'RETRY_PREPARED'
            if state!=wanted or request.get('anchor_sha256')!=digest(anchor):state='UNKNOWN'
            else:state='FAILURE_CHECKPOINTED' if op=='FAILURE_COMMIT' else 'RETRY_AUTHORIZED'
        elif op=='RETRY_SEAL':
            if state!='RETRY_AUTHORIZED' or request.get('anchor_sha256')!=digest(anchor):state='UNKNOWN'
            else:state='RETRY_DISPATCHED'
        elif op=='VERIFY_RESERVATION':
            if state!='RESULT_READY' or request.get('anchor_sha256')!=digest(reservation):state='UNKNOWN'
        elif op in ('PREPARE','REPORT_PREPARE','CONTROL_PREPARE'):
            proposed=request.get('anchor')
            report_only=op in ('REPORT_PREPARE','CONTROL_PREPARE')
            if (state!=('CHECKPOINTED' if report_only else 'RESULT_READY') or
                    request.get('previous_anchor_sha256')!=digest(anchor if report_only else reservation) or
                    not isinstance(proposed,dict) or proposed.get('run_id')!=binding['run_id'] or
                    proposed.get('fence')!=binding['fence'] or proposed.get('stage')!='COMMITTED' or
                    proposed.get('storage_identity')!=binding['storage_identity'] or
                    proposed.get('status') not in ('COMPLETED','RECONCILED_MISSING') or
                    (report_only and proposed.get('status')!=anchor.get('status')) or
                    proposed.get('result_sha256')!=result.get('result_sha256')):state='UNKNOWN'
            else:anchor=proposed;state='PREPARED'
        elif op=='COMMIT':
            if state!='PREPARED' or request.get('anchor_sha256')!=digest(anchor):state='UNKNOWN'
            else:state='CHECKPOINTED'
        elif op!='CHECK' or state!='CHECKPOINTED':state='UNKNOWN'
        reply={'state':state,'seq':sequence,'nonce':request['nonce'],'binding':binding,'anchor':anchor}
        print(encoded(reply).decode(),flush=True)
        if state in ('CLOSED','UNKNOWN'):return


if __name__=='__main__':
    if sys.argv[1:]==['--worker']:worker()
    elif sys.argv[1:]==['--supervised-worker']:supervised_worker()
    elif sys.argv[1:]==['--session-supervisor']:supervised_worker(persistent=True)
    else:raise SystemExit(2)
