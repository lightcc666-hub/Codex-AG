"""Reference-only durable job output and exact idempotent HTTP response bodies."""
from __future__ import annotations
import json
from pathlib import Path
from . import artifact_publication as ap

ENCODING='payload-reference-v1'


def stage_payload(var_dir,kind,identifier,payload):
    reference=ap.stage_json(var_dir,kind,identifier,identifier,payload)
    return {'artifact_encoding':ENCODING,'publication_intent':reference['publication_id']},reference


def check_nested_references(var_dir,value):
    """A valid cached response must not vouch for a now-corrupted inner artifact."""
    pending=[value];count=0
    while pending:
        current=pending.pop();count+=1
        if count>200000:ap.fail('ARTIFACT_STRUCTURE_INVALID','缓存响应结构超过安全上限')
        if isinstance(current,dict):
            if current.get('publication_ref'):
                ap.verify_publication(var_dir,current['publication_ref'])
            pending.extend(current.values())
        elif isinstance(current,list):pending.extend(current)


def read_payload(var_dir,stored,kind,identifier):
    if not isinstance(stored,dict) or stored.get('artifact_encoding')!=ENCODING:
        if isinstance(stored,dict) and ('artifact_encoding' in stored or (kind=='job_result' and ('publication_ref' in stored or 'publication_intent' in stored))):
            ap.fail('ARTIFACT_REFERENCE_INTEGRITY','响应引用编码缺失或不受支持')
        return stored  # Historical row; explicit backup-backed adoption is separate.
    if set(stored)-{'artifact_encoding','publication_ref','publication_intent'}:
        ap.fail('ARTIFACT_REFERENCE_INTEGRITY','响应引用包含未经验证的行内内容')
    ap.pending_guard(stored)
    if not stored.get('publication_ref'):ap.fail('ARTIFACT_REFERENCE_INTEGRITY','响应缺少已发布引用')
    manifest=ap.verify_publication(var_dir,stored['publication_ref'])
    if manifest['owner_kind']!=kind or manifest['owner_id']!=identifier:
        ap.fail('ARTIFACT_REFERENCE_INTEGRITY','响应引用所属对象不匹配')
    result=json.loads((Path(var_dir)/manifest['path']).read_text())
    check_nested_references(var_dir,result)
    return result


def cached_body(var_dir,raw,scope,status):
    stored=json.loads(raw) if isinstance(raw,str) else raw
    if not isinstance(stored,dict) or stored.get('artifact_encoding')!=ENCODING:
        if isinstance(stored,dict) and ('artifact_encoding' in stored or (set(stored).issubset({'publication_ref','publication_intent'}) and stored)):
            ap.fail('ARTIFACT_REFERENCE_INTEGRITY','缓存响应引用编码缺失或不受支持')
        check_nested_references(var_dir,stored)
        return stored
    payload=read_payload(var_dir,stored,'api_response',scope)
    if set(payload)!={'http_status','body'} or payload['http_status']!=status:
        ap.fail('ARTIFACT_REFERENCE_INTEGRITY','缓存响应状态与发布内容不匹配')
    return payload['body']
