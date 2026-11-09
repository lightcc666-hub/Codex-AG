from __future__ import annotations
import asyncio, hashlib, hmac, json, os, re, secrets
from pathlib import Path
from fastapi import Request, HTTPException
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from .core import database, digest, now, uid, audit
from .errors import error_response

ROLES=('owner','researcher','viewer','library_worker','research_worker','evaluator')

def validate_tokens(values):
    if not isinstance(values,dict) or set(values)!=set(ROLES) or any(not isinstance(v,str) or not v.strip() or not v.isascii() for v in values.values()):
        raise RuntimeError('角色令牌配置无效；必须包含全部角色及非空 ASCII 令牌')
    if len(set(values.values()))!=len(values):
        raise RuntimeError('角色令牌必须各自独立')

def tokens_for(var_dir):
    from .workbench_writer import require_owner
    require_owner(var_dir)
    path=Path(var_dir)/'auth_tokens.json'
    if path.exists(): values=json.loads(path.read_text())
    else:values={r:secrets.token_urlsafe(32) for r in ROLES}
    for role,key in (('owner','ASHARE_OWNER_TOKEN'),('research_worker','ASHARE_WORKER_TOKEN')):
        if os.getenv(key):values[role]=os.environ[key]
    validate_tokens(values)
    path.write_text(json.dumps(values),encoding='utf-8')
    try:path.chmod(0o600)
    except OSError:pass
    return values

def permitted(role,method,path):
    read=method in ('GET','HEAD')
    if path.startswith(('/research/features','/research/feature-sets')):
        return role in ('owner','researcher') or (read and role in ('viewer','research_worker','evaluator'))
    if path.startswith(('/engineering/observations','/engineering/defects','/engineering/backup-drills')):
        return role=='owner' or (read and role in ('researcher','viewer'))
    if path.startswith('/operational-metrics/'):
        return role in ('owner','researcher') or (read and role=='viewer')
    if (re.fullmatch(r'/research-items/[^/]+/identity-relations',path)
            or path.startswith('/identity-relations/') or path.startswith('/research-import-conflicts/')):
        return role=='owner' or (read and role in ('researcher','viewer'))
    if (re.fullmatch(r'/research-items/[^/]+/(identity|field-decisions)',path)
            or re.fullmatch(r'/research-versions/[^/]+/parse-mappings',path)
            or path.startswith('/parse-mappings/')):
        return role in ('owner','researcher') or (read and role=='viewer')
    if (re.fullmatch(r'/research-items/[^/]+/acquisition-versions',path)
            or re.fullmatch(r'/research-versions/[^/]+/downloads',path)
            or re.fullmatch(r'/document-assets/[^/]+/revalidate',path)):
        return role in ('owner','researcher') or (read and role=='viewer')
    if (re.fullmatch(r'/research-versions/[^/]+/translation-editions(?:/from-machine)?',path)
            or path.startswith('/translation-editions/')):
        return role in ('owner','researcher') or (read and role=='viewer')
    if path=='/research-comparability' or re.fullmatch(r'/research-items/[^/]+/comparability-cards',path):
        return role in ('owner','researcher') or (read and role=='viewer')
    if re.fullmatch(r'/source-changes/[^/]+/(decisions|reviews)',path):return role=='owner'
    if re.fullmatch(r'/research-items/[^/]+/(experiment-links|source-changes)',path):
        return role in ('owner','researcher') or (read and role=='viewer')
    if path=='/retrieval-runs' or re.fullmatch(r'/connectors/searches/[^/]+/(selection|imports|continue)',path):
        return role in ('owner','researcher') or (read and role=='viewer')
    if re.fullmatch(r'/research-adoptions/[^/]+/decisions',path):return role=='owner'
    if path.startswith('/research-adoptions/') or re.fullmatch(r'/research-items/[^/]+/(integration-cards|adoptions)',path):
        return role in ('owner','researcher') or (read and role=='viewer')
    if path.startswith('/paper-forward-plans'):
        return role=='owner' or (read and role in ('researcher','viewer'))
    if path.startswith(('/shadow-','/daily-runs','/report-policies','/reports','/runtime/resume')) and not read:return role=='owner'
    if path.startswith(('/portfolio-policies','/portfolio-rules','/research-account-snapshots','/portfolio-actions','/portfolio-flows','/research-adjustment-versions','/benchmark-total-return-versions')) and not read:return role=='owner'
    if method=='POST' and re.fullmatch(r'/data/snapshots/[^/]+/(withdraw|restore|publish)',path):return role=='owner'
    if path.startswith('/data/quarantine-drafts') and not read:return role=='owner'
    if method=='POST' and re.fullmatch(r'/jobs/[^/]+/resume-document',path):return role=='owner'
    if path.startswith('/data/source-versions'):
        return role=='owner' or (read and role in ('researcher','viewer'))
    if path == '/data/continuity-replay/verify':
        return role in ('owner','researcher')
    if path.startswith('/data/paged-runs'):
        if path.endswith(('/cancel','/resume','/pause')) and not read:return role=='owner'
        return role in ('owner','researcher') or (read and role=='viewer')
    if path=='/internal/release-worker/register':return role=='research_worker' and method=='POST'
    if path.startswith('/internal/'):
        return role=='research_worker' and method=='POST' and bool(re.fullmatch(r'/internal/jobs/(claim|[^/]+/(heartbeat|complete|comparison-progress|document-checkpoints/(read|write)))',path))
    if method=='POST' and re.fullmatch(r'/walk-forward-plans/[^/]+/final-evaluations',path):return role in ('owner','evaluator')
    if re.fullmatch(r'/research-failures/[^/]+/revisions',path):
        return role=='owner' or (read and role in ('researcher','viewer','research_worker','evaluator'))
    if re.fullmatch(r'/research-batches/[^/]+/failure-review/approve',path):return role=='owner'
    if path=='/research-failures' or re.fullmatch(r'/research-batches/[^/]+/failure-review',path):
        return read and role in ('owner','researcher','viewer','research_worker','evaluator')
    if path.startswith('/research-campaigns'):
        if read or path in ('/research-campaigns/preview','/research-campaigns/verify'):
            return role in ('owner','researcher') or (read and role=='viewer')
        return role=='owner'
    if path=='/research-binding-sources' or path in ('/research-bindings/verify','/research-bindings/integration-verify') or re.fullmatch(r'/accounts/[^/]+/research-bindings(?:/.*)?',path):
        if read or path in ('/research-bindings/verify','/research-bindings/integration-verify'):
            return role in ('owner','researcher','viewer')
        return role=='owner'
    if path.startswith('/change-controls'):
        if read or path in ('/change-controls/preview','/change-controls/verify'):
            return role in ('owner','researcher','viewer')
        return role=='owner'
    if path.startswith('/research-strategy-versions'):
        if read or path in ('/research-strategy-versions/preview','/research-strategy-versions/verify'):
            return role in ('owner','researcher') or (read and role=='viewer')
        return role=='owner'
    if path=='/first-trial/register' and not read:return role=='owner'
    if path=='/accounts/period-reports/verify' and method=='POST':return role in ('owner','researcher','viewer')
    if role=='owner':return True
    if role=='viewer':return read
    if role=='researcher':
        if path.startswith(('/accounts','/orders','/settings','/backups','/audit','/runtime-controls','/promotion-decisions','/budgets','/budget-reservations')):return read
        return True
    if role=='library_worker':return path.startswith(('/sources','/research-items','/research-versions','/retrieval-runs'))
    if role=='research_worker':return read and path.startswith(('/datasets','/experiments','/jobs','/models','/model-experiments','/research-batches'))
    if role=='evaluator':return read and path.startswith(('/walk-forward-plans','/experiments','/datasets','/models','/model-experiments','/research-batches'))
    return False

class SecurityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self,request:Request,call_next):
        path=request.url.path
        from .release_runtime import request_allowed,ReleaseRuntimeError
        try:
            if not request_allowed(getattr(request.app.state,'release_context',None),path):
                return error_response(request,503,{'code':'RELEASE_RECOVERY_REQUIRED','message':'版本处于隔离验证或恢复检查状态，业务读写暂不可用'})
        except ReleaseRuntimeError:
            return error_response(request,503,{'code':'RELEASE_ADMISSION_UNAVAILABLE','message':'运行代际已失效或版本状态不可核验，请使用版本控制器检查'})
        if not path.startswith('/api/v1'):
            return await call_next(request)
        request_id=getattr(request.state,'request_id',None) or uid('req');request.state.request_id=request_id
        def fail(code,message,status):
            return error_response(request,status,{'code':code,'message':message})
        if path=='/api/v1/health':return await call_next(request)
        auth=request.headers.get('authorization','')
        presented=auth[7:] if auth.startswith('Bearer ') else ''
        if not presented.strip() or not presented.isascii():return fail('UNAUTHENTICATED','请提供有效访问令牌',401)
        role=next((r for r,t in request.app.state.tokens.items() if isinstance(t,str) and t.isascii() and t.strip() and hmac.compare_digest(t,presented)),None)
        if not role:return fail('UNAUTHENTICATED','请提供有效访问令牌',401)
        request.state.actor=role
        subpath=path[len('/api/v1'):]
        if not permitted(role,request.method,subpath):return fail('FORBIDDEN','此角色无权执行该操作',403)
        catalog_start=getattr(request.app.state,'catalog_at_start',None)
        if catalog_start and catalog_start['status']=='UNTRUSTED' and subpath not in (
                '/library-index-health','/queue-clock','/release-identity','/runtime-controls','/runtime-controls/stop') and not re.fullmatch(r'/jobs/[^/]+/cancel',subpath):
            return fail('LIBRARY_AUTHORITY_UNTRUSTED','启动核验发现资料权威记录异常；保持受限诊断，先核对备份恢复。',503)
        if request.method in ('POST','PUT','PATCH','DELETE'):
            origin=request.headers.get('origin')
            if origin and origin not in request.app.state.allowed_origins and origin != str(request.base_url).rstrip('/'):return fail('ORIGIN_DENIED','请求来源不在本机允许列表',403)
            key=request.headers.get('idempotency-key','')
            if not key or len(key)>160:return fail('IDEMPOTENCY_REQUIRED','写操作需要不超过160字符的幂等键',400)
            # Bounded offline bundles have a declared 16 MiB wire contract.
            limit_mib=16 if subpath in ('/data/continuity-replay/verify','/reconstruction/verify','/research-evaluations/verify','/research-strategy-versions/verify','/research-campaigns/verify','/accounts/lifecycle/verify','/accounts/period-reports/verify','/accounts/monthly-reports/verify','/research-bindings/verify','/research-bindings/integration-verify') else 10
            if subpath == '/data/checked-sample-imports':
                chunks=[];size=0
                async for chunk in request.stream():
                    size+=len(chunk)
                    if size>limit_mib*1024*1024:
                        return fail('PAYLOAD_TOO_LARGE',f'请求超过{limit_mib} MiB限制',413)
                    chunks.append(chunk)
                body=b''.join(chunks)
                # Starlette's cached Request replays _body to the downstream
                # application after this middleware has consumed its stream.
                request._body=body
            else:
                body=await request.body()
            if len(body)>limit_mib*1024*1024:return fail('PAYLOAD_TOO_LARGE',f'请求超过{limit_mib} MiB限制',413)
            if subpath=='/internal/release-worker/register':
                from .release_worker_handoff import expected_identity
                try:expected_identity(request.app,json.loads(body))
                except (ValueError,UnicodeError):return fail('RELEASE_WORKER_REQUEST_INVALID','无效身份请求',422)
                except HTTPException as exc:return error_response(request,exc.status_code,exc.detail)
            scope=digest({'actor':role,'key':key})
            fingerprint=digest(request.method.encode()+str(request.url.path).encode()+str(request.url.query).encode()+body)
            # One coordinated write command at a time, including idempotency commit.
            async with request.app.state.mutation_lock:
                # Paging owns durable semantic receipts. A transport PENDING cache
                # would otherwise prevent reconciliation after a committed page or
                # publication loses its HTTP response. Keep authentication, body
                # bounds and audit; only these exact routes use domain receipts.
                paging_command = bool(re.fullmatch(
                    r'/data/(?:source-versions(?:/[^/]+/(?:withdraw|restore))?'
                    r'|paged-runs(?:/[^/]+/(?:pages/[0-9]+|publish|cancel|resume|pause))?)', subpath)) or subpath=='/internal/release-worker/register'
                domain_owner='release-worker-v1' if subpath=='/internal/release-worker/register' else 'data-continuity-v1'
                if request.method == 'POST' and paging_command:
                    with database(request.app.state.var_dir) as c:
                        previous = c.execute('SELECT request_hash FROM api_idempotency WHERE scope=?', (scope,)).fetchone()
                        if previous and previous['request_hash'] != fingerprint:
                            return fail('IDEMPOTENCY_CONFLICT', '同一幂等键不能用于不同请求', 409)
                        if not previous:
                            c.execute('INSERT INTO api_idempotency VALUES(?,?,?,?,?)',
                                      (scope, fingerprint, 0, json.dumps({'state': 'PENDING', 'path': subpath,
                                       'idempotency_owner': domain_owner}), now()))
                    # PENDING and completed transport records both re-enter the
                    # domain: immutable receipts resolve the actual outcome.
                    response = await call_next(request)
                    raw = b''.join([chunk async for chunk in response.body_iterator])
                    try: result = json.loads(raw)
                    except (ValueError, UnicodeError): result = None
                    if result is not None and response.status_code < 500:
                        with database(request.app.state.var_dir) as c:
                            c.execute('UPDATE api_idempotency SET status=?,response=? WHERE scope=?',
                                      (response.status_code, json.dumps(result, ensure_ascii=False), scope))
                    audit(request.app.state.var_dir, role, request.method, subpath,
                          {'status': response.status_code, 'request_id': request_id,
                           'idempotency_owner': domain_owner})
                    headers = dict(response.headers)
                    headers.update({'X-Request-ID': request_id, 'X-Content-Type-Options': 'nosniff'})
                    from starlette.responses import Response
                    return Response(raw, status_code=response.status_code, headers=headers, media_type=response.media_type)
                if re.fullmatch(r'/research-import-conflicts/[^/]+/decisions',subpath):
                    from .library_index_health import require_healthy,validate_catalog_schema,LibraryIndexFault
                    try:
                        with database(request.app.state.var_dir,'research_catalog.sqlite') as catalog:
                            validate_catalog_schema(catalog,require_receipts=False)
                            require_healthy(catalog)
                    except LibraryIndexFault as exc:
                        return fail(exc.reason,'资料裁决索引异常；先停止服务并核对恢复。',409)
                # Persist clock faults before entering the request transaction or replay.
                if subpath.startswith('/internal/jobs/') or re.fullmatch(r'/jobs/[^/]+/resume-document',subpath):
                    from .queue_clock import require_healthy
                    try:require_healthy(request.app.state.var_dir)
                    except HTTPException as exc:return error_response(request,exc.status_code,exc.detail)
                with database(request.app.state.var_dir) as c:
                    old=c.execute('SELECT * FROM api_idempotency WHERE scope=?',(scope,)).fetchone()
                if old:
                    if old['request_hash']!=fingerprint:return fail('IDEMPOTENCY_CONFLICT','同一幂等键不能用于不同请求',409)
                    if old['status']==0:
                        return fail('REQUEST_OUTCOME_UNKNOWN','先前请求结果尚未确认；禁止重复执行。请查询请求状态与关联业务对象',409)
                    from .response_payloads import cached_body
                    try:cached=cached_body(request.app.state.var_dir,old['response'],scope,old['status'])
                    except HTTPException as exc:return error_response(request,exc.status_code,exc.detail)
                    if subpath=='/shadow-runs' or re.fullmatch(r'/shadow-runs/[^/]+/retry',subpath):
                        from .shadow_inputs import verify_cached_run
                        try:verify_cached_run(request.app.state.var_dir,cached)
                        except HTTPException as exc:return error_response(request,exc.status_code,exc.detail)
                    elif re.fullmatch(r'/shadow-strategies/[^/]+/recover',subpath):
                        from .shadow_inputs import verify_cached_recovery
                        try:verify_cached_recovery(request.app.state.var_dir,cached)
                        except HTTPException as exc:return error_response(request,exc.status_code,exc.detail)
                    elif subpath in ('/reports','/shadow-reports','/shadow-reviews'):
                        from .shadow_runtime import verify_cached_packed_report
                        try:verify_cached_packed_report(request.app.state.var_dir,cached)
                        except HTTPException as exc:return error_response(request,exc.status_code,exc.detail)
                    return JSONResponse(cached,status_code=old['status'],headers={'X-Idempotent-Replay':'true','X-Request-ID':request_id})
                with database(request.app.state.var_dir) as c:
                    c.execute('INSERT INTO api_idempotency VALUES(?,?,?,?,?)',(scope,fingerprint,0,json.dumps({'state':'PENDING','request_id':request_id,'path':subpath,'method':request.method}),now()))
                response=await call_next(request)
                chunks=[chunk async for chunk in response.body_iterator]
                raw=b''.join(chunks)
                try:obj=json.loads(raw)
                except (ValueError,UnicodeError):obj=None
                if obj is not None and response.status_code<500:
                    from .response_payloads import stage_payload
                    from .artifact_publication import bind_after_commit
                    pending,reference=stage_payload(request.app.state.var_dir,'api_response',scope,{'http_status':response.status_code,'body':obj})
                    with database(request.app.state.var_dir) as c:
                        c.execute('UPDATE api_idempotency SET status=?,response=? WHERE scope=?',(response.status_code,json.dumps(pending,ensure_ascii=False),scope))
                        bind_after_commit(request.app.state.var_dir,reference['publication_id'])
                    audit(request.app.state.var_dir,role,request.method,subpath,{'status':response.status_code,'request_id':request_id})
                headers=dict(response.headers);headers['X-Request-ID']=request_id
                from starlette.responses import Response
                return Response(raw,status_code=response.status_code,headers=headers,media_type=response.media_type)
        response=await call_next(request)
        response.headers['X-Request-ID']=request_id
        response.headers['X-Content-Type-Options']='nosniff'
        return response
