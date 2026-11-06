"""Retained original bytes and explicit daily-unit conversion, with immutable lineage."""
from __future__ import annotations
import base64
import binascii
import json
import os
import re
import secrets
import stat
from contextlib import contextmanager
import sqlite3
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import Literal
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from .core import database, db, digest, now, uid
from . import data, raw_normalization as converter
from .reference_data import get_reference

router = APIRouter()
MAX_BYTES = 5 * 1024 * 1024


def reject(code, message, status=409):
    raise HTTPException(status, {'code': code, 'message': message})


class RawUpload(BaseModel):
    model_config = ConfigDict(extra='forbid')
    file_name: str = Field(min_length=1, max_length=240)
    format: Literal['csv', 'json', 'parquet']
    content_base64: str = Field(min_length=1, max_length=4*((MAX_BYTES+2)//3))
    source: str = Field(min_length=1, max_length=300)
    license: str = Field(min_length=1, max_length=1000)
    synthetic: bool = Field(strict=True)


class NormalizeRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    raw_file_id: str = Field(pattern=r'^raw_[a-f0-9]{24}$')
    name: str = Field(min_length=1, max_length=120)
    reference_version_id: str = Field(pattern=r'^ref_[a-f0-9]{24}$')
    units: converter.Units
    converter_version: Literal['daily-units-v1'] = converter.CONVERTER_VERSION


def init_storage(var_dir):
    with database(var_dir) as conn:
        for table in ('raw_files', 'normalization_runs'):
            conn.execute(f'CREATE TABLE IF NOT EXISTS {table}(id TEXT PRIMARY KEY, metadata_sha256 TEXT NOT NULL, metadata TEXT NOT NULL)')
            for operation in ('UPDATE', 'DELETE'):
                conn.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_no_{operation.lower()} BEFORE {operation} ON {table} BEGIN SELECT RAISE(ABORT,'immutable lineage'); END")
        conn.execute('''CREATE TABLE IF NOT EXISTS normalization_attempts(
          id TEXT PRIMARY KEY, normalization_id TEXT NOT NULL, raw_file_id TEXT NOT NULL,
          started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL, error_code TEXT)''')


def read_record(var_dir, table, identifier):
    path = Path(var_dir).resolve()/'business.sqlite'
    conn = sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)
    conn.row_factory = sqlite3.Row
    try:
        record = conn.execute(f'SELECT * FROM {table} WHERE id=?', (identifier,)).fetchone()
        if record is None:
            reject('ORIGINAL_NOT_FOUND' if table == 'raw_files' else 'NORMALIZATION_NOT_FOUND', '原文件或转换记录不存在', 404)
        metadata = json.loads(record['metadata'])
        if digest(metadata) != record['metadata_sha256'] or metadata['id'] != identifier:
            reject('LINEAGE_INTEGRITY', '不可变记录摘要不匹配')
        return metadata
    finally:
        conn.close()


def raw_folder(var_dir):
    folder = Path(var_dir).resolve()/'raw_inputs'
    if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
        reject('RAW_INTEGRITY', '原件目录异常，停止读写')
    return folder


def anchored_io_available():
    return (hasattr(os, 'O_NOFOLLOW') and hasattr(os, 'O_DIRECTORY')
            and all(fn in os.supports_dir_fd for fn in (os.open,os.stat,os.mkdir,os.link,os.unlink))
            and os.link in os.supports_follow_symlinks)


@contextmanager
def raw_directory(var_dir, create=False):
    """Pin the configured root and raw directory; never downgrade on I/O errors.

    Configured root/ancestors must remain controlled by the service operator.
    A same-UID attacker is not isolated from the rest of this local application.
    """
    root_fd=folder_fd=None
    try:
        root_fd=os.open(Path(var_dir).resolve(),os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        if create:
            try:os.mkdir('raw_inputs',mode=0o700,dir_fd=root_fd)
            except FileExistsError:pass
        folder_fd=os.open('raw_inputs',os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=root_fd)
        def current():
            named=os.stat('raw_inputs',dir_fd=root_fd,follow_symlinks=False)
            opened=os.fstat(folder_fd)
            if not stat.S_ISDIR(named.st_mode) or (named.st_dev,named.st_ino)!=(opened.st_dev,opened.st_ino):
                reject('RAW_INTEGRITY','原件目录在操作期间发生变化')
        current()
        yield folder_fd,current
        current()
    except OSError:
        reject('RAW_INTEGRITY','原件目录或文件操作异常，停止读写')
    finally:
        if folder_fd is not None:os.close(folder_fd)
        if root_fd is not None:os.close(root_fd)


def read_at(folder_fd, checksum, limit):
    name=checksum+'.bin'
    descriptor=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|getattr(os,'O_NONBLOCK',0),dir_fd=folder_fd)
    with os.fdopen(descriptor,'rb') as handle:
        opened=os.fstat(handle.fileno())
        if not stat.S_ISREG(opened.st_mode) or opened.st_size>limit:
            reject('RAW_INTEGRITY','原件不是限量普通文件')
        content=handle.read(limit+1)
        named=os.stat(name,dir_fd=folder_fd,follow_symlinks=False)
        if (named.st_dev,named.st_ino)!=(opened.st_dev,opened.st_ino):
            reject('RAW_INTEGRITY','原件在读取期间发生变化')
    if len(content)>limit or digest(content)!=checksum:
        reject('RAW_INTEGRITY','原件超限或摘要不匹配，停止使用')
    return content


def read_blob(var_dir, checksum, limit):
    if not isinstance(checksum, str) or not re.fullmatch('[a-f0-9]{64}', checksum):
        reject('RAW_INTEGRITY', '原件摘要格式异常')
    if anchored_io_available():
        with raw_directory(var_dir) as (folder_fd,current):
            return read_at(folder_fd,checksum,limit)
    path = raw_folder(var_dir)/(checksum+'.bin')
    if path.is_symlink() or not path.is_file():
        reject('RAW_INTEGRITY', '原始字节缺失或路径异常')
    with path.open('rb') as handle:
        content = handle.read(limit+1)
    if len(content)>limit or digest(content)!=checksum:
        reject('RAW_INTEGRITY', '原件超限或摘要不匹配，停止使用')
    return content


def raw_content(var_dir, identifier):
    meta = read_record(var_dir, 'raw_files', identifier)
    if 'raw_'+digest(meta['declaration'])[:24] != identifier or meta['raw_sha256'] != meta['declaration']['raw_sha256']:
        reject('RAW_INTEGRITY', '原件声明摘要不匹配')
    content = read_blob(var_dir, meta['raw_sha256'], MAX_BYTES)
    if digest(content) != meta['raw_sha256'] or len(content) != meta['size_bytes']:
        reject('RAW_INTEGRITY', '原始字节摘要不匹配；禁止静默覆盖或继续使用')
    return meta, content


def retain_bytes(var_dir, checksum, content):
    from .workbench_writer import require_owner
    require_owner(var_dir)
    if not isinstance(checksum,str) or not re.fullmatch('[a-f0-9]{64}',checksum) or digest(content)!=checksum:
        reject('RAW_INTEGRITY', '原件摘要格式或内容异常')
    if anchored_io_available():
        with raw_directory(var_dir,create=True) as (folder_fd,current):
            temporary='.raw-'+secrets.token_hex(16)
            descriptor=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=folder_fd)
            try:
                with os.fdopen(descriptor,'wb') as handle:
                    handle.write(content);handle.flush();os.fsync(handle.fileno())
                current()
                try:os.link(temporary,checksum+'.bin',src_dir_fd=folder_fd,dst_dir_fd=folder_fd,follow_symlinks=False)
                except FileExistsError:pass
                read_at(folder_fd,checksum,len(content))
            finally:
                try:os.unlink(temporary,dir_fd=folder_fd)
                except FileNotFoundError:pass
        return
    folder = raw_folder(var_dir)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder/(checksum+'.bin')
    descriptor, temporary = tempfile.mkstemp(prefix='.raw-', dir=folder)
    try:
        with os.fdopen(descriptor, 'wb') as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temporary, target)  # exclusive create, never replace a retained original
        except FileExistsError:
            read_blob(var_dir, checksum, len(content))
    finally:
        Path(temporary).unlink(missing_ok=True)


def insert_record(conn, table, metadata):
    conn.execute(f'INSERT INTO {table} VALUES(?,?,?)', (metadata['id'], digest(metadata), json.dumps(metadata, ensure_ascii=False)))


@router.post('/data/raw-files', status_code=201)
def upload_raw(body: RawUpload, request: Request):
    try:
        content = base64.b64decode(body.content_base64, validate=True)
    except (ValueError, binascii.Error):
        reject('INVALID_BASE64', '原文件编码无效', 422)
    if not 1 <= len(content) <= MAX_BYTES:
        reject('RAW_SIZE_LIMIT', '原文件须为1字节至5MiB', 422)
    declaration = body.model_dump(exclude={'content_base64'}) | {'raw_sha256': digest(content)}
    identifier = 'raw_'+digest(declaration)[:24]
    retain_bytes(request.app.state.var_dir, declaration['raw_sha256'], content)
    with db(request) as conn:
        exists = conn.execute('SELECT 1 FROM raw_files WHERE id=?', (identifier,)).fetchone()
        if not exists:
            metadata = {**declaration, 'id': identifier, 'declaration': declaration,
                'received_at': now(), 'size_bytes': len(content), 'immutable': True,
                'provider_verified': False, 'provenance': 'synthetic_fixture' if body.synthetic else 'manual_declaration'}
            insert_record(conn, 'raw_files', metadata)
    metadata, _ = raw_content(request.app.state.var_dir, identifier)
    return {**metadata, 'duplicate': bool(exists)}


@router.get('/data/raw-files/{raw_id}')
def raw_detail(raw_id: str, request: Request):
    return raw_content(request.app.state.var_dir, raw_id)[0]


@router.get('/data/raw-files/{raw_id}/content')
def download_raw(raw_id: str, request: Request):
    meta, content = raw_content(request.app.state.var_dir, raw_id)
    return Response(content, media_type='application/octet-stream', headers={
        'Content-Disposition': f'attachment; filename="{raw_id}.{meta["format"]}"', 'X-Content-SHA256': meta['raw_sha256']})


def normalized_rows_hash(rows):
    keep = set(data.DailyBar.model_fields) | {'session_scope'}
    prepared = []
    for row in rows:
        item = {key: value for key, value in row.items() if key in keep}
        for key in converter.PRICE_FIELDS | {'amount_cny'}:
            if item.get(key) is not None:
                item[key] = format(Decimal(item[key]), '.6f')
        prepared.append(item)
    prepared.sort(key=lambda row: (row['date'], row['symbol'], row['revision']))
    return digest(prepared)


def convert(raw, content, body):
    bars = [data.DailyBar.model_validate(row) for row in converter.normalize_bytes(content, raw['format'], body.units, raw['received_at'])]
    rows, quality = data.canonical_rows(bars, raw['received_at'])
    if quality['status'] != 'PASS':
        reject('DATA_QUALITY_FAILED', '原文件含重复、冲突修订或无效日线；未发布快照', 422)
    return bars, normalized_rows_hash(rows)


def converter_hash():
    return digest({name: digest((Path(__file__).parent/name).read_bytes()) for name in ('raw_normalization.py', 'data.py', 'raw_inputs.py', 'raw_parquet.py')})


def verify_dataset_lineage(var_dir, dataset):
    lineage = dataset['normalization_lineage']
    record = read_record(var_dir, 'normalization_runs', lineage['normalization_id'])
    raw, _ = raw_content(var_dir, lineage['raw_file_id'])
    if (record['dataset_id'] != dataset['id'] or record['lineage'] != lineage
        or dataset['manifest'].get('normalization_lineage') != lineage
        or digest(raw) != lineage['raw_metadata_sha256'] or raw['raw_sha256'] != lineage['raw_sha256']):
        reject('NORMALIZATION_INTEGRITY', '原文件到快照的固定血缘不一致')


@router.post('/data/normalization-runs', status_code=201)
def normalize(body: NormalizeRequest, request: Request):
    var_dir = request.app.state.var_dir
    raw, content = raw_content(var_dir, body.raw_file_id)
    reference = get_reference(var_dir, body.reference_version_id)
    spec = body.model_dump(mode='json', exclude_none=True)
    identity = {'spec': spec, 'raw_metadata_sha256': digest(raw), 'reference_sha256': reference['content_sha256'], 'converter_sha256': converter_hash()}
    identifier = 'norm_'+digest(identity)[:24]
    attempt = uid('normattempt')
    with db(request) as conn:
        conn.execute("UPDATE normalization_attempts SET status='INTERRUPTED',finished_at=? WHERE normalization_id=? AND status='STARTED'", (now(), identifier))
        conn.execute('INSERT INTO normalization_attempts VALUES(?,?,?,?,?,?,?)', (attempt, identifier, body.raw_file_id, now(), None, 'STARTED', None))
    try:
        bars, rows_hash = convert(raw, content, body)
        lineage = {'normalization_id': identifier, 'raw_file_id': raw['id'], 'raw_sha256': raw['raw_sha256'],
            'raw_metadata_sha256': digest(raw), 'file_name': raw['file_name'], 'received_at': raw['received_at'],
            'normalized_rows_sha256': rows_hash, 'converter_version': body.converter_version, 'converter_sha256': identity['converter_sha256'],
            'units': spec['units'], 'factors': converter.factors(body.units), 'reference_version_id': reference['id'],
            'reference_sha256': reference['content_sha256'], 'provider_verified': False}
        with db(request) as conn:
            exists = conn.execute('SELECT 1 FROM normalization_runs WHERE id=?', (identifier,)).fetchone()
            if exists:
                record = read_record(var_dir, 'normalization_runs', identifier)
                data.load_rows(var_dir, record['dataset_id'], include_revisions=True)
                if record['lineage'] != lineage:
                    reject('NORMALIZATION_INTEGRITY', '同一转换身份对应不同结果')
            else:
                snapshot = data.publish_dataset(request, data.DatasetImport(name=body.name, source=raw['source'], license=raw['license'],
                    synthetic=raw['synthetic'], reference_version_id=body.reference_version_id, rows=bars), normalization_lineage=lineage)
                record = {'id': identifier, 'dataset_id': snapshot['id'], 'created_at': now(), 'spec': spec,
                    'identity': identity, 'lineage': lineage, 'status': 'PASS', 'immutable': True}
                insert_record(conn, 'normalization_runs', record)
            conn.execute('UPDATE normalization_attempts SET status=?,finished_at=? WHERE id=?', ('DUPLICATE' if exists else 'COMPLETED', now(), attempt))
        return {**record, 'duplicate': bool(exists)}
    except Exception as exc:
        code = exc.detail.get('code', 'REJECTED') if isinstance(exc, HTTPException) and isinstance(exc.detail, dict) else 'STORAGE_OR_CONVERSION_FAILURE'
        with db(request) as conn:
            conn.execute("UPDATE normalization_attempts SET status='FAILED',finished_at=?,error_code=? WHERE id=?", (now(), code, attempt))
        raise


@router.get('/data/normalization-runs/{normalization_id}')
def normalization_detail(normalization_id: str, request: Request):
    record = read_record(request.app.state.var_dir, 'normalization_runs', normalization_id)
    data.get_dataset_manifest(request.app.state.var_dir, record['dataset_id'])
    return record


@router.post('/data/normalization-runs/{normalization_id}/replay')
def replay(normalization_id: str, request: Request):
    var_dir = request.app.state.var_dir
    record = read_record(var_dir, 'normalization_runs', normalization_id)
    if record['identity']['converter_sha256'] != converter_hash():
        reject('CONVERTER_CHANGED', '转换器源版本已改变，不能冒充原版本重放')
    raw, content = raw_content(var_dir, record['spec']['raw_file_id'])
    _, checksum = convert(raw, content, NormalizeRequest.model_validate(record['spec']))
    rows = data.load_rows(var_dir, record['dataset_id'], include_revisions=True)
    if checksum != record['lineage']['normalized_rows_sha256'] or checksum != normalized_rows_hash(rows):
        reject('NORMALIZATION_INTEGRITY', '重放结果与已发布快照不一致')
    return {'status': 'PASS', 'normalization_id': normalization_id, 'dataset_id': record['dataset_id'],
        'raw_sha256': raw['raw_sha256'], 'normalized_rows_sha256': checksum}


@router.get('/data/normalization-attempts')
def attempts(request: Request):
    with db(request) as conn:
        return {'items': [dict(row) for row in conn.execute('SELECT * FROM normalization_attempts ORDER BY started_at DESC LIMIT 200')]}
