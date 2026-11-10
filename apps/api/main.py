from __future__ import annotations
from .runtime_admission import require_workbench_platform
require_workbench_platform()  # Before release context, app import or database initialization.
import os
from pathlib import Path
from .release_runtime import open_runtime
_IMPORT_RUNTIME_CONTEXT=open_runtime(Path(os.getenv('ASHARE_VAR_DIR','var')).absolute(),role='api',code_root=Path(__file__).resolve().parents[2])
import asyncio, importlib, os, sqlite3
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse,FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException
from .errors import ErrorBoundaryMiddleware, error_response
from .artifact_publication import init_artifacts,recover_publications
from .core import init_core
from .jobs import init_jobs, register_handler
from .platform import init_platform
from . import queue_clock
from . import library_index_health
from .security import SecurityMiddleware,tokens_for

def create_app(var_dir=None):
    require_workbench_platform()
    from .workbench_writer import require_owner
    require_owner(var_dir or os.getenv("ASHARE_VAR_DIR", "var"))
    runtime_path=Path(var_dir or os.getenv('ASHARE_VAR_DIR','var')).absolute()
    existing_catalog=(runtime_path/'research_catalog.sqlite').exists()
    # Capture faults before any historical module initializer can change schema.
    catalog_at_start=library_index_health.diagnose(runtime_path) if existing_catalog else None
    catalog_blocked=bool(catalog_at_start and catalog_at_start['status']!='HEALTHY')
    release_context=(_IMPORT_RUNTIME_CONTEXT if _IMPORT_RUNTIME_CONTEXT is not None and not _IMPORT_RUNTIME_CONTEXT.closed and _IMPORT_RUNTIME_CONTEXT.var==runtime_path.resolve()
                     else open_runtime(runtime_path,role='api',code_root=Path(__file__).resolve().parents[2]))
    @asynccontextmanager
    async def lifespan(app):
        from .shadow_runtime import start_scheduler,stop_scheduler
        from .shadow_sessions import open_scope,close_all
        open_scope(app.state.var_dir)
        if not catalog_blocked and (release_context is None or release_context.mode=='ACTIVE_RESEARCH') and queue_clock.startup_check(app.state.var_dir)['status']=='HEALTHY':start_scheduler(app)
        try:
            yield
        finally:
            try:await stop_scheduler(app)
            finally:
                try:close_all(app.state.var_dir)
                finally:
                    if release_context is not None:release_context.close()
    app=FastAPI(lifespan=lifespan,title='衡川量化研究 · A股本地工作台',version=release_context.application_version if release_context else '0.1.0',docs_url='/api/docs',openapi_url='/api/openapi.json')
    app.state.var_dir=runtime_path.resolve();app.state.release_context=release_context
    app.state.catalog_at_start=catalog_at_start
    if release_context is None:
        app.state.var_dir.mkdir(parents=True,exist_ok=True)
        init_core(app.state.var_dir);init_jobs(app.state.var_dir);init_platform(app.state.var_dir)
        init_artifacts(app.state.var_dir)
        try:queue_clock.init_db(app.state.var_dir)
        except queue_clock.ClockFault:pass  # Keep diagnostics; never repair existing clock evidence implicitly.
    app.state.tokens=tokens_for(app.state.var_dir) if release_context is None else release_context.credentials
    app.state.mutation_lock=asyncio.Lock()
    app.state.allowed_origins={'http://127.0.0.1:8000','http://localhost:8000','http://127.0.0.1:5173','http://localhost:5173'}
    for name in ('release_worker_handoff','platform','operational_observations','operational_metrics','evidence_index','jobs','reference_data','data','raw_inputs','raw_preview','checked_sample_import','data_continuity','data_continuity_replay','library','library_governance','library_comparability','quant','research_config','model_config','ledger','ledger_lifecycle','ledger_cash_flows','ledger_lifecycle_replay','ledger_monthly_reports','ledger_period_reports','budgets','training_recovery','models','data_withdrawals','data_quarantine','prediction_lineage','portfolio_research','research_views','comparison_research','comparison_progress','minute_research','walkforward_research','research_campaign','research_report_governance','first_trial','replay_exports','research_evaluation','research_strategy_governance','change_control','research_simulation_bindings','research_simulation_replay','research_simulation_integration','research_batches','research_failures','research_failure_revisions','connectors','document_jobs','document_checkpoints','library_acquisition','library_retrieval','library_lineage','library_translations','library_identity','library_parse_mapping','shadow_runtime','shadow_demo','paper_forward','paper_virtual','paper_license_review','paper_real_admission','paper_workbench','paper_starter'):
        module=importlib.import_module('apps.api.'+name)
        if release_context is None and not catalog_blocked:
            for method in ('init_db','init_storage'):
                if hasattr(module,method):
                    if name=='library_identity':module.init_db(app.state.var_dir,bootstrap=not existing_catalog)
                    else:getattr(module,method)(app.state.var_dir)
                    break
        app.include_router(module.router,prefix='/api/v1')
        if name=='quant':register_handler('backtest',module.execute_backtest,module.publish_backtest)
        if name=='models' and hasattr(module,'execute_model'):register_handler('model_train',module.execute_model,module.publish_model)
        if name=='portfolio_research':register_handler('portfolio_simulation',module.execute_portfolio,module.publish_portfolio)
        if name=='comparison_research':register_handler('portfolio_comparison',module.execute_comparison,module.publish_comparison)
        if name=='minute_research':register_handler('minute_replay',module.execute_minute,module.publish_minute)
        if name=='walkforward_research':
            register_handler('walkforward_development',module.execute_development,module.publish_development)
            register_handler('walkforward_final',module.execute_final,module.publish_final)
        if name=='research_batches':register_handler('research_batch',module.execute_batch,module.publish_batch)
        if name=='connectors':register_handler('literature_search',module.execute_search,module.publish_search)
        if name=='library_acquisition':register_handler('document_download',module.execute_download,module.publish_download)
        if name=='document_jobs':
            register_handler('document_parse',module.execute_parse,module.publish_parse)
            register_handler('document_translate',module.execute_translation,module.publish_translation)
    from . import feature_sets
    app.include_router(feature_sets.router,prefix='/api/v1')
    app.state.queue_clock=(queue_clock.startup_check(app.state.var_dir)
        if release_context is None or release_context.mode=='ACTIVE_RESEARCH' else queue_clock.diagnose(app.state.var_dir))
    app.state.publication_recovery=(recover_publications(app.state.var_dir)
        if release_context is None and not catalog_blocked and app.state.queue_clock['status']=='HEALTHY'
        else {'status':'QUEUE_CLOCK_RECOVERY_REQUIRED' if app.state.queue_clock['status']!='HEALTHY' else 'RELEASE_CONTROLLED_NO_STARTUP_WRITES'})
    @app.get('/api/v1/queue-clock')
    def queue_clock_status():
        return queue_clock.diagnose(app.state.var_dir)
    @app.get('/api/v1/library-index-health')
    def library_index_status():
        return library_index_health.diagnose(app.state.var_dir)
    @app.exception_handler(library_index_health.LibraryIndexFault)
    async def library_index_error(request,exc):
        return error_response(request,409,{'code':exc.reason,'message':'资料裁决索引或权威记录异常；请停止服务并核对恢复，禁止自动重建。'})
    @app.exception_handler(queue_clock.ClockFault)
    async def queue_clock_error(request,exc):
        # The route's coordinated transaction has unwound before this handler.
        try:queue_clock.record_fault(app.state.var_dir,exc)
        except HTTPException as persist_error:
            return error_response(request,persist_error.status_code,persist_error.detail)
        return error_response(request,409,{'code':exc.reason,'message':'队列时间证据异常已持久阻断；请停止服务并按时钟恢复流程核对。'})
    @app.get('/api/v1/release-identity')
    def release_identity():
        return release_context.identity() if release_context is not None else {'mode':'LEGACY_RESEARCH','live_enabled':False}
    def secured_openapi():
        if app.openapi_schema is None:
            from fastapi.openapi.utils import get_openapi
            schema=get_openapi(title=app.title,version=app.version,routes=app.routes)
            schema.setdefault('components',{}).setdefault('securitySchemes',{}).update({
                'BearerToken':{'type':'http','scheme':'bearer','description':'本机脚本生成的角色令牌'},
                'IdempotencyKey':{'type':'apiKey','in':'header','name':'Idempotency-Key','description':'写请求使用唯一稳定UUID；超时重试沿用原键'}})
            for path,methods in schema['paths'].items():
                for method,operation in methods.items():
                    if not isinstance(operation,dict):continue
                    operation['security']=[] if path.endswith('/health') else [{'BearerToken':[],**({'IdempotencyKey':[]} if method in ('post','put','patch','delete') else {})}]
            app.openapi_schema=schema
        return app.openapi_schema
    app.openapi=secured_openapi
    app.add_middleware(SecurityMiddleware)
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=['localhost','127.0.0.1','testserver','[::1]'])
    app.add_middleware(ErrorBoundaryMiddleware)
    @app.exception_handler(StarletteHTTPException)
    async def http_error(request,exc):
        return error_response(request,exc.status_code,exc.detail,exc.headers)
    @app.exception_handler(RequestValidationError)
    async def validation_error(request,exc):
        malformed=any(e['type']=='json_invalid' for e in exc.errors())
        details=[{'field':'.'.join(map(str,e['loc'])),'message':'字段值不符合约束','code':e['type']} for e in exc.errors()]
        return error_response(request,400 if malformed else 422,{'code':'BAD_REQUEST' if malformed else 'VALIDATION_ERROR','message':'JSON请求格式不正确' if malformed else '输入未满足业务约束','details':details})
    @app.exception_handler(sqlite3.OperationalError)
    async def sqlite_error(request,exc):
        return error_response(request,503,{'code':'STORAGE_UNAVAILABLE'})
    web=Path(__file__).resolve().parents[1]/'web'/'dist'
    if web.exists():
        if (web/'assets').exists():app.mount('/assets',StaticFiles(directory=web/'assets'),name='assets')
        @app.get('/{path:path}',include_in_schema=False)
        def spa(path:str):
            if path.startswith('api/'):raise HTTPException(404,'接口不存在')
            return FileResponse(web/'index.html')
    return app

from .process_start_gate import await_start
await_start('api')
app=create_app()
