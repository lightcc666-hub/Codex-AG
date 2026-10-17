"""Public error boundary. Never serialize exception internals or supplied input values."""
from __future__ import annotations

import json
import re
import sqlite3
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from .core import uid

DEFAULTS = {
    400: ('BAD_REQUEST', '请求格式不正确，请检查后重新提交'),
    401: ('UNAUTHENTICATED', '访问令牌无效，请重新登录'),
    403: ('FORBIDDEN', '当前角色无权执行此操作'),
    404: ('NOT_FOUND', '资源不存在或当前角色不可见'),
    405: ('METHOD_NOT_ALLOWED', '此接口不支持当前请求方法'),
    409: ('CONFLICT', '状态或版本冲突，请刷新并核对当前状态'),
    413: ('PAYLOAD_TOO_LARGE', '请求内容过大，请缩小范围'),
    422: ('VALIDATION_ERROR', '输入未满足业务约束，请检查字段'),
    429: ('RATE_LIMITED', '请求额度受限，请等待后重试'),
    500: ('INTERNAL_ERROR', '服务处理失败，结果尚未确认'),
    503: ('DEPENDENCY_UNAVAILABLE', '依赖暂不可用，结果尚未确认'),
}
SAFE_ID = re.compile(r'^[A-Za-z0-9_.:-]{1,160}$')
UNSAFE = re.compile(r'(?i)(bearer\s|authorization\s*[:=]|api[_-]?key\s*[:=]|password\s*[:=]|secret\s*[:=]|token\s*[:=]|traceback|[a-z]:[\\/]|(?:^|[\s\"\x27(：:])/(?:[^\s/]+/|workspace\b|tmp\b|home\b|etc\b))')

def safe_text(value, request, fallback, limit=500):
    # Treat path separators conservatively, including a single filename next to Chinese text.
    if not isinstance(value, str) or len(value) > limit or UNSAFE.search(value) or '/' in value or '\\' in value:
        return fallback
    tokens = getattr(request.app.state, 'tokens', {}).values()
    if any(token and token in value for token in tokens):
        return fallback
    if any(ord(c) < 32 and c not in '\n\t' for c in value):
        return fallback
    return value

def error_response(request, status, detail=None, headers=None):
    default_code, default_message = DEFAULTS.get(status, ('REQUEST_REJECTED', '请求未完成，请检查当前资源状态'))
    detail = detail if isinstance(detail, dict) else {'message': detail}
    rid = getattr(request.state, 'request_id', None) or uid('req')
    request.state.request_id = rid
    code = detail.get('code', default_code)
    if not isinstance(code, str) or not re.fullmatch(r'[A-Z][A-Z0-9_]{0,79}', code) or safe_text(code, request, None) is None:
        code = default_code
    message = safe_text(detail.get('message'), request, default_message)
    # Unknown dependency/internal details are never public, including explicit HTTP 5xx.
    if status >= 500:
        message = default_message
    elif not re.search('[\u4e00-\u9fff]', message):
        message = default_message
    uncertain = status >= 500 or code in ('REQUEST_OUTCOME_UNKNOWN', 'IDEMPOTENCY_CONFLICT')
    mutation = request.method in ('POST', 'PUT', 'PATCH', 'DELETE')
    action = ('请先查询关联任务与业务对象；结果未确认前保留原幂等键，禁止换键重复提交。其他查询可以继续。'
              if uncertain and mutation else
              '请稍后刷新此资源；其他资源查询可以继续。' if status >= 500 or status == 429 else
              '请重新登录后继续；当前请求未获授权。' if status == 401 else
              '请使用有权限的角色；其他已授权资源可以继续访问。' if status == 403 else
              '请刷新当前资源并检查输入；其他资源查询可以继续。')
    family = request.url.path.removeprefix('/api/v1/').split('/')[0]
    scope = {'datasets': '本次数据集请求', 'raw-inputs': '本次原始数据请求', 'jobs': '本次任务请求',
             'internal': '本次内部任务请求', 'experiments': '本次研究实验请求', 'models': '本次模型请求',
             'orders': '本次研究订单请求', 'accounts': '本次研究账户请求', 'research-items': '本次资料请求',
             'settings': '本次设置请求', 'engineering': '本次工程证据请求'}.get(family, '当前请求涉及的资源')
    error = {'code': code, 'message': message, 'request_id': rid,
             'retryable': status in (429, 503) and not mutation,
             'resource_scope': scope, 'next_action': action}
    response_headers = {'X-Request-ID': rid, 'X-Content-Type-Options': 'nosniff'}
    retry = (headers or {}).get('Retry-After', (headers or {}).get('retry-after'))
    retry = detail.get('retry_after_seconds', retry)
    if status in (429, 503) and retry is not None:
        try:
            if isinstance(retry, bool): raise ValueError()
            seconds = int(str(retry))
            if 0 <= seconds <= 86400:
                error['retry_after_seconds'] = seconds
                response_headers['Retry-After'] = str(seconds)
        except (ValueError, TypeError):
            pass
    if status == 503 and 'retry_after_seconds' not in error:
        error['retry_after_seconds'] = 2
        response_headers['Retry-After'] = '2'
    details = detail.get('details')
    if isinstance(details, list):
        error['details'] = []
        for item in details[:50]:
            if not isinstance(item, dict): continue
            field = item.get('field')
            if not isinstance(field, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,160}', field) or safe_text(field, request, None) is None: continue
            entry = {'field': field, 'message': safe_text(item.get('message'), request, '字段值不符合约束')}
            if isinstance(item.get('code'), str) and SAFE_ID.fullmatch(item['code']) and safe_text(item['code'], request, None): entry['code'] = item['code']
            error['details'].append(entry)
    for key in ('task_id', 'run_id'):
        value = detail.get(key)
        if isinstance(value, str) and SAFE_ID.fullmatch(value) and safe_text(value, request, None): error[key] = value
    conflict=detail.get('conflict')
    if code=='VERSION_CONFLICT' and isinstance(conflict,dict) and type(conflict.get('current_version')) is int:
        fields=[]
        for item in conflict.get('fields',[])[:30]:
            if not isinstance(item,dict):continue
            field=item.get('field');value=item.get('latest_value')
            if not isinstance(field,str) or not SAFE_ID.fullmatch(field) or not safe_text(field,request,None):continue
            if isinstance(value,str):value=safe_text(value,request,'内容已隐藏，请重新读取有权访问的对象')
            elif value is not None and not isinstance(value,(bool,int,float)):continue
            fields.append({'field':field,'latest_value':value})
        error['conflict']={'resource_type':safe_text(conflict.get('resource_type'),request,'当前对象'),'current_version':conflict['current_version'],
                           'submitted_version':conflict.get('submitted_version') if type(conflict.get('submitted_version')) is int else None,'fields':fields}
    if 'task_id' not in error:
        match = re.fullmatch(r'/api/v1/(?:internal/)?jobs/(job_[A-Za-z0-9_-]+)(?:/[^/]+)?', request.url.path)
        if match and safe_text(match.group(1), request, None): error['task_id'] = match.group(1)
    # Preserve existing data-quality diagnostics, with an explicit public schema.
    quality = detail.get('quality_report')
    if isinstance(quality, dict):
        public = {}
        for key in ('status', 'schema_version'):
            if key in quality: public[key] = safe_text(quality[key], request, '不可用')
        if isinstance(quality.get('rejected_rows'), int): public['rejected_rows'] = quality['rejected_rows']
        for key in ('issues', 'warnings'):
            if isinstance(quality.get(key), list):
                public[key] = [{k: safe_text(v, request, '字段内容已隐藏') if isinstance(v, str) else v
                                for k, v in item.items() if k in ('code', 'message', 'row', 'symbol', 'date') and isinstance(v, (str, int))}
                               for item in quality[key][:100] if isinstance(item, dict)]
        if isinstance(quality.get('checks'), list):
            public['checks'] = [v for v in quality['checks'][:100] if isinstance(v, str) and SAFE_ID.fullmatch(v) and safe_text(v, request, None)]
        error['quality_report'] = public
    return JSONResponse({'error': error, 'request_id': rid}, status_code=status, headers=response_headers)

class ErrorBoundaryMiddleware(BaseHTTPMiddleware):
    """Outside auth/host middleware, including storage failures before routing."""
    async def dispatch(self, request, call_next):
        request.state.request_id = uid('req')
        try:
            response = await call_next(request)
            if response.status_code >= 400:
                raw = b''.join([chunk async for chunk in response.body_iterator])
                try:
                    payload = json.loads(raw)
                    detail = payload.get('error', payload.get('detail')) if isinstance(payload, dict) else None
                except (ValueError, UnicodeError):
                    detail = None
                result = error_response(request, response.status_code, detail, response.headers)
                if response.headers.get('X-Idempotent-Replay') == 'true': result.headers['X-Idempotent-Replay'] = 'true'
                return result
            response.headers['X-Request-ID'] = request.state.request_id
            response.headers['X-Content-Type-Options'] = 'nosniff'
            return response
        except sqlite3.OperationalError:
            return error_response(request, 503, {'code': 'STORAGE_UNAVAILABLE'})
        except Exception:
            return error_response(request, 500)
