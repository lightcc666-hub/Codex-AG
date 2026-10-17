"""Bounded, content-free checkpoint observations stored in existing job events."""
from __future__ import annotations
import json
from pathlib import Path
import re
import sqlite3
from typing import Literal
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from .core import storage_coordinator

CODE_MESSAGES = {
    'DOCUMENT_CHECKPOINT_STORAGE_FULL': '检查点容量拒绝；提交结果未知，请核对持久前缀',
    'DOCUMENT_CHECKPOINT_STORAGE_LOCKED': '检查点存储繁忙；提交结果未知，请核对持久前缀',
    'DOCUMENT_CHECKPOINT_STORAGE_READ_ONLY': '检查点存储只读；提交结果未知，请核对权限与前缀',
    'DOCUMENT_CHECKPOINT_STORAGE_QUOTA': '检查点配额拒绝；提交结果未知，请核对持久前缀',
    'DOCUMENT_CHECKPOINT_STORAGE_PERMISSION': '检查点存储权限不足；提交结果未知，请核对权限与前缀',
    'DOCUMENT_CHECKPOINT_STORAGE_UNAVAILABLE': '检查点存储不可用；提交结果未知，请核对持久前缀',
    'DOCUMENT_CHECKPOINT_MIGRATION_REQUIRED': '检查点结构需要迁移；请保留历史并核对版本',
    'DOCUMENT_CHECKPOINT_SCHEMA_INVALID': '检查点结构异常；请保留历史并核对版本',
    'DOCUMENT_CHECKPOINT_INTEGRITY': '检查点完整性异常；请保留历史并核对',
    'DOCUMENT_CHECKPOINT_STALE': '检查点绑定已变化；请保留原始证据',
    'DOCUMENT_CHECKPOINT_BINDING': '检查点任务绑定异常；请核对固定输入',
    'DOCUMENT_CHECKPOINT_CANCELLED': '检查点操作已取消；请保留原始证据',
    'DOCUMENT_CHECKPOINT_NOT_INITIALIZED': '检查点尚未初始化；请核对原任务',
    'DOCUMENT_CHECKPOINT_CONFLICT': '检查点单元冲突；请保留原始证据',
    'DOCUMENT_CHECKPOINT_PREFIX': '检查点前缀不连续；请保留原始证据',
    'DOCUMENT_CHECKPOINT_UNIT': '检查点单元无效；请核对原任务',
    'DOCUMENT_CHECKPOINT_LIMIT': '检查点超过固定容量；请核对原任务',
    'DOCUMENT_CHECKPOINT_INVALID': '检查点内容校验失败；请保留原始证据',
    'STALE_LEASE': '任务租约已失效；请核对当前尝试',
    'CHECKPOINT_API_REJECTED': '检查点请求被拒绝；提交结果未知，请核对持久前缀',
    'CHECKPOINT_TRANSPORT_UNKNOWN': '检查点通信结果未知；请先核对持久前缀',
}
CODE_HTTP_STATUS = {code: 409 for code in CODE_MESSAGES if code not in ('CHECKPOINT_API_REJECTED','CHECKPOINT_TRANSPORT_UNKNOWN')}
CODE_HTTP_STATUS.update({code: 503 for code in (
    'DOCUMENT_CHECKPOINT_STORAGE_LOCKED','DOCUMENT_CHECKPOINT_STORAGE_READ_ONLY','DOCUMENT_CHECKPOINT_STORAGE_PERMISSION',
    'DOCUMENT_CHECKPOINT_STORAGE_UNAVAILABLE','DOCUMENT_CHECKPOINT_MIGRATION_REQUIRED','DOCUMENT_CHECKPOINT_SCHEMA_INVALID')})
CODE_HTTP_STATUS['DOCUMENT_CHECKPOINT_STORAGE_FULL'] = 507
CODE_HTTP_STATUS['DOCUMENT_CHECKPOINT_STORAGE_QUOTA'] = 507
CODE_HTTP_STATUS.update({code: 422 for code in ('DOCUMENT_CHECKPOINT_UNIT','DOCUMENT_CHECKPOINT_LIMIT','DOCUMENT_CHECKPOINT_INVALID')})


class DocumentDiagnostic(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')
    version: Literal[1] = 1
    stage: Literal['CHECKPOINT_READ','CHECKPOINT_WRITE']
    unit_key: str | None = Field(default=None, max_length=80)
    code: str
    binding_sha256: str | None = Field(default=None, pattern=r'^[a-f0-9]{64}$')
    outcome: Literal['UNKNOWN'] = 'UNKNOWN'
    authority: Literal['WORKER_OBSERVATION'] = 'WORKER_OBSERVATION'

    @field_validator('version', mode='before')
    @classmethod
    def integer_version(cls, value):
        if type(value) is not int or value != 1: raise ValueError('invalid diagnostic version')
        return value

    @field_validator('code')
    @classmethod
    def known_code(cls, value):
        if value not in CODE_MESSAGES: raise ValueError('unknown diagnostic code')
        return value

    @model_validator(mode='after')
    def stage_fields(self):
        if self.stage == 'CHECKPOINT_READ':
            if self.unit_key is not None or self.binding_sha256 is not None:
                raise ValueError('read observation has no verified binding or unit')
        elif self.unit_key not in ('parse:manifest','translation:started','translation:result'):
            match = re.fullmatch(r'(?:page|segment):([1-9][0-9]{0,3})', self.unit_key or '')
            if not match or int(match[1]) > 5000: raise ValueError('unregistered checkpoint unit shape')
        return self


def _fail(code, message, status):
    raise HTTPException(status, {'code':code,'message':message})


def get_history(var_dir, job_id):
    """Read metadata only, with a read-only SQLite URI and one consistent snapshot."""
    try:
        path = (Path(var_dir).resolve()/'business.sqlite').as_uri()+'?mode=ro'
        with storage_coordinator(var_dir), sqlite3.connect(path, uri=True) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute('BEGIN')
            job = conn.execute('SELECT kind,attempt,fence FROM jobs WHERE id=?',(job_id,)).fetchone()
            if not job or job['kind'] not in ('document_parse','document_translate'):
                _fail('DOCUMENT_DIAGNOSTIC_NOT_FOUND','文档任务不存在',404)
            rows = conn.execute("SELECT seq,at,detail FROM job_events WHERE job_id=? AND event='DOCUMENT_STORAGE_DIAGNOSTIC' ORDER BY seq LIMIT 4",(job_id,)).fetchall()
            if len(rows)>3: _fail('DOCUMENT_DIAGNOSTIC_INTEGRITY','文档诊断历史超过任务尝试上限',409)
            items=[]; previous_attempt=0; previous_fence=0
            for row in rows:
                if len(row['detail'].encode())>4096: raise ValueError('oversized diagnostic')
                detail=json.loads(row['detail'])
                if not isinstance(detail,dict) or set(detail)!={'attempt','fence','diagnostic'}: raise ValueError('invalid event')
                attempt,fence=detail['attempt'],detail['fence']
                if (type(attempt) is not int or not previous_attempt<attempt<=min(3,job['attempt'])
                        or type(fence) is not int or not previous_fence<fence<=job['fence']):
                    raise ValueError('invalid lease history')
                diagnostic=DocumentDiagnostic.model_validate(detail['diagnostic'])
                unit=diagnostic.unit_key
                if unit and (unit.startswith('translation:') != (job['kind']=='document_translate')):
                    raise ValueError('diagnostic unit kind mismatch')
                items.append({'seq':row['seq'],'at':row['at'],'attempt':attempt,'fence':fence,'diagnostic':diagnostic.model_dump()})
                previous_attempt,previous_fence=attempt,fence
            return {'job_id':job_id,'items':items}
    except (sqlite3.Error,OSError):
        _fail('DOCUMENT_DIAGNOSTIC_UNAVAILABLE','文档诊断历史暂不可读取，请保留原任务',503)
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
        _fail('DOCUMENT_DIAGNOSTIC_INTEGRITY','文档诊断历史格式或租约绑定异常',409)
