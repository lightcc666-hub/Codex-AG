"""Bounded public literature adapters and a rights-gated PDF fetcher.

No network call is made until the administrator explicitly enables remote access.
External metadata is untrusted data, never executable instructions.
"""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import math
import os
import random
import re
import socket
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Callable, Literal
from urllib.parse import parse_qs, quote, urljoin, urlsplit, urlunsplit

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .core import database, db, digest, now, uid

router = APIRouter()
VERSION = 'bounded-public-literature-v1'
SOURCES = ('arxiv', 'crossref', 'openalex', 'semantic_scholar', 'github', 'openreview')
ENDPOINTS = {
    'arxiv': 'https://export.arxiv.org/api/query',
    'crossref': 'https://api.crossref.org/works',
    'openalex': 'https://api.openalex.org/works',
    'semantic_scholar': 'https://api.semanticscholar.org/graph/v1/paper/search',
    'github': 'https://api.github.com/search/repositories',
    'openreview': 'https://api2.openreview.net/notes/search',
}
ASSET_HOSTS = {
    'arxiv': frozenset({'arxiv.org', 'export.arxiv.org'}),
    'crossref': frozenset({'api.crossref.org'}),  # Publisher hosts require a future reviewed allowlist revision.
    'openalex': frozenset({'openalex.org', 'api.openalex.org'}),
    'semantic_scholar': frozenset({'www.semanticscholar.org', 'pdfs.semanticscholar.org'}),
    'github': frozenset({'raw.githubusercontent.com', 'github.com'}),
    'openreview': frozenset({'openreview.net', 'api2.openreview.net'}),
}
Source = Literal['arxiv', 'crossref', 'openalex', 'semantic_scholar', 'github', 'openreview']


class ConnectorError(Exception):
    def __init__(self, code, message, *, status='FAILED', retry_after=None):
        super().__init__(message)
        self.code, self.message, self.status, self.retry_after = code, message, status, retry_after


class SearchInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    source: Source
    query: str = Field(min_length=1, max_length=500)
    max_results: int = Field(default=20, ge=1, le=50, strict=True)
    cursor: str | None = Field(default=None, max_length=12000)
    max_requests: int = Field(default=3, ge=1, le=10, strict=True)
    max_attempts: int = Field(default=3, ge=1, le=3, strict=True)
    max_seconds: int = Field(default=20, ge=1, le=60, strict=True)

    @field_validator('query')
    @classmethod
    def validate_query(cls, value):
        if any(ord(c) < 32 for c in value):
            raise ValueError('查询不可包含控制字符')
        return value


class DownloadInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    source: Source
    url: str = Field(min_length=1, max_length=4000)
    source_record_id: str = Field(min_length=1, max_length=200)
    asset_kind: Literal['PDF', 'MARKDOWN'] = 'PDF'
    file_version: str = Field(default='unversioned-source', min_length=1, max_length=200)
    license_url: str | None = Field(default=None, max_length=4000)
    license: str = Field(min_length=1, max_length=2000)
    rights: dict[str, Literal['ALLOW', 'DENY', 'UNKNOWN']]
    rights_basis: str = Field(min_length=1, max_length=4000)
    max_bytes: int = Field(default=10 * 1024 * 1024, ge=12, le=32 * 1024 * 1024, strict=True)
    max_requests: int = Field(default=5, ge=1, le=10, strict=True)
    max_seconds: int = Field(default=30, ge=1, le=60, strict=True)


@dataclass
class ConnectorConfig:
    remote_enabled: bool = False
    keys: dict[str, str] = field(default_factory=dict, repr=False)
    contact_email: str | None = field(default=None, repr=False)
    min_intervals: dict[str, float] = field(default_factory=lambda: {'arxiv': 3.0, 'semantic_scholar': 1.0})
    metadata_only: bool = False

    def require_download_enabled(self):
        if not self.remote_enabled:
            raise ConnectorError('REMOTE_DISABLED', '远程资料连接默认关闭', status='BLOCKED_CONFIG')
        if self.metadata_only:
            raise ConnectorError('METADATA_ONLY', '当前仅允许元数据检索；原件下载关闭', status='BLOCKED_CONFIG')

    @classmethod
    def from_env(cls):
        names = {'openalex': 'ASHARE_OPENALEX_API_KEY', 'semantic_scholar': 'ASHARE_SEMANTIC_SCHOLAR_API_KEY',
                 'github': 'ASHARE_GITHUB_TOKEN', 'openreview': 'ASHARE_OPENREVIEW_TOKEN'}
        return cls(remote_enabled=os.getenv('ASHARE_CONNECTORS_REMOTE_ENABLED', '').casefold() in {'1', 'true'},
                   metadata_only=os.getenv('ASHARE_CONNECTORS_METADATA_ONLY', 'false').strip().casefold() not in {'false', '0'},
                   keys={source: os.environ[name] for source, name in names.items() if os.getenv(name)},
                   contact_email=os.getenv('ASHARE_CONNECTORS_CONTACT_EMAIL') or None)


def resolve_public_ips(host: str) -> list[str]:
    try:
        values = [row[4][0] for row in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]
    except OSError:
        raise ConnectorError('DNS_FAILURE', '来源域名解析失败，未发出请求') from None
    return list(dict.fromkeys(values))


def validate_destination(url: str, allowed_hosts, resolver=resolve_public_ips):
    """Validate every address, then return a pinned address to prevent DNS rebinding."""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError:
        raise ConnectorError('UNSAFE_URL', '网址格式无效') from None
    if (parts.scheme != 'https' or not host or host not in allowed_hosts or parts.username or parts.password
            or port not in (None, 443) or parts.fragment or re.search(r'[\x00-\x20\\]', url)):
        raise ConnectorError('UNSAFE_URL', '仅允许已登记来源的无凭证 HTTPS 地址')
    try:
        addresses = list(resolver(host))
        valid = [ipaddress.ip_address(address) for address in addresses]
    except ConnectorError:
        raise
    except Exception:
        raise ConnectorError('DNS_FAILURE', '来源域名解析结果无效') from None
    if not valid or any(not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local or ip.is_unspecified for ip in valid):
        raise ConnectorError('UNSAFE_ADDRESS', '域名包含非公网地址，已阻断请求')
    return host, str(sorted(valid, key=lambda value: value.version)[0])


class Budget:
    def __init__(self, requests, seconds, *, clock=time.monotonic, cancelled=None):
        self.limit, self.seconds, self.clock = requests, seconds, clock
        self.started, self.used, self.bytes = clock(), 0, 0
        self.cancelled = cancelled or (lambda: False)

    def check(self):
        if self.cancelled():
            raise ConnectorError('CANCELLED', '检索已在安全点取消', status='CANCELLED')
        if self.clock() - self.started >= self.seconds:
            raise ConnectorError('TIME_BUDGET_EXHAUSTED', '任务运行时长预算已耗尽', status='PAUSED_BUDGET')

    def reserve(self):
        self.check()
        if self.used >= self.limit:
            raise ConnectorError('REQUEST_BUDGET_EXHAUSTED', '请求预算已耗尽，保留续跑游标', status='PAUSED_BUDGET')
        self.used += 1

    def wait(self, duration, sleep):
        self.check()
        if duration > self.seconds - (self.clock() - self.started):
            raise ConnectorError('RETRY_AFTER_BUDGET', '服务端退避超过剩余时间预算，等待显式续跑', status='RATE_LIMITED', retry_after=duration)
        # Cancellation is checked at least every half second during backoff.
        left = max(0.0, duration)
        while left:
            self.check()
            step = min(left, .5)
            sleep(step)
            left -= step
        self.check()


def _retry_after(headers):
    value = headers.get('retry-after')
    if value:
        try:
            duration = float(value)
            return max(0.0, duration) if math.isfinite(duration) else None
        except ValueError:
            try:
                return max(0.0, (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds())
            except (TypeError, ValueError, OverflowError):
                pass
    reset = headers.get('x-ratelimit-reset')
    if reset:
        try:
            duration = float(reset) - time.time()
            return max(0.0, duration) if math.isfinite(duration) else None
        except ValueError:
            pass
    return None


class SafeHTTP:
    def __init__(self, *, transport=None, resolver=resolve_public_ips, sleep=time.sleep, clock=time.monotonic):
        self.transport, self.resolver, self.sleep, self.clock = transport, resolver, sleep, clock
        self.evidence = []
        self.last_request = None

    def get(self, url, *, allowed_hosts, headers, budget, attempts=3, max_bytes=2*1024*1024, interval=0):
        current, redirects = url, 0
        origin_host = urlsplit(url).hostname
        # Preserve managed proxy/CA policy for actual transport. Fixtures disable
        # environment routing so a proxy cannot bypass the injected mock.
        # No connection reuse across pinned hosts/SNI names.
        with httpx.Client(transport=self.transport, trust_env=self.transport is None, follow_redirects=False,
                          limits=httpx.Limits(max_connections=1, max_keepalive_connections=0)) as client:
            for attempt in range(attempts):
                while True:
                    budget.check()
                    host, address = validate_destination(current, allowed_hosts, self.resolver)
                    if self.last_request is not None and interval:
                        budget.wait(max(0, interval-(self.clock()-self.last_request)), self.sleep)
                    budget.reserve()
                    timeout = max(.1, min(10.0, budget.seconds-(self.clock()-budget.started)))
                    target = httpx.URL(current).copy_with(host=address)
                    public_headers = httpx.Headers(headers)
                    public_headers.update({'User-Agent': 'AShareResearch/1.0 (bounded metadata client)', 'Accept-Encoding': 'identity',
                                           'Connection': 'close', 'Host': host})
                    if host != origin_host:
                        public_headers.pop('Authorization', None)
                        public_headers.pop('x-api-key', None)
                    # The pinned IP is the transport origin. A cookie jar keyed
                    # by that IP would otherwise leak cookies between logical
                    # hosts sharing a CDN address. This client is stateless.
                    client.cookies.clear()
                    public_headers = {key: value for key, value in public_headers.items() if key.casefold() != 'cookie'}
                    # httpcore honors sni_hostname for TLS hostname verification. The
                    # socket connects to the checked IP, never resolves the hostname again.
                    request = client.build_request('GET', target, headers=public_headers, timeout=timeout)
                    request.extensions['sni_hostname'] = host
                    self.last_request = self.clock()
                    try:
                        response = client.send(request, stream=True)
                    except httpx.HTTPError:
                        self.evidence.append({'host': host, 'path': urlsplit(current).path, 'status_code': None, 'error': 'NETWORK_ERROR'})
                        if attempt + 1 >= attempts:
                            raise ConnectorError('NETWORK_ERROR', '来源网络请求失败；未暴露请求凭证') from None
                        budget.wait(min(4.0, 2**attempt) + random.random()*.1, self.sleep)
                        break
                    try:
                        status = response.status_code
                        observed = {key: response.headers[key] for key in ('retry-after', 'x-ratelimit-limit', 'x-ratelimit-remaining', 'x-ratelimit-reset') if key in response.headers}
                        self.evidence.append({'host': host, 'path': urlsplit(current).path, 'status_code': status, 'rate_limit_observed': observed})
                        if status in (301, 302, 303, 307, 308):
                            redirects += 1
                            if redirects > 4 or not response.headers.get('location'):
                                raise ConnectorError('REDIRECT_LIMIT', '重定向次数超限或目标缺失')
                            next_url = urljoin(current, response.headers['location'])
                            validate_destination(next_url, allowed_hosts, self.resolver)
                            current = next_url
                            continue
                        rate_limited = status == 429 or (status == 403 and (response.headers.get('x-ratelimit-remaining') == '0' or 'retry-after' in response.headers))
                        if rate_limited or status in (500, 502, 503, 504):
                            delay = _retry_after(response.headers)
                            if attempt + 1 >= attempts:
                                raise ConnectorError('RATE_LIMITED' if rate_limited else 'UPSTREAM_UNAVAILABLE', '来源限流或暂时不可用，已停止重试', status='RATE_LIMITED' if rate_limited else 'FAILED', retry_after=delay)
                            budget.wait(delay if delay is not None else min(4.0, 2**attempt) + random.random()*.1, self.sleep)
                            break
                        if status in (401, 403):
                            raise ConnectorError('BLOCKED_CREDENTIAL', '来源认证或权限不足，请检查相应凭证配置', status='BLOCKED_CREDENTIAL')
                        if status != 200:
                            raise ConnectorError('UPSTREAM_HTTP_ERROR', f'来源返回 HTTP {status}，未推进游标')
                        if response.headers.get('content-encoding', 'identity').strip().casefold() != 'identity':
                            raise ConnectorError('UNSAFE_ENCODING', '来源无视 identity 编码请求，已阻断自动解压')
                        announced = response.headers.get('content-length')
                        if announced:
                            try:
                                if int(announced) < 0 or int(announced) > max_bytes:
                                    raise ConnectorError('BYTE_LIMIT', '响应长度超过登记字节预算')
                            except ValueError:
                                raise ConnectorError('INVALID_LENGTH', '来源长度字段无效') from None
                        data = bytearray()
                        try:
                            for chunk in response.iter_bytes():
                                budget.check()
                                if len(data) + len(chunk) > max_bytes:
                                    raise ConnectorError('BYTE_LIMIT', '响应流超过登记字节预算')
                                data.extend(chunk)
                        except httpx.HTTPError:
                            raise ConnectorError('NETWORK_STREAM_ERROR', '来源响应流中断，未发布不完整内容') from None
                        budget.bytes += len(data)
                        if announced and response.headers.get('content-encoding', 'identity') == 'identity' and len(data) != int(announced):
                            raise ConnectorError('LENGTH_MISMATCH', '响应长度与声明不一致')
                        self.evidence[-1]['response_sha256'] = hashlib.sha256(data).hexdigest()
                        self.evidence[-1]['response_bytes'] = len(data)
                        return bytes(data), dict(response.headers), current
                    finally:
                        response.close()
        raise ConnectorError('UPSTREAM_UNAVAILABLE', '请求尝试次数已耗尽')

    def post_json(self, url, *, allowed_hosts, headers, json_body, budget, max_bytes=1024*1024):
        """One bounded POST, without retries or redirects (potentially billable).

        TLS uses the original hostname while the socket connects to the validated
        public IP. A timeout is ambiguous and must not silently resubmit work.
        """
        budget.check()
        host, address = validate_destination(url, allowed_hosts, self.resolver)
        budget.reserve()
        safe_headers = httpx.Headers(headers)
        safe_headers.update({'Host':host, 'Accept-Encoding':'identity', 'Connection':'close', 'Content-Type':'application/json'})
        safe_headers.pop('Cookie', None)
        timeout = max(.1, min(10.0, budget.seconds-(self.clock()-budget.started)))
        target = httpx.URL(url).copy_with(host=address)
        with httpx.Client(transport=self.transport,trust_env=self.transport is None,follow_redirects=False,
                          limits=httpx.Limits(max_connections=1,max_keepalive_connections=0)) as client:
            try:
                request = client.build_request('POST',target,headers=safe_headers,json=json_body,timeout=timeout)
                request.extensions['sni_hostname'] = host
                response = client.send(request,stream=True)
            except httpx.TimeoutException:
                raise ConnectorError('NETWORK_TIMEOUT','外部处理请求超时，结果状态不确定；不会自动重复提交') from None
            except httpx.HTTPError:
                raise ConnectorError('NETWORK_ERROR','外部处理请求状态不确定；不会自动重复提交') from None
            except (TypeError, ValueError):
                raise ConnectorError('INVALID_REQUEST','外部处理请求无法编码为有效 JSON') from None
            try:
                status = response.status_code
                self.evidence.append({'method':'POST','host':host,'path':urlsplit(url).path,'status_code':status})
                if 300 <= status < 400:
                    raise ConnectorError('REDIRECT_BLOCKED','外部处理 POST 不允许重定向，未向其他目标传递内容')
                if status == 429:
                    raise ConnectorError('RATE_LIMITED','外部处理来源限流；不会自动重复提交',status='RATE_LIMITED',retry_after=_retry_after(response.headers))
                if status in (401,403):
                    raise ConnectorError('BLOCKED_CREDENTIAL','外部处理凭证或权限不足',status='BLOCKED_CREDENTIAL')
                if status != 200:
                    raise ConnectorError('UPSTREAM_HTTP_ERROR',f'外部处理返回 HTTP {status}，未自动重试')
                if response.headers.get('content-encoding','identity').strip().casefold() != 'identity':
                    raise ConnectorError('UNSAFE_ENCODING','外部响应编码被阻断，禁止无界解压')
                announced = response.headers.get('content-length')
                if announced:
                    try:
                        if int(announced)<0 or int(announced)>max_bytes:
                            raise ConnectorError('BYTE_LIMIT','外部处理响应超出字节预算')
                    except ValueError:
                        raise ConnectorError('INVALID_LENGTH','外部响应长度字段无效') from None
                data = bytearray()
                try:
                    for chunk in response.iter_bytes():
                        budget.check()
                        if len(data)+len(chunk)>max_bytes:
                            raise ConnectorError('BYTE_LIMIT','外部处理响应流超出字节预算')
                        data.extend(chunk)
                except httpx.TimeoutException:
                    raise ConnectorError('NETWORK_TIMEOUT','外部处理响应超时，结果状态不确定；不会自动重试') from None
                except httpx.HTTPError:
                    raise ConnectorError('NETWORK_STREAM_ERROR','外部处理响应中断；结果状态不确定且不会自动重试') from None
                if announced and len(data)!=int(announced):
                    raise ConnectorError('LENGTH_MISMATCH','外部处理响应长度与声明不一致')
                budget.bytes += len(data)
                self.evidence[-1].update(response_sha256=hashlib.sha256(data).hexdigest(),response_bytes=len(data))
                return bytes(data),dict(response.headers),url
            finally:
                response.close()


def _cursor(source, query, state):
    raw = json.dumps({'v': 1, 'source': source, 'query_hash': digest(query), **state}, separators=(',', ':')).encode()
    return base64.urlsafe_b64encode(raw).decode()


def _read_cursor(source, query, value):
    if not value:
        return {'offset': 0, 'token': None, 'page': 1, 'page_size': None}
    try:
        parsed = json.loads(base64.b64decode(value, altchars=b'-_', validate=True))
        if (not isinstance(parsed, dict) or not {'offset', 'page', 'token', 'page_size'} <= parsed.keys()
                or parsed.get('v') != 1 or parsed.get('source') != source or parsed.get('query_hash') != digest(query)
                or type(parsed.get('offset')) is not int or not 0 <= parsed['offset'] <= 1000000
                or type(parsed.get('page')) is not int or not 1 <= parsed['page'] <= 10001
                or (parsed.get('page_size') is not None and (type(parsed['page_size']) is not int or not 1 <= parsed['page_size'] <= 50))
                or (parsed.get('token') is not None and (not isinstance(parsed['token'], str) or len(parsed['token']) > 8000))):
            raise ValueError()
    except (ValueError, TypeError, UnicodeError):
        raise ConnectorError('INVALID_CURSOR', '游标格式无效或属于另一来源/查询') from None
    return {key: parsed[key] for key in ('offset', 'token', 'page', 'page_size')}


def _text(value, *, required=False, limit=20000):
    if not isinstance(value, str) or not value.strip():
        if required:
            raise ConnectorError('SCHEMA_CHANGED', '来源必需文本字段缺失或类型变化', status='SCHEMA_CHANGED')
        return None
    return ' '.join(value.split())[:limit]


def _list(value):
    if not isinstance(value, list):
        raise ConnectorError('SCHEMA_CHANGED', '来源列表字段缺失或类型变化', status='SCHEMA_CHANGED')
    return value


def _number(value, *, optional=False):
    if optional and value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ConnectorError('SCHEMA_CHANGED', '来源计数字段缺失或类型变化', status='SCHEMA_CHANGED')
    return value


def _doi(value):
    value = _text(value)
    return re.sub(r'^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)', '', value, flags=re.I).lower() if value else None


def _record(source, raw, external_id, title, *, url, abstract=None, authors=None, published=None, identifiers=None, license=None, assets=None, version=None):
    return {'source': source, 'external_id': external_id, 'title': _text(title, required=True, limit=2000),
            'kind': 'repository' if source == 'github' else 'paper', 'source_url': url,
            'abstract': _text(abstract), 'authors': authors or [], 'published_at': published,
            'identifiers': {k: v for k, v in (identifiers or {}).items() if v}, 'version': version,
            'license': license or 'UNKNOWN', 'rights': {'save_metadata': 'ALLOW', 'download': 'UNKNOWN', 'local_parse': 'UNKNOWN', 'third_party': 'UNKNOWN', 'translate': 'UNKNOWN', 'redistribute': 'UNKNOWN'},
            'assets': assets or [], 'source_record': {'source': source, 'external_id': external_id, 'raw_sha256': digest(raw), 'adapter_version': VERSION},
            'stage': 'STAGED_METADATA', 'evidence_level': 'E0', 'adopted': False}


class LiteratureProvider:
    """Public search only; provider credentials cannot change the destination host."""
    def __init__(self, source, config=None):
        if source not in SOURCES:
            raise ConnectorError('UNKNOWN_SOURCE', '未登记的资料来源')
        self.source, self.config = source, config or ConnectorConfig.from_env()

    def capabilities(self):
        return {'source': self.source, 'connector_version': VERSION, 'connector_implemented': True,
                'offline_contract_passed': True, 'real_endpoint_verified': False,
                'business_acceptance_passed': False, 'remote_enabled': self.config.remote_enabled,
                'metadata_only': self.config.metadata_only,
                'capabilities': ['public_metadata_search', 'pagination', 'staged_source_records'],
                'authentication': 'optional_env_credential_public_scope_only', 'credential_configured': bool(self.config.keys.get(self.source)),
                'endpoint': ENDPOINTS[self.source], 'allowed_download_hosts': sorted(ASSET_HOSTS[self.source]),
                'not_implemented': ['source_global_shared_rate_limiter', 'daily_project_budget', 'publisher_fulltext_permission_verification', 'private_account_login'],
                'warnings': ['仅合成离线契约已验证；未完成真实端点及业务验收', 'OpenReview 使用公开 API2 JSON 适配，未集成锁定 openreview-py SDK'] if self.source == 'openreview' else ['仅合成离线契约已验证；未完成真实端点及业务验收']}

    def validate_config(self):
        if not self.config.remote_enabled:
            raise ConnectorError('REMOTE_DISABLED', '远程资料连接默认关闭；需管理员明确配置后启用', status='BLOCKED_CONFIG')

    def request_spec(self, query, state, size):
        source = self.source
        params, headers = {}, {'Accept': 'application/atom+xml' if source == 'arxiv' else 'application/json'}
        if source == 'arxiv':
            params = {'search_query': 'all:"' + query.replace('"', '\\"') + '"', 'start': state['offset'], 'max_results': size, 'sortBy': 'submittedDate', 'sortOrder': 'descending'}
        elif source == 'crossref':
            params = {'query.bibliographic': query, 'rows': size, 'cursor': state['token'] or '*'}
            if self.config.contact_email:
                params['mailto'] = self.config.contact_email
        elif source == 'openalex':
            params = {'search': query, 'per-page': size, 'cursor': state['token'] or '*'}
            if self.config.keys.get(source):
                params['api_key'] = self.config.keys[source]
        elif source == 'semantic_scholar':
            params = {'query': query, 'limit': size, 'offset': state['offset'], 'fields': 'paperId,title,abstract,url,authors,year,externalIds,openAccessPdf,publicationDate'}
            if self.config.keys.get(source):
                headers['x-api-key'] = self.config.keys[source]
        elif source == 'github':
            params = {'q': query, 'per_page': size, 'page': state['page']}
            headers['Accept'] = 'application/vnd.github+json'
            headers['X-GitHub-Api-Version'] = '2022-11-28'
            if self.config.keys.get(source):
                headers['Authorization'] = 'Bearer ' + self.config.keys[source]
        else:
            params = {'term': query, 'limit': size, 'offset': state['offset']}
            if self.config.keys.get(source):
                headers['Authorization'] = 'Bearer ' + self.config.keys[source]
        return str(httpx.URL(ENDPOINTS[source], params=params)), headers

    def parse_page(self, content, headers, state, size):
        source, warnings = self.source, []
        next_token, next_offset, next_page = None, None, state['page'] + 1
        if source == 'arxiv':
            # ElementTree never executes content, but reject DTD/entity declarations
            # explicitly to avoid expansion and ambiguous externally referenced data.
            xml_text = content.decode('utf-8-sig')
            if '<!DOCTYPE' in xml_text.upper() or '<!ENTITY' in xml_text.upper():
                raise ConnectorError('UNSAFE_XML', '来源 XML 包含不允许的 DTD 或实体')
            root = ET.fromstring(xml_text)
            atom, search, ax = '{http://www.w3.org/2005/Atom}', '{http://a9.com/-/spec/opensearch/1.1/}', '{http://arxiv.org/schemas/atom}'
            if root.tag != atom+'feed':
                raise ConnectorError('SCHEMA_CHANGED', 'arXiv 响应不再是 Atom feed', status='SCHEMA_CHANGED')
            count_text = root.findtext(search+'totalResults')
            if count_text is None or not count_text.isdigit():
                raise ConnectorError('SCHEMA_CHANGED', 'arXiv 总数缺失', status='SCHEMA_CHANGED')
            total = int(count_text)
            raw_items = root.findall(atom+'entry')
            items = []
            for node in raw_items:
                identity = _text(node.findtext(atom+'id'), required=True)
                match = re.search(r'arxiv\.org/abs/((?:\d{4}\.\d{4,5}|[a-z-]+/\d{7}))(v\d+)?$', identity)
                if not match:
                    raise ConnectorError('SCHEMA_CHANGED', 'arXiv 标识无效', status='SCHEMA_CHANGED')
                base, revision = match.groups()
                doi = _doi(node.findtext(ax+'doi'))
                assets = [{'url': link.attrib['href'].replace('http://', 'https://', 1), 'type': 'pdf'} for link in node.findall(atom+'link') if link.attrib.get('type') == 'application/pdf' and link.attrib.get('href')]
                items.append(_record(source, ET.tostring(node).decode(), 'arxiv:'+base, node.findtext(atom+'title'), url='https://arxiv.org/abs/'+base+(revision or ''), abstract=node.findtext(atom+'summary'), authors=[_text(author.findtext(atom+'name')) for author in node.findall(atom+'author')], published=node.findtext(atom+'published'), identifiers={'arxiv': base, 'doi': doi}, assets=assets, version=revision))
        else:
            payload = json.loads(content)
            if not isinstance(payload, dict):
                raise ConnectorError('SCHEMA_CHANGED', '来源根对象类型变化', status='SCHEMA_CHANGED')
            items = []
            if source == 'crossref':
                message = payload.get('message')
                if not isinstance(message, dict):
                    raise ConnectorError('SCHEMA_CHANGED', 'Crossref message 缺失', status='SCHEMA_CHANGED')
                raw_items, total = _list(message.get('items')), _number(message.get('total-results'))
                next_token = message.get('next-cursor')
                for raw in raw_items:
                    doi = _doi(_text(raw.get('DOI'), required=True))
                    titles = _list(raw.get('title'))
                    license_rows = raw.get('license') or []
                    items.append(_record(source, raw, 'doi:'+doi, titles[0] if titles else None, url='https://doi.org/'+quote(doi, safe='/'), abstract=raw.get('abstract'), authors=[' '.join(x for x in (a.get('given'), a.get('family')) if isinstance(x, str)) for a in raw.get('author', [])], published=raw.get('published', {}).get('date-parts'), identifiers={'doi': doi}, license=license_rows[0].get('URL') if license_rows else None))
            elif source == 'openalex':
                meta = payload.get('meta')
                if not isinstance(meta, dict):
                    raise ConnectorError('SCHEMA_CHANGED', 'OpenAlex meta 缺失', status='SCHEMA_CHANGED')
                raw_items, total = _list(payload.get('results')), _number(meta.get('count'))
                next_token = meta.get('next_cursor')
                for raw in raw_items:
                    identifier = _text(raw.get('id'), required=True)
                    if not re.fullmatch(r'https://openalex\.org/W\d+', identifier):
                        raise ConnectorError('SCHEMA_CHANGED', 'OpenAlex 作品标识变化', status='SCHEMA_CHANGED')
                    location = raw.get('best_oa_location') or raw.get('primary_location') or {}
                    doi = _doi(raw.get('doi') or (raw.get('ids') or {}).get('doi'))
                    items.append(_record(source, raw, identifier, raw.get('title') or raw.get('display_name'), url=identifier, authors=[(a.get('author') or {}).get('display_name') for a in raw.get('authorships', [])], published=raw.get('publication_date'), identifiers={'openalex':identifier,'doi':doi}, license=location.get('license'), assets=[{'url':location['pdf_url'],'type':'pdf'}] if location.get('pdf_url') else []))
            elif source == 'semantic_scholar':
                raw_items, total = _list(payload.get('data')), _number(payload.get('total'))
                next_offset = _number(payload.get('next'), optional=True)
                for raw in raw_items:
                    identifier = _text(raw.get('paperId'), required=True)
                    ids = raw.get('externalIds') or {}
                    pdf = raw.get('openAccessPdf') or {}
                    items.append(_record(source, raw, 's2:'+identifier, raw.get('title'), url='https://www.semanticscholar.org/paper/'+quote(identifier, safe=''), abstract=raw.get('abstract'), authors=[a.get('name') for a in raw.get('authors', [])], published=raw.get('publicationDate') or raw.get('year'), identifiers={'semantic_scholar':identifier,'doi':_doi(ids.get('DOI')),'arxiv':ids.get('ArXiv')}, assets=[{'url':pdf['url'],'type':'pdf'}] if pdf.get('url') else []))
            elif source == 'github':
                raw_items, total = _list(payload.get('items')), _number(payload.get('total_count'))
                if not isinstance(payload.get('incomplete_results'), bool):
                    raise ConnectorError('SCHEMA_CHANGED', 'GitHub 检索完整性字段缺失', status='SCHEMA_CHANGED')
                if payload['incomplete_results'] or total > 1000:
                    warnings.append('GITHUB_INCOMPLETE_RESULTS: 上游检索可能截断，最多可访问前 1000 项')
                for raw in raw_items:
                    identifier = _number(raw.get('id'))
                    name = _text(raw.get('full_name'), required=True)
                    items.append(_record(source, raw, 'github:'+str(identifier), name, url='https://github.com/'+name, abstract=raw.get('description'), published=raw.get('created_at'), identifiers={'github':str(identifier)}, license=(raw.get('license') or {}).get('spdx_id'), version=raw.get('default_branch')))
                link = headers.get('link', '')
                next_links = re.findall(r'<([^>]+)>;\s*rel="next"', link)
                if next_links:
                    target = urlsplit(next_links[0])
                    if target.scheme != 'https' or target.hostname != 'api.github.com' or target.path != '/search/repositories' or target.username or target.port not in (None,443):
                        raise ConnectorError('SCHEMA_CHANGED', 'GitHub 下一页链接越出登记端点', status='SCHEMA_CHANGED')
                    pages = parse_qs(target.query).get('page', [])
                    if len(pages) != 1 or not pages[0].isdigit() or int(pages[0]) <= state['page']:
                        raise ConnectorError('SCHEMA_CHANGED', 'GitHub 下一页游标无效', status='SCHEMA_CHANGED')
                    next_page = int(pages[0])
            else:
                raw_items, total = _list(payload.get('notes')), _number(payload.get('count'))
                def field_value(raw, key):
                    value = (raw.get('content') or {}).get(key)
                    return value.get('value') if isinstance(value, dict) else value
                for raw in raw_items:
                    identifier = _text(raw.get('id'), required=True)
                    authors = field_value(raw, 'authors') or []
                    items.append(_record(source, raw, 'openreview:'+identifier, field_value(raw, 'title'), url='https://openreview.net/forum?id='+quote(raw.get('forum') or identifier, safe=''), abstract=field_value(raw, 'abstract'), authors=authors if isinstance(authors, list) else [], published=raw.get('cdate'), identifiers={'openreview':identifier,'forum':raw.get('forum')}, license=field_value(raw, 'license'), assets=[{'url':urljoin('https://openreview.net',field_value(raw,'pdf')),'type':'pdf'}] if isinstance(field_value(raw,'pdf'),str) else [], version=str(raw.get('tmdate')) if raw.get('tmdate') else None))
        if len(items) > size:
            raise ConnectorError('SCHEMA_CHANGED', '来源返回数量超过请求分页上限', status='SCHEMA_CHANGED')
        offset = state['offset'] + len(items)
        limit_total = min(total, 1000) if source == 'github' else total
        exhausted = offset >= limit_total
        if not items and not exhausted:
            raise ConnectorError('SCHEMA_CHANGED', '来源宣称仍有结果但返回空页；未将其伪装为结束', status='SCHEMA_CHANGED')
        if source in ('crossref', 'openalex') and not exhausted:
            if not isinstance(next_token, str) or not next_token or next_token == state['token']:
                raise ConnectorError('SCHEMA_CHANGED', '来源下一页游标缺失或重复', status='SCHEMA_CHANGED')
        if source == 'semantic_scholar' and not exhausted:
            if next_offset is None or next_offset <= state['offset']:
                raise ConnectorError('SCHEMA_CHANGED', 'Semantic Scholar 下一页游标缺失或重复', status='SCHEMA_CHANGED')
        next_state = None if exhausted else {'offset': next_offset if next_offset is not None else offset, 'token': next_token, 'page': next_page, 'page_size': size if source == 'github' else None}
        return items, next_state, total, warnings

    def search(self, body: SearchInput, *, transport=None, resolver=resolve_public_ips, sleep=time.sleep, clock=time.monotonic, cancelled=None):
        self.validate_config()
        if body.source != self.source:
            raise ConnectorError('SOURCE_MISMATCH', '查询来源与连接器不一致')
        state = _read_cursor(body.source, body.query, body.cursor)
        if self.source == 'github' and state['page_size'] is not None and state['page_size'] != body.max_results:
            raise ConnectorError('INVALID_CURSOR', 'GitHub 续跑必须保持原分页结果上限，避免改变页面偏移')
        budget = Budget(body.max_requests, body.max_seconds, clock=clock, cancelled=cancelled)
        http = SafeHTTP(transport=transport,resolver=resolver,sleep=sleep,clock=clock)
        items, seen, warnings, error, total = [], set(), [], None, None
        next_cursor, exhausted, status = body.cursor, False, 'COMPLETED'
        while len(items) < body.max_results:
            current_cursor = _cursor(body.source, body.query, state)
            next_cursor = current_cursor
            try:
                size = body.max_results-len(items)
                url, headers = self.request_spec(body.query, state, size)
                content, response_headers, final_url = http.get(url,allowed_hosts={urlsplit(ENDPOINTS[self.source]).hostname},headers=headers,budget=budget,attempts=body.max_attempts,interval=self.config.min_intervals.get(self.source,0))
                page_received_at = now()
                try:
                    page, next_state, total, page_warnings = self.parse_page(content,response_headers,state,size)
                except ConnectorError:
                    raise
                except (ValueError, TypeError, KeyError, AttributeError, ET.ParseError):
                    raise ConnectorError('SCHEMA_CHANGED', '来源响应结构或编码变化，已停止推进', status='SCHEMA_CHANGED') from None
                for record in page:
                    identity = (record['external_id'], record['version'])
                    if identity not in seen:
                        record['source_record']['request_evidence_id'] = digest(http.evidence[-1])
                        record['source_record']['retrieved_at'] = page_received_at
                        items.append(record)
                        seen.add(identity)
                warnings.extend(page_warnings)
                if next_state is None:
                    next_cursor, exhausted = None, True
                    break
                if not page or next_state == state:
                    raise ConnectorError('SCHEMA_CHANGED', '分页未向前推进', status='SCHEMA_CHANGED')
                state = next_state
                next_cursor = _cursor(body.source,body.query,state)
                if self.source == 'github':
                    # GitHub page numbers depend on per_page. Preserve that size
                    # across explicit continuations, even if the page was short.
                    break
            except ConnectorError as exc:
                status = exc.status
                error = {'code':exc.code,'message':exc.message,'retry_after':exc.retry_after}
                break
        if status == 'COMPLETED' and not exhausted:
            status = 'PARTIAL'
            warnings.append('RESULT_LIMIT: 达到本次结果上限；可用 next_cursor 显式继续')
        if any('GITHUB_INCOMPLETE' in w for w in warnings) and status == 'COMPLETED':
            status = 'PARTIAL'
        return {'source':self.source,'query':body.query,'status':status,'items':items,'next_cursor':next_cursor,
                'completeness':{'exhausted':exhausted,'returned':len(items),'provider_total':total,'requested':body.max_results,'scope':'single provider query; not global literature coverage'},
                'usage':{'requests':budget.used,'response_bytes':budget.bytes,'elapsed_seconds':round(clock()-budget.started,6),'cost_observed':None,'cost_status':'UNKNOWN_NOT_BILLED_LOCALLY'},
                'warnings':list(dict.fromkeys(warnings)),'error':error,'request_evidence':http.evidence,
                'evidence_mode':'SYNTHETIC_FIXTURE' if transport is not None else 'LIVE_REQUEST',
                'connector_version':VERSION,'generated_at':now(),'adopted':False}


def search_records(body: SearchInput, config=None, **kwargs):
    return LiteratureProvider(body.source,config).search(body,**kwargs)


def validate_markdown_source(body):
    parsed = urlsplit(body.url)
    parts = parsed.path.strip('/').split('/')
    if (body.source != 'github' or body.license != 'MIT' or parsed.scheme != 'https'
            or parsed.netloc != 'raw.githubusercontent.com' or parsed.query or parsed.fragment
            or len(parts) < 4 or not re.fullmatch(r'[a-fA-F0-9]{40}', parts[2])
            or parts[2] != body.file_version or not parts[-1].lower().endswith('.md')
            or any(not re.fullmatch(r'[A-Za-z0-9_.-]+', p) or p in {'.','..'} for p in parts)):
        raise ConnectorError('FIXED_COMMIT_REQUIRED','Markdown 仅接受 GitHub 固定提交的明确 MIT 文档')
    prefix = 'https://raw.githubusercontent.com/' + '/'.join(parts[:3]) + '/'
    if body.license_url not in {prefix+'LICENSE', prefix+'LICENSE.txt', prefix+'LICENSE.md'}:
        raise ConnectorError('LICENSE_VERSION_MISMATCH','许可证必须属于同仓库同固定提交')


def validate_markdown_bytes(content, mime):
    if mime not in {'text/plain','text/markdown','text/x-markdown'}:
        raise ConnectorError('INVALID_MIME','Markdown 响应必须为明确文本类型')
    try:
        text = content.decode('utf-8')
    except UnicodeError:
        raise ConnectorError('INVALID_UTF8','文档不是合法 UTF-8') from None
    prefix = text.lstrip('\ufeff \n\r\t').lower()
    json_response = False
    if prefix.startswith(('{','[')):
        try:
            json_response = isinstance(json.loads(text), (dict,list))
        except ValueError:
            pass
    if not prefix or '\x00' in text or prefix.startswith(('<!doctype', '<html')) or json_response:
        raise ConnectorError('INVALID_MARKDOWN','空文档、HTML 登录页或 JSON 错误不能作为 Markdown')
    return text


def validate_mit_license(content, headers):
    text = validate_markdown_bytes(content, headers.get('content-type','').split(';',1)[0].strip().lower())
    normalized = ' '.join(text.casefold().split())
    canonical = 'Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions: The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software. THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.'
    marker = 'permission is hereby granted'
    before, separator, rest = normalized.partition(marker)
    if ('mit license' not in before or 'copyright' not in before or not separator
            or (marker+rest).rstrip('.') != canonical.casefold().rstrip('.')):
        raise ConnectorError('LICENSE_NOT_VERIFIED','同提交文件未通过完整 MIT 许可正文核验')
    return text


def validate_pdf_file(path):
    try:
        process = subprocess.run([sys.executable, '-m', 'apps.api.document_jobs', '--parse-child', str(path), '100'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20, check=False,
            env={k:v for k,v in os.environ.items() if k in {'PATH','SYSTEMROOT','WINDIR','TEMP','TMP','PYTHONPATH','LANG'}})
    except subprocess.TimeoutExpired:
        raise ConnectorError('PDF_READABILITY_TIMEOUT','PDF 可读性检查超时，未发布') from None
    if process.returncode != 0 or len(process.stdout) > 8 * 1024 * 1024:
        raise ConnectorError('PDF_NOT_READABLE','PDF 结构或内容不能安全读取，未发布')
    try:
        parsed = json.loads(process.stdout)
        if parsed['page_count'] < 1 or parsed['status'] not in {'NEEDS_REVIEW','PARTIAL','NEEDS_OCR'}:
            raise ValueError('unreadable')
    except (ValueError, KeyError, TypeError):
        raise ConnectorError('PDF_NOT_READABLE','PDF 可读性结果无效，未发布') from None
    return {'status':'READABLE_PDF','page_count':parsed['page_count'], 'text_status':parsed['status'],
            'ocr_performed':False,'formula_verified':False}


class DocumentFetcher:
    def __init__(self, config=None, **http_options):
        self.config = config or ConnectorConfig.from_env()
        self.http_options = http_options

    def fetch(self, body: DownloadInput, var_dir):
        self.config.require_download_enabled()
        if body.license.casefold() in {'unknown','未知','none','n/a'} or body.rights.get('download') != 'ALLOW' or not body.rights_basis.strip():
            raise ConnectorError('BLOCKED_RIGHTS','原文许可或下载权利未确认；不发出网络请求',status='BLOCKED_RIGHTS')
        if {key.casefold() for key in parse_qs(urlsplit(body.url).query)} & {'token','key','api_key','access_token','auth','authorization','signature','sig'}:
            raise ConnectorError('UNSAFE_URL','下载来源 URL 不接受凭证查询参数，避免写入来源清单')
        base = Path(var_dir).resolve()
        folder = base / 'research_library' / 'assets'
        manifests = base / 'research_library' / 'download_manifests'
        for path in (folder, manifests):
            path.mkdir(parents=True,exist_ok=True)
            if not path.resolve().is_relative_to(base / 'research_library'):
                raise ConnectorError('UNSAFE_STORAGE','资产目录越出登记存储范围')
        http = SafeHTTP(**self.http_options)
        budget = Budget(body.max_requests,body.max_seconds,clock=http.clock)
        license_snapshot = {'license':body.license,'rights':body.rights,'rights_basis':body.rights_basis,
                            'source_record_id':body.source_record_id,'file_version':body.file_version,
                            'verification':'USER_ASSERTION_UNVERIFIED'}
        if body.asset_kind == 'MARKDOWN':
            validate_markdown_source(body)
            license_bytes, license_headers, license_final = http.get(body.license_url, allowed_hosts=ASSET_HOSTS['github'], headers={'Accept':'text/plain'}, budget=budget, attempts=1, max_bytes=32768)
            if license_final != body.license_url:
                raise ConnectorError('LICENSE_REDIRECT', '固定提交许可证不允许改向其他版本')
            license_text = validate_mit_license(license_bytes, license_headers)
            license_snapshot = {'url':body.license_url,'final_url':license_final,'sha256':hashlib.sha256(license_bytes).hexdigest(),'text':license_text,'file_version':body.file_version,'license':'MIT', 'verification':'FIXED_COMMIT_LICENSE_CONTENT_CHECKED'}
        content, headers, final_url = http.get(body.url,allowed_hosts=ASSET_HOSTS[body.source],headers={'Accept':'application/pdf' if body.asset_kind == 'PDF' else 'text/plain'},budget=budget,attempts=3,max_bytes=body.max_bytes)
        mime = headers.get('content-type','').split(';',1)[0].strip().casefold()
        if body.asset_kind == 'PDF':
            if mime != 'application/pdf':
                raise ConnectorError('INVALID_MIME','来源响应不是 PDF 内容类型')
            if not content.startswith(b'%PDF-') or b'%%EOF' not in content[-1024:]:
                raise ConnectorError('INVALID_PDF_MAGIC','PDF 魔数或结束标志无效；未发布资产')
            extension, content_type = '.pdf', 'application/pdf'
        else:
            if final_url != body.url:
                raise ConnectorError('VERSION_REDIRECT','固定提交原件不允许重定向换版')
            validate_markdown_bytes(content, mime)
            extension, content_type = '.md', 'text/markdown'
        sha = hashlib.sha256(content).hexdigest()
        target = folder / (sha+extension)
        if not target.resolve().is_relative_to(folder.resolve()):
            raise ConnectorError('UNSAFE_STORAGE','资产目标路径无效')
        handle, temporary = tempfile.mkstemp(prefix='.download-',suffix='.tmp',dir=folder)
        try:
            with os.fdopen(handle,'wb') as stream:
                stream.write(content); stream.flush(); os.fsync(stream.fileno())
            if body.asset_kind == 'PDF':
                verification = validate_pdf_file(temporary)
            else:
                verification = {'status':'READABLE_UTF8','execution_performed':False}
            try:
                os.link(temporary,target)
                target.chmod(0o444)
            except FileExistsError:
                if not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest()!=sha:
                    raise ConnectorError('ASSET_INTEGRITY','已有内容寻址资产校验失败，禁止覆盖')
        finally:
            Path(temporary).unlink(missing_ok=True)
        result = {'asset_id':uid('asset'),'status':'VERIFIED','source':body.source,'source_record_id':body.source_record_id,
                  'original_url':body.url,'final_url':final_url,'mime_type':mime,'sha256':sha,
                  'asset_kind':body.asset_kind,'file_version':body.file_version,'verification':verification,
                  'license_snapshot':license_snapshot,'resume_supported':False,'incomplete_policy':'DISCARD_AND_REFETCH',
                  'declared_length':headers.get('content-length'),'size_bytes':len(content),'path':str(target.relative_to(base)),
                  'asset_path':str(target.relative_to(base)),'asset_sha256':sha,'content_type':content_type,
                  'fetched_at':now(),'license':body.license,'rights':body.rights,'rights_basis':body.rights_basis,
                  'etag':headers.get('etag'),'last_modified':headers.get('last-modified'),'fetcher_version':VERSION,
                  'evidence_mode':'SYNTHETIC_FIXTURE' if self.http_options.get('transport') is not None else 'LIVE_REQUEST',
                  'parse_status':'NOT_STARTED','request_evidence':http.evidence}
        manifest = manifests / (result['asset_id']+'.json')
        temporary_manifest = manifests / ('.'+result['asset_id']+'.tmp')
        try:
            with temporary_manifest.open('x',encoding='utf-8') as stream:
                json.dump(result,stream,ensure_ascii=False,sort_keys=True); stream.flush(); os.fsync(stream.fileno())
            os.replace(temporary_manifest,manifest)
            manifest.chmod(0o444)
        finally:
            temporary_manifest.unlink(missing_ok=True)
        result['manifest_path'] = str(manifest.relative_to(base))
        return result


def init_db(var_dir):
    with database(var_dir) as c:
        c.execute('CREATE TABLE IF NOT EXISTS connector_search_results(id TEXT PRIMARY KEY,source TEXT NOT NULL,status TEXT NOT NULL,payload_hash TEXT NOT NULL,result TEXT NOT NULL,created_at TEXT NOT NULL)')
        c.execute('CREATE TABLE IF NOT EXISTS connector_source_status(source TEXT PRIMARY KEY,status TEXT NOT NULL,last_result_id TEXT NOT NULL,updated_at TEXT NOT NULL,error TEXT,live_success INTEGER NOT NULL DEFAULT 0)')


@router.get('/connectors/capabilities')
def capabilities(request: Request):
    config = ConnectorConfig.from_env()
    with db(request) as c:
        states = {r['source']:dict(r) for r in c.execute('SELECT * FROM connector_source_status')}
    output=[]
    for source in SOURCES:
        item=LiteratureProvider(source,config).capabilities()
        state=states.get(source)
        item['last_run']=state
        item['real_endpoint_verified']=bool(state and state['live_success'])
        output.append(item)
    return {'items':output,'remote_enabled':config.remote_enabled,'metadata_only':config.metadata_only,'catalog_adoption':'EXPLICIT_SEPARATE_IMPORT_REQUIRED'}


@router.post('/connectors/search',status_code=202)
def enqueue_search(body: SearchInput,request: Request):
    if getattr(request.state,'actor',None) not in {'owner','researcher'}:
        raise HTTPException(403,{'code':'FORBIDDEN','message':'仅所有者或研究者可以创建资料检索'})
    provider=LiteratureProvider(body.source)
    try:
        provider.validate_config()
        _read_cursor(body.source,body.query,body.cursor)
    except ConnectorError as exc:
        raise HTTPException(409,{'code':exc.code,'message':exc.message}) from None
    from .jobs import enqueue
    search_id=uid('search')
    job=enqueue(request,'literature_search',{'search_id':search_id,'request':body.model_dump(),'config_version':VERSION})
    return {**job,'job_id':job['id'],'search_id':search_id}


@router.get('/connectors/searches')
def list_searches(request: Request):
    with db(request) as c:
        return {'items':[{'id':row['id'],'source':row['source'],'status':row['status'],'created_at':row['created_at'],'result':json.loads(row['result'])} for row in c.execute('SELECT * FROM connector_search_results ORDER BY created_at DESC LIMIT 100')]}


@router.get('/connectors/searches/{search_id}')
def get_search(search_id: str,request: Request):
    with db(request) as c:
        row=c.execute('SELECT * FROM connector_search_results WHERE id=?',(search_id,)).fetchone()
    if not row:
        raise HTTPException(404,{'code':'SEARCH_NOT_FOUND','message':'检索结果尚未发布或不存在'})
    return json.loads(row['result'])


def execute_search(payload,var_dir,cancelled=None):
    body=SearchInput.model_validate(payload['request'])
    if payload.get('config_version')!=VERSION:
        raise ConnectorError('CONFIG_VERSION_CHANGED','连接器版本变化，请创建新的检索任务')
    result=search_records(body,cancelled=cancelled)
    return {**result,'search_id':payload['search_id'],'request_hash':digest(payload['request'])}


def publish_search(payload,result,var_dir):
    if (result.get('search_id')!=payload.get('search_id') or result.get('source')!=payload['request']['source']
            or result.get('request_hash')!=digest(payload['request'])):
        raise ValueError('检索结果与登记请求不匹配')
    with database(var_dir) as c:
        existing=c.execute('SELECT result FROM connector_search_results WHERE id=?',(payload['search_id'],)).fetchone()
        if existing:
            if json.loads(existing['result'])!=result:
                raise ValueError('检索结果已经发布，禁止覆盖')
            return result
        c.execute('INSERT INTO connector_search_results VALUES(?,?,?,?,?,?)',(payload['search_id'],result['source'],result['status'],result['request_hash'],json.dumps(result,ensure_ascii=False),now()))
        live=int(result.get('evidence_mode')=='LIVE_REQUEST' and result.get('status')=='COMPLETED' and result.get('usage',{}).get('requests',0)>0)
        c.execute('''INSERT INTO connector_source_status VALUES(?,?,?,?,?,?) ON CONFLICT(source) DO UPDATE SET status=excluded.status,last_result_id=excluded.last_result_id,updated_at=excluded.updated_at,error=excluded.error,live_success=MAX(connector_source_status.live_success,excluded.live_success)''',
                  (result['source'],result['status'],payload['search_id'],now(),json.dumps(result.get('error'),ensure_ascii=False),live))
    return result
