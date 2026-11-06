"""Version-bound, rights-gated acquisition; publication remains job-fenced."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit, parse_qs

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from . import connectors, document_jobs as docs
from .artifact_publication import (owner_reference, pending_value, register_owner,
                                   stage_json, publication_info, verify_publication)
from .core import database, db, digest, now, uid
from .library import CATALOG, _get, actor, event, fail, rights_for

router = APIRouter()
POLICY_VERSION = 'acquisition-v1'


def _owner(var_dir, record):
    with sqlite3.connect(Path(var_dir, CATALOG).resolve().as_uri()+'?mode=ro', uri=True) as conn:
        row = conn.execute('SELECT data FROM document_asset WHERE id=?', (record['owner_id'],)).fetchone()
    with sqlite3.connect(Path(var_dir, 'business.sqlite').resolve().as_uri()+'?mode=ro', uri=True) as conn:
        job = conn.execute('SELECT status,lease_until FROM jobs WHERE id=?', (record['task_id'],)).fetchone()
    if row:
        value = json.loads(row[0])
        if value.get('job_id') == record['task_id'] and owner_reference(value).get('publication_id') == record['id'] and job and job[0] == 'SUCCEEDED':
            return 'COMMITTED'
    from .queue_clock import job_owner_state
    return job_owner_state(var_dir,record['task_id'])


register_owner('document_asset', _owner)


def init_db(var_dir):
    docs.init_db(var_dir)
    with database(var_dir,CATALOG) as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS document_asset_attestation(
                id TEXT PRIMARY KEY, asset_id TEXT NOT NULL, parse_id TEXT NOT NULL,
                created_at TEXT NOT NULL, data TEXT NOT NULL, sha256 TEXT NOT NULL,
                UNIQUE(asset_id,parse_id));
            CREATE TRIGGER IF NOT EXISTS immutable_asset_attestation_update
                BEFORE UPDATE ON document_asset_attestation BEGIN SELECT RAISE(ABORT,'immutable asset attestation'); END;
            CREATE TRIGGER IF NOT EXISTS immutable_asset_attestation_delete
                BEFORE DELETE ON document_asset_attestation BEGIN SELECT RAISE(ABORT,'immutable asset attestation'); END;
        """)


class AcquisitionVersion(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    version: str = Field(min_length=1, max_length=200)
    source: connectors.Source
    url: str = Field(min_length=1, max_length=4000)
    asset_kind: Literal['PDF','MARKDOWN']
    license: str = Field(min_length=1, max_length=1000)
    rights_basis: str = Field(min_length=1, max_length=4000)
    license_url: str | None = Field(default=None, max_length=4000)


def _role(request):
    if actor(request) not in {'owner','researcher'}:
        fail('FORBIDDEN', '仅所有者或研究者可以申请原件获取', 403)


def _request(recipe):
    return connectors.DownloadInput(source=recipe['source'], url=recipe['url'],
        source_record_id=recipe['source_record_id'], asset_kind=recipe['asset_kind'],
        file_version=recipe['version'], license=recipe['license'], rights=recipe['rights'],
        rights_basis=recipe['rights_basis'], license_url=recipe.get('license_url'),
        max_bytes=docs.MAX_PDF_BYTES if recipe['asset_kind']=='PDF' else docs.MAX_TEXT_BYTES,
        max_requests=5, max_seconds=60)


def _check_recipe(recipe):
    body = _request(recipe)
    if {key.casefold() for key in parse_qs(urlsplit(body.url).query)} & {'token','key','api_key','access_token','auth','authorization','signature','sig'}:
        raise connectors.ConnectorError('UNSAFE_URL','来源URL不得登记凭证查询参数')
    if body.asset_kind == 'PDF' and body.license_url is not None:
        raise connectors.ConnectorError('UNSUPPORTED_LICENSE_URL','PDF许可依据使用登记快照，不接受未核验附加URL')
    # Structural checks only here: real DNS is revalidated by SafeHTTP before every request.
    connectors.validate_destination(body.url, connectors.ASSET_HOSTS[body.source], resolver=lambda _: ['93.184.216.34'])
    if body.asset_kind == 'MARKDOWN':
        connectors.validate_markdown_source(body)
    return body


@router.post('/research-items/{item_id}/acquisition-versions', status_code=201)
def create_acquisition_version(item_id: str, body: AcquisitionVersion, request: Request):
    _role(request)
    rights = rights_for(body.license)
    if rights['download'] != 'ALLOW' or rights['local_parse'] != 'ALLOW':
        fail('BLOCKED_RIGHTS','未知或禁止的许可不能登记可下载原件',409)
    with db(request, CATALOG) as conn:
        item = _get(conn, 'research_item', item_id)
        row = conn.execute('SELECT * FROM source_record WHERE item_id=? ORDER BY created_at DESC,id DESC LIMIT 1', (item_id,)).fetchone()
        if not row:
            fail('SOURCE_RECORD_REQUIRED','先登记资料来源',409)
        source = json.loads(row['data'])
        recipe = {**body.model_dump(), 'rights':rights, 'source_record_id':row['id'],
                  'source_record_sha256':digest(source), 'policy_version':POLICY_VERSION}
        try:
            _check_recipe(recipe)
        except connectors.ConnectorError as exc:
            fail(exc.code,exc.message,409)
        if body.asset_kind == 'MARKDOWN':
            repository = '/'.join(urlsplit(body.url).path.strip('/').split('/')[:2])
            origin = urlsplit(source['source_url'])
            if origin.hostname != 'github.com' or origin.path.rstrip('/').removesuffix('.git').strip('/').casefold() != repository.casefold():
                fail('SOURCE_REPOSITORY_MISMATCH','固定提交文档与已登记来源仓库不一致',409)
        existing = conn.execute('SELECT data FROM research_version WHERE item_id=? AND version=?',(item_id,body.version)).fetchone()
        if existing:
            value = _get(conn,'research_version',json.loads(existing['data'])['id'])
            old = value.get('acquisition',{})
            # New unrelated source records do not silently move an existing frozen recipe.
            if any(old.get(key)!=val for key,val in body.model_dump().items()):
                fail('IMMUTABLE_VERSION','同版本已有不同定义，请创建新版本',409)
            return {**value,'duplicate':True}
        stamp = now()
        value = {'id':uid('rv'),'item_id':item_id,'version':body.version,'content':'',
                 'source_url':body.url,'license':body.license,'rights':rights,'sha256':None,
                 'created_at':stamp,'actor':actor(request),'asset_status':'NOT_REQUESTED',
                 'parse_status':'NOT_STARTED','source_identity_verified':False,
                 'provenance':'REGISTERED_REMOTE_SOURCE','acquisition':recipe,'acquisition_sha256':digest(recipe)}
        conn.execute('INSERT INTO research_version VALUES (?,?,?,?,?)',(value['id'],item_id,body.version,stamp,json.dumps(value,ensure_ascii=False)))
        event(conn,item_id,'acquisition_version_registered',{'version_id':value['id'],'recipe_sha256':digest(recipe)})
        return value


def _current(var_dir, version_id, expected=None):
    version = docs.read_catalog(var_dir,'research_version',version_id)
    docs.require_rights(version,'download','local_parse')
    recipe = version.get('acquisition')
    if not recipe or version.get('acquisition_sha256') != digest(recipe) or (expected and digest(recipe)!=expected):
        fail('ACQUISITION_VERSION_CHANGED','来源获取定义缺失或版本已变化',409)
    if (recipe.get('policy_version') != POLICY_VERSION or recipe['rights'] != version['rights'] or recipe['license'] != version['license']
            or recipe['version'] != version['version'] or recipe['url'] != version['source_url']):
        fail('ACQUISITION_VERSION_CHANGED','来源策略或许可已变化',409)
    with database(var_dir,CATALOG) as conn:
        row = conn.execute('SELECT item_id,data FROM source_record WHERE id=?',(recipe['source_record_id'],)).fetchone()
        item = _get(conn,'research_item',version['item_id'])
    if not row or row['item_id'] != version['item_id'] or digest(json.loads(row['data'])) != recipe['source_record_sha256']:
        fail('SOURCE_RECORD_CHANGED','固定来源记录缺失或摘要已变化',409)
    if item.get('status') == 'REJECTED':
        fail('SOURCE_REJECTED','来源已被拒绝，停止新获取或发布',409)
    try:
        _check_recipe(recipe)
    except connectors.ConnectorError as exc:
        fail(exc.code,exc.message,409)
    return version


def enqueue_download(version_id: str, request: Request):
    _role(request)
    version = _current(request.app.state.var_dir,version_id)
    try:
        connectors.ConnectorConfig.from_env().require_download_enabled()
    except connectors.ConnectorError as exc:
        fail(exc.code,exc.message,409)
    with db(request,CATALOG) as conn:
        rows = conn.execute("SELECT data FROM document_task WHERE kind='document_download'").fetchall()
    for row in rows:
        value = json.loads(row['data'])
        if value['version_id'] == version_id and value.get('job_id'):
            from .jobs import get_job
            job = get_job(value['job_id'],request)
            if job['status'] not in {'FAILED','CANCELLED'}:
                return {**job,'job_id':value['job_id'],'document_task_id':value['id'],'duplicate':True}
    return docs._queue_task(request,'document_download',{'version_id':version_id,
        'acquisition_sha256':version['acquisition_sha256'],'policy_version':POLICY_VERSION})


def execute_download(payload, var_dir):
    connectors.ConnectorConfig.from_env().require_download_enabled()
    task = docs.read_catalog(var_dir,'document_task',payload['task_id'])
    if task['kind'] != 'document_download' or task['policy_version'] != POLICY_VERSION:
        raise ValueError('TASK_KIND_MISMATCH')
    version = _current(var_dir,task['version_id'],task['acquisition_sha256'])
    with database(var_dir,CATALOG) as conn:
        staged = conn.execute('SELECT data FROM document_asset WHERE version_id=?',(version['id'],)).fetchone()
    if staged:
        prior = json.loads(staged['data'])
        if prior.get('task_id') != task['id'] or prior.get('job_id') != task['job_id']:
            fail('IMMUTABLE_VERSION','此版本已绑定其他原件发布任务',409)
        docs.source_bytes(var_dir,prior)
        manifest = (Path(var_dir).resolve()/prior['manifest_path']).resolve()
        if not manifest.is_relative_to(Path(var_dir).resolve()/'research_library'/'download_manifests'):
            raise ValueError('DOWNLOAD_MANIFEST_PATH')
        fetched = {**json.loads(manifest.read_text()),'manifest_path':prior['manifest_path']}
    else:
        fetched = connectors.DocumentFetcher().fetch(_request(version['acquisition']),var_dir)
    result = {'task_id':task['id'],'version_id':version['id'],'acquisition_sha256':task['acquisition_sha256'],
              'download':fetched}
    result['result_sha256'] = digest(result)
    return result


def publish_download(payload, result, var_dir):
    task = docs.read_catalog(var_dir,'document_task',payload['task_id'])
    version = _current(var_dir,task['version_id'],task['acquisition_sha256'])
    if (task['kind'] != 'document_download' or not task.get('job_id') or result.get('task_id') != task['id']
            or result.get('version_id') != version['id'] or result.get('acquisition_sha256') != task['acquisition_sha256']
            or result.get('result_sha256') != digest({k:v for k,v in result.items() if k!='result_sha256'})):
        raise ValueError('DOWNLOAD_TASK_BINDING')
    fetched = result['download']
    base = Path(var_dir).resolve()
    manifest_path = (base / fetched['manifest_path']).resolve()
    if not manifest_path.is_relative_to(base/'research_library'/'download_manifests') or not manifest_path.is_file():
        raise ValueError('DOWNLOAD_MANIFEST_PATH')
    stored = json.loads(manifest_path.read_text())
    if stored != {k:v for k,v in fetched.items() if k!='manifest_path'}:
        raise ValueError('DOWNLOAD_MANIFEST_INTEGRITY')
    recipe = version['acquisition']
    expected = {'source':recipe['source'],'source_record_id':recipe['source_record_id'],
                'original_url':recipe['url'],'license':recipe['license'],'rights':recipe['rights'],
                'rights_basis':recipe['rights_basis'],'asset_kind':recipe['asset_kind'],'file_version':recipe['version']}
    if any(fetched.get(k)!=v for k,v in expected.items()):
        raise ValueError('DOWNLOAD_SOURCE_BINDING')
    path, content = docs.source_bytes(var_dir,fetched)
    if len(content) != fetched['size_bytes']:
        raise ValueError('DOWNLOAD_LENGTH')
    if recipe['asset_kind'] == 'PDF':
        if fetched['content_type'] != 'application/pdf': raise ValueError('DOWNLOAD_TYPE')
        connectors.validate_pdf_file(path)
    else:
        if fetched['content_type'] != 'text/markdown' or fetched['final_url'] != recipe['url']: raise ValueError('DOWNLOAD_TYPE')
        connectors.validate_markdown_bytes(content,fetched['mime_type'])
        snapshot = fetched['license_snapshot']
        import hashlib
        if snapshot['url'] != recipe['license_url'] or snapshot['sha256'] != hashlib.sha256(snapshot['text'].encode()).hexdigest():
            raise ValueError('LICENSE_SNAPSHOT_INTEGRITY')
        connectors.validate_mit_license(snapshot['text'].encode(),{'content-type':'text/plain'})
    value = {**fetched,'id':'da_'+task['id'],'version_id':version['id'],'job_id':task['job_id'],
             'task_id':task['id'],'created_at':now(),'actor':task['actor'],
             'acquisition_sha256':task['acquisition_sha256'],'source_record_sha256':recipe['source_record_sha256'],
             'result_sha256':result['result_sha256'],'publication_status':'STAGED'}
    with database(var_dir,CATALOG) as conn:
        old = conn.execute('SELECT data FROM document_asset WHERE version_id=?',(version['id'],)).fetchone()
        if old:
            prior = json.loads(old['data'])
            if prior.get('task_id')!=task['id'] or prior['sha256']!=value['sha256']:
                fail('IMMUTABLE_VERSION','此版本已有不同原件或任务，不得覆盖',409)
            if prior.get('publication_intent'):
                prior['publication_ref'] = publication_info(var_dir,prior['publication_intent'])
            return prior
        reference = stage_json(var_dir,'document_asset',value['id'],task['job_id'],value)
        value['publication_ref'] = reference
        conn.execute('INSERT INTO document_asset VALUES (?,?,?,?,?)',(value['id'],version['id'],value['sha256'],value['created_at'],json.dumps(pending_value(value),ensure_ascii=False)))
        event(conn,version['item_id'],'download_staged',{'version_id':version['id'],'asset_id':value['id'],'job_id':task['job_id']})
    return value


@router.get('/research-versions/{version_id}/assets')
def list_assets(version_id: str, request: Request):
    docs.read_catalog(request.app.state.var_dir,'research_version',version_id)
    with db(request,CATALOG) as conn:
        rows = conn.execute('SELECT id,data FROM document_asset WHERE version_id=? ORDER BY created_at',(version_id,)).fetchall()
    items=[]
    from fastapi import HTTPException
    for row in rows:
        value = json.loads(row['data'])
        try:
            if value.get('job_id'):
                docs.require_job_succeeded(request.app.state.var_dir,value['job_id'])
            asset = docs.read_catalog(request.app.state.var_dir,'document_asset',row['id'])
            docs.source_bytes(request.app.state.var_dir,asset)
        except HTTPException as exc:
            if exc.detail.get('code') in {'ARTIFACT_PENDING','ARTIFACT_NOT_PUBLISHED'}:
                continue
            raise
        items.append(asset)
    return {'items':items}


LEGACY_PROVENANCE_FIELDS = ('original_url','final_url','declared_length','mime_type','file_version',
    'source_record_id','license_snapshot','fetched_at','fetcher_version','verification')


def _raw_asset(var_dir, asset_id):
    with database(var_dir,CATALOG) as conn:
        row=conn.execute('SELECT data FROM document_asset WHERE id=?',(asset_id,)).fetchone()
    if not row:
        fail('NOT_FOUND','原件不存在',404)
    return json.loads(row['data'])


def _verified_legacy_parse(var_dir, asset, parse_id):
    parsed=docs.published(var_dir,'document_parse',parse_id)
    task=docs.read_catalog(var_dir,'document_task',parsed['task_id'])
    source=task['source']
    docs.source_bytes(var_dir,asset)
    if (source.get('id') != asset['id'] or source.get('path') != asset['path']
            or source.get('sha256') != asset['sha256'] or parsed.get('source_sha256') != asset['sha256']
            or parsed.get('version_id') != asset['version_id'] or task.get('version_id') != asset['version_id']
            or source.get('content_type') != 'application/pdf' or asset.get('content_type') != 'application/pdf'
            or parsed.get('source_type') != 'application/pdf' or not isinstance(parsed.get('page_count'),int)
            or isinstance(parsed.get('page_count'),bool) or parsed['page_count'] < 1
            or parsed.get('status') not in {'NEEDS_REVIEW','PARTIAL','NEEDS_OCR'}):
        fail('ASSET_ATTESTATION_BINDING','已发布解析不对应此原件的明确身份、版本与字节',409)
    return parsed


def project_legacy_asset(var_dir, asset):
    """Read overlay only. Never write invented acquisition facts into historical rows."""
    missing=[key for key in LEGACY_PROVENANCE_FIELDS if key not in asset]
    with database(var_dir,CATALOG) as conn:
        row=conn.execute('SELECT data,sha256 FROM document_asset_attestation WHERE asset_id=? ORDER BY created_at DESC,id DESC LIMIT 1',(asset['id'],)).fetchone()
    if not row and not missing and asset.get('status') != 'MAGIC_VALIDATED':
        return asset
    current={**asset}
    for key in missing:
        current[key]=None
    current.update(status='LEGACY_UNVERIFIED', legacy_original_status=asset.get('status'),
        provenance_coverage={'status':'LEGACY_INCOMPLETE','missing_fields':missing,
            'network_origin':'UNKNOWN','historical_facts_backfilled':False},
        attestation=None, next_action='PARSE_THEN_EXPLICIT_REVALIDATE')
    if not row:
        return current
    attestation=json.loads(row['data'])
    if (digest(attestation) != row['sha256'] or attestation['original_record_sha256'] != digest(asset)
            or attestation['source_sha256'] != asset['sha256'] or attestation['version_id'] != asset['version_id']):
        fail('ASSET_ATTESTATION_INTEGRITY','历史原件或再验证记录已经变化',409)
    parsed=_verified_legacy_parse(var_dir,asset,attestation['parse_id'])
    if parsed['result_sha256'] != attestation['parse_result_sha256']:
        fail('ASSET_ATTESTATION_INTEGRITY','绑定的已发布解析已经变化',409)
    current.update(status='READABILITY_REVALIDATED',attestation=attestation,next_action=None,
        verification={'status':'READABLE_PDF','page_count':parsed['page_count'],'text_status':parsed['status'],
            'verified_at':attestation['attested_at'],'validator_version':attestation['validator_version']})
    return current


class RevalidateAsset(BaseModel):
    model_config=ConfigDict(extra='forbid')
    parse_id: str = Field(min_length=1,max_length=200)


@router.post('/document-assets/{asset_id}/revalidate')
def revalidate_asset(asset_id: str, body: RevalidateAsset, request: Request):
    _role(request)
    var_dir=request.app.state.var_dir
    asset=_raw_asset(var_dir,asset_id)
    if asset.get('job_id') or not any(key not in asset for key in LEGACY_PROVENANCE_FIELDS) and asset.get('status') != 'MAGIC_VALIDATED':
        fail('LEGACY_REVALIDATION_NOT_REQUIRED','此原件已有正式获取验证记录',409)
    version=docs.read_catalog(var_dir,'research_version',asset['version_id'])
    docs.require_rights(version,'local_parse')
    docs.require_rights(asset,'local_parse')
    parsed=_verified_legacy_parse(var_dir,asset,body.parse_id)
    attestation={'id':uid('aat'),'asset_id':asset_id,'version_id':asset['version_id'],
        'original_record_sha256':digest(asset),'source_sha256':asset['sha256'],
        'parse_id':body.parse_id,'parse_result_sha256':parsed['result_sha256'],
        'attested_at':now(),'actor':actor(request),'validator_version':'legacy-published-pdf-parse-v1',
        'scope':'READABILITY_ONLY','historical_network_provenance':'UNKNOWN',
        'original_record_preserved':True,'status':'READABILITY_REVALIDATED'}
    with db(request,CATALOG) as conn:
        current=conn.execute('SELECT data FROM document_asset WHERE id=?',(asset_id,)).fetchone()
        if not current or digest(json.loads(current['data'])) != digest(asset):
            fail('ASSET_ATTESTATION_INTEGRITY','原件登记在验证期间已经变化',409)
        old=conn.execute('SELECT data,sha256 FROM document_asset_attestation WHERE asset_id=? AND parse_id=?',(asset_id,body.parse_id)).fetchone()
        if old:
            if digest(json.loads(old['data'])) != old['sha256']:
                fail('ASSET_ATTESTATION_INTEGRITY','旧再验证记录异常',409)
        else:
            conn.execute('INSERT INTO document_asset_attestation VALUES (?,?,?,?,?,?)',
                (attestation['id'],asset_id,body.parse_id,attestation['attested_at'],json.dumps(attestation,ensure_ascii=False),digest(attestation)))
            event(conn,version['item_id'],'legacy_asset_revalidated',{'asset_id':asset_id,'attestation_id':attestation['id'],'parse_id':body.parse_id})
    return project_legacy_asset(var_dir,asset)
