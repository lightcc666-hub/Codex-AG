"""Isolated literature catalogue and manual evidence workflow.

Untrusted text is data. Nothing in this module executes repository code, fetches
arbitrary URLs or fabricates an external-provider success.
"""
from __future__ import annotations
from .admission import coordinated_mutation

import difflib
import hashlib
import ipaddress
import json
import math
import os
import re
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Literal
from urllib.parse import unquote, urlsplit, urlunsplit

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, ValidationError

from .core import database, db, digest, now, uid
from .versioning import current_version, require_version, advance_version
from .artifact_publication import owner_reference, pending_guard, pending_value
from .artifact_publication import register_owner,stage_json,bind_after_commit,verify_publication

router = APIRouter()
CATALOG = "research_catalog.sqlite"
WEIGHTS = {"relevance": 20, "method": 20, "data": 15, "reproducibility": 15, "complementarity": 10, "integration": 10, "risk": 10}
RIGHTS = ["save_metadata", "download", "local_parse", "third_party", "translate", "redistribute"]
DEFAULT_SOURCES = [
    ("arxiv", "arXiv", "https://arxiv.org", "https://info.arxiv.org/help/api/index.html", "paper", ["search", "metadata", "asset_locations"], "optional", "offset", "3 seconds per request; not yet probed"),
    ("openalex", "OpenAlex", "https://openalex.org", "https://docs.openalex.org", "index", ["search", "metadata", "asset_locations"], "optional_for_metadata", "cursor", "Provider budget must be probed before use"),
    ("crossref", "Crossref", "https://www.crossref.org", "https://www.crossref.org/documentation/retrieve-metadata/rest-api/", "index", ["search", "metadata"], "contact_email", "cursor", "Response headers required"),
    ("github", "GitHub", "https://github.com", "https://docs.github.com/en/rest", "repository", ["search", "metadata", "releases", "license"], "optional_for_public", "link_header", "Primary and secondary limits, unverified"),
    ("semantic_scholar", "Semantic Scholar", "https://www.semanticscholar.org", "https://api.semanticscholar.org/api-docs/", "index", ["search", "metadata"], "api_key", "endpoint_specific", "Account quota unconfigured"),
    ("unpaywall", "Unpaywall", "https://unpaywall.org", "https://unpaywall.org/products/api", "index", ["asset_locations"], "contact_email", "none", "Account quota unconfigured"),
    ("openreview", "OpenReview", "https://openreview.net", "https://docs.openreview.net", "paper", ["search", "metadata"], "account", "endpoint_specific", "Account quota unconfigured"),
]


def fail(code: str, message: str, status: int = 422):
    raise HTTPException(status_code=status, detail={"code": code, "message": message})


def safe_url(value: str) -> str:
    value = value.strip()
    try:
        parts = urlsplit(value)
        host = (parts.hostname or "").rstrip(".").lower()
        port = parts.port
    except ValueError:
        fail("UNSAFE_URL", "来源网址格式不合法")
    if parts.scheme != "https" or not host or parts.username or parts.password or port not in {None, 443}:
        fail("UNSAFE_URL", "来源只接受无凭证的 HTTPS 公网地址")
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".test")) or "." not in host:
        fail("UNSAFE_URL", "禁止本机、内部及测试域名")
    try:
        address = ipaddress.ip_address(host)
        if not address.is_global:
            fail("UNSAFE_URL", "禁止本机、私网与云元数据地址")
    except ValueError:
        pass
    if re.search(r"[\x00-\x20\\]", value):
        fail("UNSAFE_URL", "网址包含不允许的控制字符")
    # URLs are metadata only. A future downloader must also resolve DNS and validate every redirect.
    return urlunsplit(("https", parts.netloc.lower(), parts.path or "/", parts.query, ""))


def ensure_schema(conn: sqlite3.Connection, *, bootstrap=False):
    if not bootstrap:
        from .library_index_health import validate_catalog_schema
        validate_catalog_schema(conn, require_receipts=False)
        return
    for sql in [
        "CREATE TABLE IF NOT EXISTS source (id TEXT PRIMARY KEY, data TEXT NOT NULL)",
        "CREATE TABLE IF NOT EXISTS research_item (id TEXT PRIMARY KEY, identity TEXT UNIQUE NOT NULL, title TEXT NOT NULL, kind TEXT NOT NULL, created_at TEXT NOT NULL, data TEXT NOT NULL)",
        "CREATE TABLE IF NOT EXISTS external_identifier (identity TEXT PRIMARY KEY, item_id TEXT NOT NULL REFERENCES research_item(id))",
        "CREATE TABLE IF NOT EXISTS source_record (id TEXT PRIMARY KEY, item_id TEXT NOT NULL REFERENCES research_item(id), created_at TEXT NOT NULL, data TEXT NOT NULL)",
        "CREATE TABLE IF NOT EXISTS research_version (id TEXT PRIMARY KEY, item_id TEXT NOT NULL REFERENCES research_item(id), version TEXT NOT NULL, created_at TEXT NOT NULL, data TEXT NOT NULL, UNIQUE(item_id,version))",
        "CREATE TABLE IF NOT EXISTS translation_job (id TEXT PRIMARY KEY, version_id TEXT NOT NULL REFERENCES research_version(id), created_at TEXT NOT NULL, data TEXT NOT NULL)",
        "CREATE TABLE IF NOT EXISTS evidence (id TEXT PRIMARY KEY, item_id TEXT NOT NULL REFERENCES research_item(id), version_id TEXT NOT NULL REFERENCES research_version(id), created_at TEXT NOT NULL, data TEXT NOT NULL)",
        "CREATE TABLE IF NOT EXISTS review (id TEXT PRIMARY KEY, item_id TEXT NOT NULL REFERENCES research_item(id), created_at TEXT NOT NULL, data TEXT NOT NULL)",
        "CREATE TABLE IF NOT EXISTS retrieval_run (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, data TEXT NOT NULL)",
        "CREATE TABLE IF NOT EXISTS ingestion_event (id TEXT PRIMARY KEY, item_id TEXT, created_at TEXT NOT NULL, data TEXT NOT NULL)",
    ]:
        conn.execute(sql)
    try:
        conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS research_search USING fts5(item_id UNINDEXED, content, tokenize='unicode61')")
    except sqlite3.OperationalError as exc:
        if str(exc) != 'no such module: fts5':
            raise  # Lock, capacity and corruption failures are not cache capability limits.
        # Deterministic substring search remains available, including Chinese.
    for source_id, name, url, docs, kind, capabilities, authentication, pagination, rate in DEFAULT_SOURCES:
        data = {"id": source_id, "name": name, "official_url": url, "documentation_url": docs, "type": kind,
            "capabilities": capabilities, "enabled": False, "credential_ref": None, "authentication": authentication,
            "pagination": pagination, "rate_limit_policy": rate, "license": "UNKNOWN", "config_version": 1,
            "allowed_download_domains": [], "status": "BLOCKED_NOT_IMPLEMENTED", "cost_observed": None,
            "documentation_verified": False, "identity_configured": False, "network_probe_passed": False,
            "business_acceptance_passed": False, "connector_implemented": False, "offline_contract_passed": False,
            "blocked_reason": "仅登记官方入口；当前版本未实现外部连接器，也未执行真实端点验证", "created_at": now()}
        conn.execute("INSERT OR IGNORE INTO source VALUES (?,?)", (source_id, json.dumps(data, ensure_ascii=False)))


def actor(request: Request) -> str:
    if getattr(request.state, "actor", None):
        return str(request.state.actor)
    user = getattr(request.state, "user", None)
    return user.get("id", user.get("role", "authenticated_user")) if isinstance(user, dict) else str(getattr(request.state, "role", "authenticated_user"))


def init_storage(var_dir):
    register_owner('manual_parse',_manual_publication_owner)
    register_owner('manual_translation',_manual_publication_owner)
    with database(var_dir, CATALOG) as conn:
        ensure_schema(conn, bootstrap=True)

def _manual_publication_owner(var_dir,record):
    table={'manual_parse':'research_version','manual_translation':'translation_job'}.get(record['owner_kind'])
    if not table:return 'UNKNOWN'
    path=Path(var_dir).resolve()/CATALOG
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as conn:
        row=conn.execute(f'SELECT data FROM {table} WHERE id=?',(record['owner_id'],)).fetchone()
    if not row:return 'ORPHAN'
    value=json.loads(row[0])
    if owner_reference(value).get('publication_id')!=record['id']:return 'ORPHAN'
    return 'COMMITTED'

register_owner('manual_parse', _manual_publication_owner)
register_owner('manual_translation', _manual_publication_owner)


def reference_envelope(value):
    return {key: value[key] for key in ('id', 'publication_ref', 'publication_intent') if key in value} | {'artifact_encoding': 'reference-v1'}


def verify_manual_publication(var_dir,value):
    pending_guard(value)
    if not value.get('publication_ref') and not ('content' in value or isinstance(value.get('segments'), list)):
        fail('ARTIFACT_REFERENCE_INTEGRITY', '资料缺少可核验内容或发布引用', 409)
    if value.get('artifact_encoding') == 'reference-v1' and not value.get('publication_ref'):
        fail('ARTIFACT_REFERENCE_INTEGRITY', '资料派生产物缺少发布引用', 409)
    if value.get('publication_ref'):
        manifest=verify_publication(var_dir,value['publication_ref'])
        published=json.loads((Path(var_dir)/manifest['path']).read_text())
        if value.get('artifact_encoding') == 'reference-v1':
            if set(value) - {'id','artifact_encoding','publication_ref','translations','publication_status'}:
                fail('ARTIFACT_REFERENCE_INTEGRITY','引用记录包含未授权内联内容',409)
            if published.get('id') != value.get('id'):
                fail('ARTIFACT_REFERENCE_INTEGRITY','资料派生产物身份不匹配',409)
            extras={k:v for k,v in value.items() if k in ('publication_ref','translations','publication_status')}
            value.clear();value.update(published);value.update(extras)
        elif published!={k:v for k,v in value.items() if k not in ('publication_ref','translations','publication_status')}:
            fail('ARTIFACT_REFERENCE_INTEGRITY','资料派生产物内容与已发布清单不一致',409)
    return value


def _catalog_root(conn):
    return Path(conn.execute('PRAGMA database_list').fetchone()[2]).parent


def _hydrate(conn, value):
    return verify_manual_publication(_catalog_root(conn), value)


def event(conn, item_id, kind, data):
    conn.execute("INSERT INTO ingestion_event VALUES (?,?,?,?)", (uid("evt"), item_id, now(), json.dumps({"kind": kind, **data}, ensure_ascii=False)))


def _get(conn, table: str, identifier: str) -> dict:
    if table not in {"research_item", "research_version", "source"}:
        raise ValueError("invalid table")
    row = conn.execute(f"SELECT data FROM {table} WHERE id=?", (identifier,)).fetchone()
    if not row:
        fail("NOT_FOUND", "资料对象不存在", 404)
    value = json.loads(row["data"])
    return _hydrate(conn, value) if table == "research_version" else value


def verify_asset(var_dir: Path, version: dict):
    """Readers verify published originals before they can become evidence."""
    verify_manual_publication(var_dir,version)
    if not version.get("sha256"):
        return
    base = var_dir.resolve()
    path = (base / version.get("path", "")).resolve()
    if not path.is_relative_to(base / "research_library") or not path.is_file():
        fail("ASSET_INTEGRITY", "原文文件缺失或路径异常，暂停派生处理", 409)
    if hashlib.sha256(path.read_bytes()).hexdigest() != version["sha256"] or hashlib.sha256(version.get("content", "").encode()).hexdigest() != version["sha256"]:
        fail("ASSET_INTEGRITY", "原文摘要不匹配，暂停派生处理", 409)


def normalize_identity(external_id: str | None, url: str) -> tuple[str, str | None]:
    text = (external_id or "").strip()
    candidate = unquote(text or url)
    doi = re.search(r"(?:https?://(?:dx\.)?doi\.org/|doi:\s*)?(10\.\d{4,9}/\S+)", re.sub(r"\s+", "", candidate), re.I)
    if doi:
        return "doi:" + doi.group(1).rstrip(".,").lower(), None
    arxiv = re.search(r"(?:arxiv:|arxiv\.org/(?:abs|pdf)/)?((?:\d{4}\.\d{4,5}|[a-z-]+/\d{7}))(v\d+)?(?:\.pdf)?$", candidate, re.I)
    if arxiv:
        return "arxiv:" + arxiv.group(1).lower(), arxiv.group(2) or None
    if re.fullmatch(r"github:\d+", text, flags=re.I):
        return text.lower(), None
    if text:
        return "external:" + text.casefold(), None
    return "url:" + url.rstrip("/").casefold(), None


def rights_for(license_text: str, supplied: dict | None = None) -> dict:
    rights = {key: "UNKNOWN" for key in RIGHTS}
    rights["save_metadata"] = "ALLOW"
    normalized = license_text.upper().replace(" ", "-")
    if normalized in {"CC0", "CC0-1.0", "CC-BY-4.0", "CC-BY-3.0", "MIT", "APACHE-2.0", "PUBLIC-DOMAIN", "SELF-AUTHORED"}:
        rights.update({key: "ALLOW" for key in RIGHTS})
    if supplied:
        if set(supplied) - set(RIGHTS) or any(value not in {"ALLOW", "DENY", "UNKNOWN"} for value in supplied.values()):
            fail("INVALID_RIGHTS", "许可动作必须为已登记动作及 ALLOW、DENY、UNKNOWN")
        rights.update(supplied)
    return rights


def _refresh_index(conn, item_id):
    item = _get(conn, "research_item", item_id)
    text = [item["title"], item.get("abstract", ""), item.get("external_id") or ""]
    # SQLite search cache stores bibliography only; derived text stays in artifacts.
    try:
        conn.execute("DELETE FROM research_search WHERE item_id=?", (item_id,))
        conn.execute("INSERT INTO research_search VALUES (?,?)", (item_id, "\n".join(text)))
    except sqlite3.OperationalError as exc:
        if str(exc) != 'no such table: research_search' or conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name='research_search'").fetchone():
            raise
        # Only an absent optional cache may degrade to the authoritative substring search.


class SourceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=150)
    official_url: str
    documentation_url: str | None = None
    type: Literal["paper", "index", "repository", "manual"] = "manual"
    capabilities: list[str] = Field(default_factory=lambda: ["manual_import"], max_length=10)
    credential_ref: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_./:-]{1,150}$")
    license: str = "UNKNOWN"
    allowed_download_domains: list[str] = Field(default_factory=list, max_length=20)


@router.get("/sources")
def sources(request: Request):
    with db(request, CATALOG) as conn:
        ensure_schema(conn)
        return {"items": [json.loads(row["data"]) for row in conn.execute("SELECT data FROM source ORDER BY id")]}


@router.post("/sources", status_code=201)
@coordinated_mutation
def create_source(body: SourceCreate, request: Request):
    url = safe_url(body.official_url)
    docs = safe_url(body.documentation_url) if body.documentation_url else None
    if any(cap not in {"manual_import", "search", "metadata", "asset_locations", "releases", "license"} for cap in body.capabilities):
        fail("UNKNOWN_CAPABILITY", "未登记的来源能力")
    value = {**body.model_dump(), "id": uid("src"), "official_url": url, "documentation_url": docs, "created_at": now(),
        "enabled": False, "status": "MANUAL_IMPORT_ONLY" if body.type == "manual" else "BLOCKED_NOT_IMPLEMENTED",
        "documentation_verified": False, "identity_configured": False, "network_probe_passed": False, "business_acceptance_passed": False,
        "connector_implemented": False, "offline_contract_passed": False, "cost_observed": None, "config_version": 1}
    with db(request, CATALOG) as conn:
        ensure_schema(conn)
        conn.execute("INSERT INTO source VALUES (?,?)", (value["id"], json.dumps(value, ensure_ascii=False)))
    return value


class ResearchImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=1000)
    kind: Literal["paper", "repository", "document", "dataset", "method"] = "paper"
    source_url: str
    external_id: str | None = Field(default=None, max_length=1000)
    abstract: str = Field(default="", max_length=100_000)
    license: str = Field(default="UNKNOWN", max_length=1000)
    authors: list[str] = Field(default_factory=list, max_length=100)
    topics: list[str] = Field(default_factory=list, max_length=30)
    year: int | None = Field(default=None, ge=1800, le=2100)


@router.post("/research-items/imports", status_code=201)
@coordinated_mutation
def import_item(body: ResearchImport, request: Request):
    source_url = safe_url(body.source_url)
    identity, version = normalize_identity(body.external_id, source_url)
    stamp = now()
    with db(request, CATALOG) as conn:
        ensure_schema(conn)
        existing = conn.execute("SELECT item_id FROM external_identifier WHERE identity=?", (identity,)).fetchone()
        duplicate = existing is not None
        if existing:
            item = _get(conn, "research_item", existing["item_id"])
            if item["kind"] != body.kind:
                fail("IDENTITY_CONFLICT", "同一外部标识对应不同资料类型，请人工核对", 409)
        else:
            item = {**body.model_dump(), "id": uid("ri"), "identity": identity, "source_url": source_url, "created_at": stamp,
                "metadata_status": "IMPORTED", "asset_status": "NOT_REQUESTED", "parse_status": "NOT_STARTED", "translation_status": "NOT_REQUESTED",
                "review_status": "UNREVIEWED", "evidence_level": "E0", "achieved_evidence_levels": ["E0"],
                "original_reproduction_status": "UNVERIFIED", "a_share_migration_status": "UNVERIFIED", "status": "DISCOVERED",
                "rights": rights_for(body.license), "similarity_suggestions": []}
            for row in conn.execute("SELECT id,title FROM research_item ORDER BY created_at DESC LIMIT 1000"):
                score = difflib.SequenceMatcher(None, body.title.casefold(), row["title"].casefold()).ratio()
                if score >= .82:
                    item["similarity_suggestions"].append({"item_id": row["id"], "similarity": round(score, 3), "status": "REVIEW_REQUIRED", "reason": "标题相似仅为线索，未自动合并"})
            conn.execute("INSERT INTO research_item VALUES (?,?,?,?,?,?)", (item["id"], identity, body.title, body.kind, stamp, json.dumps(item, ensure_ascii=False)))
            conn.execute("INSERT INTO external_identifier VALUES (?,?)", (identity, item["id"]))
        conflict = duplicate and (body.title.casefold() != item["title"].casefold()
            or bool(body.authors and item.get("authors") and body.authors != item["authors"])
            or bool(body.year and item.get("year") and body.year != item["year"])
            or bool(body.abstract and item.get("abstract") and body.abstract != item["abstract"]))
        source_record = {**body.model_dump(), "source_url": source_url, "identity": identity, "sha256": digest(body.model_dump()), "status": "CONFLICT_REVIEW" if conflict else "MATCHED", "actor": actor(request), "identity_rule_version": "conservative-identity-v2"}
        conn.execute("INSERT INTO source_record VALUES (?,?,?,?)", (uid("sr"), item["id"], stamp, json.dumps(source_record, ensure_ascii=False)))
        if version and not conn.execute("SELECT id FROM research_version WHERE item_id=? AND version=?", (item["id"], version)).fetchone():
            entry = {"id": uid("rv"), "item_id": item["id"], "version": version, "content": "", "source_url": source_url, "license": body.license,
                "rights": rights_for(body.license), "sha256": None, "asset_status": "NOT_REQUESTED", "parse_status": "NOT_STARTED", "created_at": stamp}
            conn.execute("INSERT INTO research_version VALUES (?,?,?,?,?)", (entry["id"], item["id"], version, stamp, json.dumps(entry, ensure_ascii=False)))
        event(conn, item["id"], "metadata_import", {"duplicate": duplicate, "conflict": conflict, "identity": identity})
        _refresh_index(conn, item["id"])
        return {**item, "duplicate": duplicate, "metadata_conflict": conflict}


class BatchResearchImport(BaseModel):
    model_config=ConfigDict(extra='forbid')
    items:list=Field(min_length=1,max_length=100)


@router.post('/research-items/batch-imports')
@coordinated_mutation
def batch_import_items(body:BatchResearchImport,request:Request):
    """Each metadata item has its own transaction and explicit disposition."""
    from .errors import error_response
    results=[];halted=False
    for index,raw in enumerate(body.items):
        if halted:
            results.append({'index':index,'status':'FAILED','imported':False,'error':{'code':'NOT_ATTEMPTED','message':'前项存储结果未确认，本项尚未执行'}})
            continue
        try:
            parsed=ResearchImport.model_validate(raw)
            item=import_item(parsed,request)
            status=('MANUAL_MERGE_REQUIRED' if item['metadata_conflict'] or (not item['duplicate'] and item.get('similarity_suggestions')) else
                    'DUPLICATE' if item['duplicate'] else 'LICENSE_RESTRICTED' if item.get('rights',{}).get('download')!='ALLOW' else 'SUCCESS')
            results.append({'index':index,'status':status,'item_id':item['id'],'imported':not item['duplicate'],
                            'message':{'SUCCESS':'元数据已导入','DUPLICATE':'已存在相同身份，未创建重复条目','MANUAL_MERGE_REQUIRED':'身份或相似标题待人工核对，未自动合并','LICENSE_RESTRICTED':'仅登记元数据；许可未知或受限，不能据此下载或解析'}[status]})
        except ValidationError:
            results.append({'index':index,'status':'FAILED','imported':False,'error':{'code':'VALIDATION_ERROR','message':'本项元数据字段格式不正确，请修正后单独提交'}})
        except HTTPException as exc:
            public=json.loads(error_response(request,exc.status_code,exc.detail,exc.headers).body)['error']
            results.append({'index':index,'status':'MANUAL_MERGE_REQUIRED' if public['code']=='IDENTITY_CONFLICT' else 'FAILED','imported':False,'error':public})
        except Exception:
            halted=True
            results.append({'index':index,'status':'FAILED','imported':None,'error':{'code':'OUTCOME_UNKNOWN','message':'本项结果尚未确认；前项结果已保留。请按原身份查询，禁止盲目重做整个批次'}})
    summary={name:sum(x['status']==name for x in results) for name in ('SUCCESS','DUPLICATE','MANUAL_MERGE_REQUIRED','LICENSE_RESTRICTED','FAILED')}
    return {'status':'PARTIAL' if any(summary[n] for n in ('MANUAL_MERGE_REQUIRED','LICENSE_RESTRICTED','FAILED')) else 'COMPLETED','items':results,'summary':summary}


def item_detail(conn, item_id: str) -> dict:
    from .library_translations import evidence_overlay,review_overlay
    item = _get(conn, "research_item", item_id)
    item['review_version']=current_version(conn,'review:'+item_id)
    versions = []
    for row in conn.execute("SELECT data FROM research_version WHERE item_id=? ORDER BY created_at", (item_id,)):
        version = _hydrate(conn, json.loads(row["data"]))
        version["translations"] = [_hydrate(conn, json.loads(t["data"])) for t in conn.execute("SELECT data FROM translation_job WHERE version_id=? ORDER BY created_at", (version["id"],))]
        versions.append(version)
    item.update({"versions": versions,
        "reviews": [review_overlay(conn,_catalog_root(conn),json.loads(row["data"])) for row in conn.execute("SELECT data FROM review WHERE item_id=? ORDER BY created_at", (item_id,))],
        "evidence": [evidence_overlay(conn,_catalog_root(conn),json.loads(row["data"])) for row in conn.execute("SELECT data FROM evidence WHERE item_id=? ORDER BY created_at", (item_id,))],
        "source_records": [json.loads(row["data"]) for row in conn.execute("SELECT data FROM source_record WHERE item_id=? ORDER BY created_at", (item_id,))],
        "events": [{**dict(row), "data": json.loads(row["data"])} for row in conn.execute("SELECT * FROM ingestion_event WHERE item_id=? ORDER BY created_at", (item_id,))]})
    return item


@router.get("/research-items")
def research_items(request: Request, q: str = Query(default="", max_length=300), kind: str | None = None, evidence_level: str | None = None, year: int | None = None, limit: int = Query(default=100, ge=1, le=500)):
    with db(request, CATALOG) as conn:
        ensure_schema(conn)
        result = []
        for row in conn.execute("SELECT data FROM research_item ORDER BY created_at DESC"):
            item = json.loads(row["data"])
            if kind and item["kind"] != kind or evidence_level and evidence_level not in item["achieved_evidence_levels"] or year and item.get("year") != year:
                continue
            # Metadata listings must not advertise inaccessible derived versions as healthy.
            for version_row in conn.execute('SELECT data FROM research_version WHERE item_id=?', (item['id'],)):
                version_value = json.loads(version_row['data'])
                verify_asset(Path(request.app.state.var_dir), version_value)
                for translated_row in conn.execute('SELECT data FROM translation_job WHERE version_id=?', (version_value['id'],)):
                    verify_manual_publication(request.app.state.var_dir, json.loads(translated_row['data']))
            if q:
                searchable = [item["title"], item.get("abstract", ""), item.get("external_id") or "", " ".join(item.get("topics", []))]
                matches = []
                for v in conn.execute("SELECT id,data FROM research_version WHERE item_id=?", (item["id"],)):
                    vd = json.loads(v["data"])
                    verify_asset(Path(request.app.state.var_dir),vd)
                    if vd.get("rights", {}).get("local_parse") == "ALLOW":
                        if q.casefold() in vd.get("content", "").casefold():
                            verify_asset(Path(request.app.state.var_dir), vd)
                            matches.append({"version_id": v["id"], "language": "original", "scope": "manual_text"})
                        searchable.append(vd.get("content", ""))
                    for t in conn.execute("SELECT data FROM translation_job WHERE version_id=?", (v["id"],)):
                        td = json.loads(t["data"])
                        verify_manual_publication(request.app.state.var_dir,td)
                        for segment in td.get("segments", []):
                            searchable.append(segment["translation"])
                            if q.casefold() in segment["translation"].casefold():
                                matches.append({"version_id": v["id"], "language": "zh", "anchor": segment["anchor"], "quality_status": td["status"]})
                if not any(q.casefold() in text.casefold() for text in searchable):
                    continue
                item["search_matches"] = matches or [{"language": "metadata", "scope": "bibliography"}]
            result.append(item)
            if len(result) >= limit:
                break
        return {"items": result, "search_mode": "literal_unicode_substring", "limit": limit}


@router.get("/research-items/{item_id}")
def get_item(item_id: str, request: Request):
    with db(request, CATALOG) as conn:
        ensure_schema(conn)
        result = item_detail(conn, item_id)
        for version in result["versions"]:
            verify_asset(Path(request.app.state.var_dir), version)
            version['publication_status']='PUBLISHED' if version.get('publication_ref') else 'LEGACY_DOMAIN_RECORD'
            for translation in version.get('translations',[]):
                verify_manual_publication(request.app.state.var_dir,translation)
                translation['publication_status']='PUBLISHED' if translation.get('publication_ref') else 'LEGACY_DOMAIN_RECORD'
        return result


class VersionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(min_length=1, max_length=100)
    content: str = Field(default="", max_length=2_000_000)
    content_type: Literal["text/plain", "application/pdf"] = "text/plain"
    license: str = Field(min_length=1, max_length=1000)
    rights: dict[str, str] | None = None
    rights_evidence: str | None = Field(default=None, max_length=2000)


def store_asset(var_dir: Path, content: str, sha: str) -> str:
    directory = var_dir / "research_library" / "objects" / sha[:2]
    directory.mkdir(parents=True, exist_ok=True)
    final = directory / f"{sha}.txt"
    if final.exists():
        if hashlib.sha256(final.read_bytes()).hexdigest() != sha:
            fail("ASSET_INTEGRITY", "已有原文摘要异常", 409)
    else:
        temporary = directory / f".{sha}.{uid('tmp')}"
        try:
            with temporary.open("wb") as stream:
                stream.write(content.encode("utf-8"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, final)
        finally:
            temporary.unlink(missing_ok=True)
    return final.relative_to(var_dir).as_posix()


@router.post("/research-items/{item_id}/versions", status_code=201)
@coordinated_mutation
def create_version(item_id: str, body: VersionCreate, request: Request):
    pdf = body.content_type == 'application/pdf'
    if (pdf and body.content) or (not pdf and not body.content.strip()):
        fail('INVALID_VERSION_CONTENT', 'PDF 声明不能伪填原文；文本版本必须提供非空原文')
    if pdf and body.license.strip().casefold() in {'', 'unknown', '未知', '待核实', '未授权'}:
        fail('PDF_SCOPE_REQUIRED', '请登记实际 PDF 许可名称与依据；未知许可不能保存原件', 409)
    if pdf and (not body.rights or any(body.rights.get(k) != 'DENY' for k in ('translate','third_party','redistribute'))
                or any(body.rights.get(k) != 'ALLOW' for k in ('save_metadata','download','local_parse'))):
        fail('PDF_SCOPE_REQUIRED', 'PDF 原件须明确允许本地保存及可读性解析；此入口不授权翻译、第三方处理或再分发', 409)
    sha = None if pdf else hashlib.sha256(body.content.encode("utf-8")).hexdigest()
    rights = rights_for(body.license, body.rights)
    if body.rights and not (body.rights_evidence or '').strip():
        fail("RIGHTS_EVIDENCE_REQUIRED", "手工覆盖许可动作必须说明依据和适用范围")
    if rights["download"] != "ALLOW":
        fail("BLOCKED_RIGHTS", "保存原文需要明确许可依据；未知或禁止许可只能保留书目元数据", 409)
    with db(request, CATALOG) as conn:
        ensure_schema(conn)
        item = _get(conn, "research_item", item_id)
        existing_row = conn.execute("SELECT data FROM research_version WHERE item_id=? AND version=?", (item_id, body.version)).fetchone()
        existing = _hydrate(conn, json.loads(existing_row["data"])) if existing_row else None
        if existing and existing.get('acquisition'):
            fail('IMMUTABLE_VERSION', '已登记远程版本不得替换为手工原文，请创建新版本', 409)
        if existing and existing.get('material_mode') == 'LOCAL_PDF_DECLARATION':
            if not pdf or any(existing.get(k) != v for k,v in {'license':body.license,'rights':rights,'rights_evidence':body.rights_evidence}.items()):
                fail('IMMUTABLE_VERSION', '已登记 PDF 声明不可修改或转为文本，请创建新版本', 409)
            return {**existing, 'duplicate': True}
        if existing and existing.get("sha256"):
            if existing["sha256"] != sha or existing["license"] != body.license or existing.get("rights") != rights:
                fail("IMMUTABLE_VERSION", "已保存版本不可覆盖，请创建新版本", 409)
            verify_asset(Path(request.app.state.var_dir), existing)
            return {**existing, "duplicate": True}
        if existing and conn.execute('SELECT 1 FROM document_asset WHERE version_id=? LIMIT 1',(existing['id'],)).fetchone():
            fail('IMMUTABLE_VERSION', '已有 PDF 原件的版本不可改写许可或填充文本，请创建新版本', 409)
        path = None if pdf else store_asset(Path(request.app.state.var_dir), body.content, sha)
        parse_allowed = rights["local_parse"] == "ALLOW"
        segments = [{"anchor": f"paragraph:{i+1}", "original": paragraph, "sha256": hashlib.sha256(paragraph.encode()).hexdigest(), "order": i} for i, paragraph in enumerate(body.content.split("\n\n")) if paragraph.strip()] if parse_allowed else []
        entry = {"id": existing["id"] if existing else uid("rv"), "item_id": item_id, "version": body.version, "content": body.content,
            "license": body.license, "rights": rights, "rights_evidence": body.rights_evidence or f"导入者声明许可：{body.license}；未经外部核验", "license_verified": False, "sha256": sha, "path": path, "created_at": now(),
            "source_url": item["source_url"], "asset_status": "MANUAL_TEXT_SAVED", "parse_status": "TEXT_SEGMENTED" if parse_allowed else "BLOCKED_RIGHTS", "segments": segments,
            "parser_version": "manual-text-paragraph-v1", "content_type": "text/plain", "size_bytes": len(body.content.encode("utf-8")),
            "provenance": "authorized_manual_submission", "source_identity_verified": False, "formula_review_status": "NOT_REVIEWED", "actor": actor(request)}
        if body.rights:
            # An explicit grant for one manually submitted text cannot authorize a different PDF.
            entry['permitted_asset_types'] = [body.content_type]
        if pdf:
            entry.update(material_mode='LOCAL_PDF_DECLARATION', content_type='application/pdf',
                         asset_status='NOT_REQUESTED', parse_status='NOT_STARTED', parser_version=None)
        publication=stage_json(request.app.state.var_dir,'manual_parse',entry['id'],uid('manual'),entry)
        entry['publication_ref']=publication
        if existing:
            conn.execute("UPDATE research_version SET data=? WHERE id=?", (json.dumps(reference_envelope(pending_value(entry)), ensure_ascii=False), entry["id"]))
        else:
            conn.execute("INSERT INTO research_version VALUES (?,?,?,?,?)", (entry["id"], item_id, body.version, entry["created_at"], json.dumps(reference_envelope(pending_value(entry)), ensure_ascii=False)))
        item["asset_status"], item["parse_status"] = entry['asset_status'], entry["parse_status"]
        conn.execute("UPDATE research_item SET data=? WHERE id=?", (json.dumps(item, ensure_ascii=False), item_id))
        event(conn, item_id, "version_added", {"version_id": entry["id"], "sha256": sha})
        _refresh_index(conn, item_id)
        bind_after_commit(request.app.state.var_dir,publication['publication_id'],CATALOG)
        return entry


class TranslationSegment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    anchor: str = Field(min_length=1, max_length=300)
    original: str = Field(min_length=1, max_length=100_000)
    translation: str = Field(min_length=1, max_length=100_000)


class TranslationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    segments: list[TranslationSegment] = Field(min_length=1, max_length=1000)
    terminology_version: str = Field(default="manual-v1", max_length=100)
    notes: str = Field(default="", max_length=5000)


def translation_quality(original: str, translated: str) -> list[dict]:
    issues = []
    # Mechanical checks are deliberately conservative; no result is auto-certified.
    numbers = lambda text: Counter(re.findall(r"[-+]?\d+(?:\.\d+)?%?", text.replace("％", "%")))
    if numbers(original) != numbers(translated):
        issues.append({"code": "NUMBER_MISMATCH", "severity": "BLOCKING", "message": "数字、比例或正负号发生变化"})
    formulas = re.findall(r"\$\$[\s\S]*?\$\$|(?<!\$)\$[^$]+\$(?!\$)|\\\[[\s\S]*?\\\]|\\\([\s\S]*?\\\)", original)
    if any(formula not in translated for formula in formulas):
        issues.append({"code": "FORMULA_MISMATCH", "severity": "BLOCKING", "message": "公式必须逐字保留"})
    source_negative = bool(re.search(r"\b(?:not|no|never|without|neither|cannot|insignificant)\b|不|无|未|没有", original, re.I))
    target_negative = bool(re.search(r"\b(?:not|no|never|without|neither|cannot)\b|不|无|未|没有", translated, re.I))
    if source_negative != target_negative:
        issues.append({"code": "NEGATION_REVIEW", "severity": "BLOCKING", "message": "否定语义可能遗漏或被添加，须人工复核"})
    pairs = [(r"\bbefore\s+(?:transaction\s+)?costs?\b", r"成本前|扣除.*成本前|未扣.*成本|before.*cost"), (r"\bafter\s+(?:transaction\s+)?costs?\b", r"成本后|扣除.*成本后|after.*cost"), (r"\bannual(?:ized|ly)?\b", r"年|annual"), (r"\bmonthly\b", r"月|monthly"), (r"\bonly\s+if\b", r"仅当|只有|only if")]
    for source, target in pairs:
        if re.search(source, original, re.I) and not re.search(target, translated, re.I):
            issues.append({"code": "SEMANTIC_QUALIFIER_REVIEW", "severity": "BLOCKING", "message": "成本、周期或前提限定可能缺失"})
    return issues


@router.post("/research-versions/{version_id}/translations", status_code=201)
@coordinated_mutation
def create_translation(version_id: str, body: TranslationCreate, request: Request):
    with db(request, CATALOG) as conn:
        ensure_schema(conn)
        version = _get(conn, "research_version", version_id)
        verify_asset(Path(request.app.state.var_dir), version)
        if not version.get("content"):
            fail("SOURCE_UNAVAILABLE", "缺少原文，不能保存译文", 409)
        if version.get("rights", {}).get("translate") != "ALLOW" or version.get("rights", {}).get("local_parse") != "ALLOW":
            fail("BLOCKED_RIGHTS", "尚无制作译文许可依据；请导入具有明确许可的新版本", 409)
        segments, seen = [], set()
        for segment in body.segments:
            if segment.anchor in seen:
                fail("DUPLICATE_ANCHOR", "同一译文任务不能重复原文锚点")
            seen.add(segment.anchor)
            source_segment = next((s for s in version.get("segments", []) if s["anchor"] == segment.anchor), None)
            if source_segment is None:
                fail("SOURCE_ANCHOR_MISMATCH", "原文锚点不属于固定资料版本")
            if source_segment["original"] != segment.original:
                fail("SOURCE_ANCHOR_MISMATCH", "原文锚点内容不匹配固定版本")
            if segment.original not in version["content"]:
                fail("SOURCE_ANCHOR_MISMATCH", "原文片段不属于固定资料版本")
            segments.append({**segment.model_dump(), "original_sha256": hashlib.sha256(segment.original.encode()).hexdigest(), "offset": version["content"].find(segment.original), "issues": translation_quality(segment.original, segment.translation)})
        status = "QA_FAILED" if any(s["issues"] for s in segments) else "NEEDS_REVIEW"
        translation = {"id": uid("tr"), "version_id": version_id, "source_sha256": version["sha256"], "segments": segments, "status": status,
            "created_at": now(), "provider": "manual", "model": None, "prompt_version": None, "terminology_version": body.terminology_version,
            "notes": body.notes, "actor": actor(request), "cost": "0", "cost_basis": "no_external_calls", "qa_version": "numeric-formula-negation-v1", "official_translation": False}
        publication=stage_json(request.app.state.var_dir,'manual_translation',translation['id'],uid('manual'),translation)
        translation['publication_ref']=publication
        conn.execute("INSERT INTO translation_job VALUES (?,?,?,?)", (translation["id"], version_id, translation["created_at"], json.dumps(reference_envelope(pending_value(translation)), ensure_ascii=False)))
        item = _get(conn, "research_item", version["item_id"])
        item["translation_status"] = status
        conn.execute("UPDATE research_item SET data=? WHERE id=?", (json.dumps(item, ensure_ascii=False), item["id"]))
        event(conn, item["id"], "manual_translation_added", {"translation_id": translation["id"], "status": status})
        _refresh_index(conn, item["id"])
        bind_after_commit(request.app.state.var_dir,publication['publication_id'],CATALOG)
        return translation


class EvidenceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parse_id: str | None = None
    translation_edition_id: str | None = None
    translation_segment_id: str | None = None
    translated_quote: str | None = Field(default=None,max_length=50000)
    version_id: str
    anchor: str = Field(min_length=1, max_length=300)
    quote: str = Field(min_length=1, max_length=50_000)
    claim: str = Field(min_length=1, max_length=5000)
    claim_type: Literal["AUTHOR_CLAIM", "REVIEWER_INFERENCE", "LIMITATION", "COUNTEREVIDENCE"] = "AUTHOR_CLAIM"
    limitations: str = Field(default="", max_length=5000)


@router.post("/research-items/{item_id}/evidence", status_code=201)
@coordinated_mutation
def create_evidence(item_id: str, body: EvidenceCreate, request: Request):
    with db(request, CATALOG) as conn:
        ensure_schema(conn)
        item = _get(conn, "research_item", item_id)
        version = _get(conn, "research_version", body.version_id)
        verify_asset(Path(request.app.state.var_dir), version)
        parse_binding = {}
        if body.parse_id:
            from . import document_jobs as documents
            parsed = documents.published(request.app.state.var_dir, 'document_parse', body.parse_id)
            if parsed['version_id'] != version['id']:
                fail('SOURCE_ANCHOR_MISMATCH', '解析结果不属于固定资料版本', 409)
            task = documents.read_catalog(request.app.state.var_dir, 'document_task', parsed['task_id'])
            documents.source_bytes(request.app.state.var_dir, task['source'])
            documents.require_rights(version, 'local_parse')
            if task['source']['sha256'] != parsed['source_sha256']:
                fail('SOURCE_ANCHOR_MISMATCH', '解析原件摘要不匹配', 409)
            version = {**version, 'segments': parsed['segments'], 'sha256': parsed['source_sha256'],
                       'content': '\n\n'.join(s['original'] for s in parsed['segments'])}
            parse_binding = {'parse_id': parsed['id'], 'parse_result_sha256': parsed['result_sha256'],
                             'source_asset_id': task['source'].get('id'), 'offset_basis': 'PARSED_TEXT'}
        source_segment = next((segment for segment in version.get("segments", []) if segment["anchor"] == body.anchor), None)
        if version["item_id"] != item_id or source_segment is None or body.quote not in source_segment["original"]:
            fail("INVALID_EVIDENCE", "引文不属于当前条目的固定版本")
        value = {**body.model_dump(), **parse_binding, "id": uid("ev"), "item_id": item_id, "source_sha256": version["sha256"], "offset": version["content"].find(body.quote), "created_at": now(), "review_status": "UNREVIEWED", "actor": actor(request)}
        if any((body.translation_edition_id,body.translation_segment_id,body.translated_quote)):
            if not all((body.translation_edition_id,body.translation_segment_id,body.translated_quote)):
                fail('TRANSLATION_EVIDENCE_MISMATCH','译文引用须同时指定版次、段落与译文引文',422)
            from .library_translations import evidence_binding
            value['translation_snapshot']=evidence_binding(conn,request.app.state.var_dir,value,require_eligible=True)
        conn.execute("INSERT INTO evidence VALUES (?,?,?,?,?)", (value["id"], item_id, body.version_id, value["created_at"], json.dumps(value, ensure_ascii=False)))
        event(conn, item_id, "evidence_created", {"evidence_id": value["id"]})
        return value


class ReviewCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: str
    evidence: list[str] | str = Field(default_factory=list)
    notes: str = Field(default="", max_length=10_000)
    scores: dict[str, float | None] = Field(default_factory=dict)
    score_evidence: dict[str, str] = Field(default_factory=dict)
    score_missing_reasons: dict[str, str] = Field(default_factory=dict)
    gates: dict[str, bool | None] = Field(default_factory=dict)
    expected_version:int|None=Field(default=None,ge=0,strict=True)

    @field_validator('scores', mode='before')
    @classmethod
    def strict_scores(cls, values):
        if isinstance(values, dict):
            for value in values.values():
                if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
                    raise ValueError('scores require finite numbers, not booleans or strings')
        return values

    @field_validator("decision")
    @classmethod
    def valid_decision(cls, value):
        value = value.upper()
        if value not in {"ACCEPT", "REJECT", "NEEDS_EVIDENCE"}:
            raise ValueError("decision 必须为 ACCEPT、REJECT 或 NEEDS_EVIDENCE")
        return value


def score_review(scores: dict, score_evidence: dict, gates: dict, missing_reasons: dict | None = None) -> dict:
    if (set(scores) | set(score_evidence) | set(missing_reasons or {})) - set(WEIGHTS):
        fail("INVALID_SCORE_DIMENSION", "评分维度必须采用固定 v1.2 版本")
    normalized = {key: scores.get(key) for key in WEIGHTS}
    for key, value in normalized.items():
        if value is not None and (type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 5):
            fail("INVALID_SCORE", "分项分数必须为 0—5 或 null")
        if value is not None and (not isinstance(score_evidence.get(key), str) or not score_evidence[key].strip()):
            fail("SCORE_EVIDENCE_REQUIRED", "每个已知评分必须有证据说明")
    if missing_reasons is not None:
        for key, value in normalized.items():
            if value is None and (not isinstance(missing_reasons.get(key), str) or not missing_reasons[key].strip()):
                fail('SCORE_MISSING_REASON_REQUIRED', '每个未知评分须登记实际缺失原因：' + key)
    lower = sum(WEIGHTS[key] * value / 5 for key, value in normalized.items() if value is not None)
    unknown = sum(WEIGHTS[key] for key, value in normalized.items() if value is None)
    required_gates = {"identity", "rights", "data", "isolation", "evaluation"}
    passed = all(gates.get(key) is True for key in required_gates)
    classification = "SHORTLIST_ELIGIBLE_DRAFT" if unknown == 0 and passed and lower >= 75 else "NEEDS_EVIDENCE" if unknown else "OBSERVE" if lower >= 60 else "DEFER"
    if not passed:
        classification = "BLOCKED_GATES"
    return {"version": "research_priority_v1.2", "scores": normalized, "missing_reasons": {k:missing_reasons[k] for k,v in normalized.items() if v is None} if missing_reasons is not None else {}, "missing_reason_status": "RECORDED" if missing_reasons is not None else "LEGACY_UNRECORDED", "weights": WEIGHTS, "p_min": lower, "p_max": lower + unknown, "coverage": (100-unknown)/100, "classification": classification, "hard_gates_passed": passed, "automatic_adoption": False}


@router.post("/research-items/{item_id}/reviews", status_code=201)
@coordinated_mutation
def create_review(item_id: str, body: ReviewCreate, request: Request):
    scoring = score_review(body.scores, body.score_evidence, body.gates, body.score_missing_reasons)
    with db(request, CATALOG) as conn:
        ensure_schema(conn)
        item = _get(conn, "research_item", item_id)
        version=require_version(conn,'review:'+item_id,request,body.expected_version,
                                {'status':item['status'],'review_status':item['review_status']},
                                {'status':'REJECTED' if body.decision=='REJECT' else 'UNDER_REVIEW','review_status':'REVIEWED'},'research_review',
                                allow_initial=not any(json.loads(r['data']).get('kind')!='COMPARABILITY_REVIEW' for r in conn.execute('SELECT data FROM review WHERE item_id=?',(item_id,))))
        evidence_ids = body.evidence if isinstance(body.evidence, list) else []
        for evidence_id in evidence_ids:
            if not conn.execute("SELECT id FROM evidence WHERE id=? AND item_id=?", (evidence_id, item_id)).fetchone():
                fail("INVALID_EVIDENCE", "评审引用的证据卡不存在或属于其他条目")
        from .library_translations import evidence_binding
        translation_snapshots=[]
        for evidence_id in evidence_ids:
            e=json.loads(conn.execute('SELECT data FROM evidence WHERE id=?',(evidence_id,)).fetchone()['data'])
            binding=evidence_binding(conn,request.app.state.var_dir,e,require_eligible=True)
            if binding:translation_snapshots.append({'evidence_id':evidence_id,'snapshot':binding})
        review = {**body.model_dump(exclude={'expected_version'}), "translation_snapshots":translation_snapshots, "id": uid("rev"), "item_id": item_id, "created_at": now(), "actor": actor(request), "scoring": scoring,
            "status": "REVIEWED" if body.decision == "REJECT" or evidence_ids else "NEEDS_EVIDENCE", "evidence_level": item["evidence_level"],
            "adoption_approved": False, "independent_review": "NOT_VERIFIED"}
        conn.execute("INSERT INTO review VALUES (?,?,?,?)", (review["id"], item_id, review["created_at"], json.dumps(review, ensure_ascii=False)))
        item["review_status"] = review["status"]
        item["status"] = "REJECTED" if body.decision == "REJECT" else "UNDER_REVIEW"
        conn.execute("UPDATE research_item SET data=? WHERE id=?", (json.dumps(item, ensure_ascii=False), item_id))
        review['version']=advance_version(conn,'review:'+item_id,version)
        conn.execute('UPDATE review SET data=? WHERE id=?',(json.dumps(review,ensure_ascii=False),review['id']))
        event(conn, item_id, "review_added", {"review_id": review["id"], "decision": body.decision})
        return review


class RetrievalCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_ids: list[Literal["arxiv","openalex","crossref","github","semantic_scholar","openreview"]] = Field(min_length=1, max_length=10)
    query: str = Field(min_length=1, max_length=500)
    max_requests: int = Field(default=1, ge=1, le=10)
    max_items: int = Field(default=20, ge=1, le=50)


@router.post("/retrieval-runs", status_code=202)
@coordinated_mutation
def create_retrieval(body: RetrievalCreate, request: Request):
    from .library_retrieval import create_retrieval as create
    return create(body, request)


@router.get("/retrieval-runs")
def retrieval_runs(request: Request):
    from .library_retrieval import list_retrieval
    return list_retrieval(request)


class DownloadSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid")


@router.post("/research-versions/{version_id}/downloads", status_code=202)
@coordinated_mutation
def download_version(version_id: str, request: Request, body: DownloadSubmission | None = None):
    from .library_acquisition import enqueue_download
    return enqueue_download(version_id, request)
