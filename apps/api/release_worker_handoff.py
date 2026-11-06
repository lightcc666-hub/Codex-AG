"""API-owned release worker identity publication; callers cannot supply identity."""
import hashlib
from pathlib import Path
import psutil
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from .core import storage_coordinator
from .release_runtime import read_json, atomic_json, ReleaseRuntimeError
from .workbench_writer import require_owner

router=APIRouter()

class Registration(BaseModel):
    model_config=ConfigDict(extra='forbid')
    launch_id:str=Field(pattern='^[a-f0-9]{32}$')


def fail(code):
    raise HTTPException(409,{'code':code,'message':'发布worker身份未能核验，保持关闭并检查启动记录'})


def expected_identity(app, payload):
    try:body=Registration.model_validate(payload)
    except ValueError:fail('RELEASE_WORKER_REQUEST_INVALID')
    context=getattr(app.state,'release_context',None)
    if context is None or context.role!='api' or context.mode!='ACTIVE_RESEARCH':fail('RELEASE_WORKER_CONTEXT_REQUIRED')
    try:
        context.check(writing=True)
        if context.launch_id!=body.launch_id:fail('RELEASE_WORKER_STALE_LAUNCH')
        record=read_json(context.var/'processes.json')
        if record.get('launch_id')!=body.launch_id or record.get('runtime_generation')!=context.binding['runtime_generation']:fail('RELEASE_WORKER_STALE_LAUNCH')
        claimed=record['worker'];worker_id=record['worker_id']
        if type(claimed['pid']) is not int or not isinstance(worker_id,str) or not worker_id.startswith('release-'):fail('RELEASE_WORKER_PROCESS_INVALID')
        process=psutil.Process(claimed['pid'])
        argv=process.cmdline()
        if (process.create_time()!=claimed['created'] or not process.is_running()
            or process.status() in (psutil.STATUS_ZOMBIE,psutil.STATUS_DEAD)
            or Path(process.cwd()).resolve()!=context.code_root.resolve()
            or not any(argv[i]=='-m' and argv[i+1]=='services.worker.main' for i in range(len(argv)-1))):fail('RELEASE_WORKER_PROCESS_INVALID')
        # API code comes from an already verified package. No path/hash supplied by worker.
        module=context.code_root/'services/worker/main.py'
        module_hash=hashlib.sha256(module.read_bytes()).hexdigest()
        if module_hash!=getattr(context,'worker_module_sha256',None):fail('RELEASE_WORKER_CODE_CHANGED')
        result={**context.identity(),'role':'worker','worker_module_sha256':module_hash,
                'launch_id':body.launch_id,'worker_id':worker_id,'process':claimed}
        return result
    except (OSError,KeyError,TypeError,psutil.Error,ReleaseRuntimeError):
        fail('RELEASE_WORKER_IDENTITY_UNAVAILABLE')


def register(app,payload):
    var=app.state.var_dir
    with storage_coordinator(var):
        require_owner(var)
        identity=expected_identity(app,payload)
        history=var/'release-worker-history'/(identity['launch_id']+'.json')
        if history.exists() and read_json(history)!=identity:fail('RELEASE_WORKER_IDENTITY_CONFLICT')
        if expected_identity(app,payload)!=identity:fail('RELEASE_WORKER_IDENTITY_CHANGED')
        if not history.exists():atomic_json(history,identity)
        # Re-entry after a crash between immutable receipt and current pointer repairs
        # only the current pointer, after rechecking the same launch and process.
        if expected_identity(app,payload)!=identity:fail('RELEASE_WORKER_IDENTITY_CHANGED')
        atomic_json(var/'release-worker.json',identity)
        return identity


@router.post('/internal/release-worker/register')
def register_route(body:Registration,request:Request):
    return register(request.app,body.model_dump())
