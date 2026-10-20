"""Read-only, bounded catalogue adapter. Never initializes or repairs application state.

Only legacy registered source versions and evidence are resolved. All other relation
families remain explicitly unscanned. Active WAL/journal catalogues fail closed rather
than opening SQLite in a mode that could create shared-memory files.
"""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
from contextlib import closing
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request
from .retention_preview import preview, ID, SHA, _pairs

router = APIRouter()
FAMILIES = ['source_versions', 'evidence', 'experiments', 'adoptions', 'translations', 'assets']
MAX_ROW = 1024 * 1024
MAX_TOTAL = 8 * 1024 * 1024


class Unavailable(ValueError):
    pass


def _signature(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _hash_asset(root, relative):
    if (not isinstance(relative, str) or len(relative) > 512 or '\\' in relative
            or any(p in ('', '.', '..') for p in relative.split('/'))
            or not relative.startswith('research_library/')):
        raise Unavailable('SOURCE_PATH_UNSAFE')
    parts = relative.split('/')
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in parts[:-1]:
            next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        source = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        try:
            before = os.fstat(source)
            if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_TOTAL:
                raise Unavailable('SOURCE_LIMIT_OR_TYPE')
            h = hashlib.sha256(); count = 0
            while True:
                block = os.read(source, 65536)
                if not block: break
                count += len(block)
                if count > MAX_TOTAL: raise Unavailable('SOURCE_LIMIT_OR_TYPE')
                h.update(block)
            if _signature(before) != _signature(os.fstat(source)):
                raise Unavailable('SOURCE_CHANGED')
            return h.hexdigest()
        finally:
            os.close(source)
    finally:
        os.close(fd)


def _decode(row, budget):
    if row is None: raise Unavailable('REGISTERED_OBJECT_MISSING')
    text = row['data']
    if not isinstance(text, str): raise Unavailable('RECORD_LIMIT_OR_TYPE')
    budget[0] += len(text.encode())
    if budget[0] > MAX_TOTAL: raise Unavailable('RECORD_TOTAL_LIMIT')
    value = json.loads(text, object_pairs_hook=_pairs)
    if type(value) is not dict or value.get('id') != row['id']:
        raise Unavailable('RECORD_IDENTITY_MISMATCH')
    return value


def _node(identifier, family, sha, *, license='UNKNOWN'):
    # Do not invent uniqueness or a registered retention policy. Evidence remains
    # protected as non-rebuildable; unknown policy is reported separately.
    return dict(id=identifier, version=identifier, sha256=sha, family=family,
                kind='evidence', license=license, policy='UNKNOWN', unique=False, rebuildable=False)


def _license(value):
    # A label such as CC-BY or a client-provided ALLOW is not verified permission.
    rights = value.get('rights')
    if type(rights) is not dict: return 'UNKNOWN'
    if any(v == 'DENY' for v in rights.values()): return 'RESTRICTED'
    # Existing import records explicitly mark license_verified=False. There is no
    # verified retention-policy registry yet, so do not invent a KNOWN mapping.
    return 'UNKNOWN'


def read_preview(root, item_id, version_id):
    result = dict(status='INCOMPLETE', completeness='INCOMPLETE', reasons=[], unknowns=[],
                  delete_authorized=False, global_completeness=False, scope='DECLARED_ONLY')
    result.update(generated_at=datetime.now(timezone.utc).isoformat(),
                  source_scope='REGISTERED_SOURCE_AND_EVIDENCE_ONLY', adapter_unknowns=[])
    if not all(isinstance(x, str) and ID.fullmatch(x) for x in (item_id, version_id)):
        result['adapter_unknowns'] = ['INVALID_REGISTERED_ID']; return result
    root = Path(root)
    dbpath = root / 'research_catalog.sqlite'
    fd = None
    try:
        # Reject journals including symlinks; immutable=1 must not ignore committed WAL.
        if any(os.path.lexists(str(dbpath) + s) for s in ('-wal', '-journal')):
            raise Unavailable('ACTIVE_JOURNAL_UNSUPPORTED')
        fd = os.open(dbpath, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_size > 64 * 1024 * 1024:
            raise Unavailable('CATALOG_LIMIT_OR_TYPE')
        with closing(sqlite3.connect(f'file:/proc/self/fd/{fd}?mode=ro&immutable=1', uri=True)) as c:
            c.row_factory = sqlite3.Row
            c.execute('PRAGMA query_only=ON')
            c.execute('PRAGMA trusted_schema=OFF')
            c.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_ROW + 4096)
            for table in ('research_item', 'research_version', 'evidence'):
                definition = c.execute('SELECT type,sql FROM sqlite_master WHERE name=?', (table,)).fetchone()
                if (not definition or definition['type'] != 'table'
                        or not definition['sql'].lstrip().upper().startswith('CREATE TABLE')):
                    raise Unavailable('UNSUPPORTED_CATALOG_SCHEMA')
            steps = [0]
            def progress():
                steps[0] += 1
                return steps[0] > 2000  # <= 2 million SQLite VM instructions
            c.set_progress_handler(progress, 1000)
            budget = [0]
            row = c.execute('SELECT id,item_id,CASE WHEN length(CAST(data AS BLOB))<=? THEN data ELSE NULL END AS data FROM research_version WHERE id=?', (MAX_ROW, version_id)).fetchone()
            v = _decode(row, budget)
            if row['item_id'] != item_id or v.get('item_id') != item_id:
                raise Unavailable('CROSS_ITEM_VERSION')
            if not c.execute('SELECT 1 FROM research_item WHERE id=?', (item_id,)).fetchone():
                raise Unavailable('REGISTERED_ITEM_MISSING')
            sha = v.get('sha256')
            if not isinstance(sha, str) or not SHA.fullmatch(sha):
                raise Unavailable('SOURCE_DIGEST_MISSING')
            target = _node(version_id, 'source_versions', sha, license=_license(v))
            objects, edges, adapter_unknowns = [target], [], []
            try:
                if _hash_asset(root, v.get('path')) != sha:
                    adapter_unknowns.append('SOURCE_DIGEST_MISMATCH')
            except (OSError, ValueError) as exc:
                adapter_unknowns.append(str(exc) if isinstance(exc, Unavailable) else 'SOURCE_UNAVAILABLE_OR_UNSAFE')
            rows = c.execute('SELECT id,item_id,version_id,CASE WHEN length(CAST(data AS BLOB))<=? THEN data ELSE NULL END AS data FROM evidence ORDER BY id LIMIT 500', (MAX_ROW,))
            truncated = False
            for position, row in enumerate(rows):
                if position == 499:
                    truncated = True
                    break
                e = _decode(row, budget)
                if e.get('version_id') != row['version_id'] or e.get('item_id') != row['item_id']:
                    raise Unavailable('EVIDENCE_BINDING_MISMATCH')
                if row['version_id'] != version_id: continue
                if row['item_id'] != item_id: raise Unavailable('CROSS_ITEM_EVIDENCE')
                if not isinstance(e['id'], str) or not ID.fullmatch(e['id']) or e['id'] == version_id:
                    raise Unavailable('EVIDENCE_ID_INVALID')
                node = _node(e['id'], 'evidence', hashlib.sha256(row['data'].encode()).hexdigest())
                objects.append(node)
                if e.get('source_sha256') != sha:
                    adapter_unknowns.append('EVIDENCE_SOURCE_DIGEST_MISMATCH')
                edges.append(dict(consumer=node['id'], dependency=version_id,
                                  consumer_version=node['version'], dependency_version=target['version'],
                                  consumer_sha256=node['sha256'], dependency_sha256=sha))
            stable = (_signature(before) == _signature(os.fstat(fd)) == _signature(os.stat(dbpath, follow_symlinks=False))
                      and not any(os.path.lexists(str(dbpath) + s) for s in ('-wal', '-journal')))
        snapshot = dict(schema=1, policy_version='retention-preview-v1', objects=objects, edges=edges,
                        scanned_families=['source_versions', 'evidence'], stable=stable, truncated=truncated)
        raw = json.dumps(snapshot, sort_keys=True).encode()
        report = preview(raw, version_id, expected_sha256=hashlib.sha256(raw).hexdigest(), required_families=FAMILIES)
        result.update(report, adapter_unknowns=sorted(set(adapter_unknowns)))
        # Always partial: publication receipts, other families and licensing registry
        # have not been resolved. Do not confuse bytes hashing with full provenance.
        result['completeness'] = 'INCOMPLETE'
        result['adapter_unknowns'] += ['PUBLICATION_PROVENANCE_UNVERIFIED', 'OTHER_REFERENCE_FAMILIES_UNSCANNED']
        return result
    except (Unavailable, OSError, sqlite3.Error, ValueError, TypeError, KeyError, RecursionError):
        result['adapter_unknowns'] = ['CATALOG_OR_RECORD_UNAVAILABLE_OR_UNTRUSTED']
        return result
    finally:
        if fd is not None: os.close(fd)


@router.get('/research-items/{item_id}/versions/{version_id}/retention-preview')
def retention_preview(item_id: str, version_id: str, request: Request):
    if getattr(request.state, 'actor', None) not in ('owner', 'researcher', 'viewer'):
        raise HTTPException(403, detail={'code': 'RETENTION_PREVIEW_FORBIDDEN'})
    if request.query_params or request.headers.get('content-length', '0') != '0' or request.headers.get('transfer-encoding'):
        raise HTTPException(422, detail={'code': 'RETENTION_PREVIEW_SERVER_INPUT_ONLY'})
    return read_preview(request.app.state.var_dir, item_id, version_id)
