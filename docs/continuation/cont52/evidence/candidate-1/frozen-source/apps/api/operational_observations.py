"""Small immutable engineering observations, separate from business-effect claims."""
from __future__ import annotations
import json
import sqlite3
import tempfile
from pathlib import Path
from typing import Literal
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from .core import database, digest, now, uid

router = APIRouter()
TABLE = 'engineering_observations'


def init_db(var):
    with database(var) as c:
        c.execute('CREATE TABLE IF NOT EXISTS engineering_observations(id TEXT PRIMARY KEY,kind TEXT NOT NULL,parent_id TEXT,data TEXT NOT NULL,sha256 TEXT NOT NULL)')
        for action in ('UPDATE', 'DELETE'):
            c.execute(f"CREATE TRIGGER IF NOT EXISTS engineering_observations_no_{action.lower()} BEFORE {action} ON engineering_observations BEGIN SELECT RAISE(ABORT,'immutable observation'); END")
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS engineering_defect_resolution_once ON engineering_observations(parent_id) WHERE kind='DEFECT_RESOLUTION'")


def _read(row):
    value = json.loads(row['data'])
    if digest(value) != row['sha256']:
        raise HTTPException(409, '工程记录摘要不匹配')
    return {**value, 'source_sha256': row['sha256']}


def _append(c, kind, actor, facts, outcome, parent_id=None):
    obj = dict(id=uid('engobs'), kind=kind, occurred_at=now(), actor=actor,
               provenance='OPERATIONAL', outcome=outcome, facts=facts, parent_id=parent_id)
    c.execute('INSERT INTO engineering_observations VALUES(?,?,?,?,?)',
              (obj['id'], kind, parent_id, json.dumps(obj, ensure_ascii=False), digest(obj)))
    return {**obj, 'source_sha256': digest(obj)}


def _job(c, identifier):
    row = c.execute('SELECT id,kind,status,created_at,updated_at,attempt FROM jobs WHERE id=?', (identifier,)).fetchone()
    if not row:
        raise HTTPException(404, '任务不存在')
    return dict(row)


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Defect(Strict):
    job_id: str = Field(pattern=r'^job_[a-f0-9]{32}$')
    severity: Literal['S0', 'S1', 'S2', 'S3']
    reason: str = Field(min_length=8, max_length=1000)


class Resolution(Strict):
    verification_job_id: str = Field(pattern=r'^job_[a-f0-9]{32}$')
    reason: str = Field(min_length=8, max_length=1000)


class Drill(Strict):
    backup_id: str = Field(pattern=r'^backup_[a-f0-9]{32}$')


@router.post('/engineering/defects', status_code=201)
def defect(body: Defect, request: Request):
    with database(request.app.state.var_dir) as c:
        job = _job(c, body.job_id)
        if job['status'] != 'FAILED':
            raise HTTPException(409, '缺陷登记必须关联实际失败任务；严重程度由所有者判断')
        # Repeated triage of the same failure is not a second incident.
        if c.execute("SELECT 1 FROM engineering_observations WHERE kind='DEFECT' AND json_extract(data,'$.facts.job.id')=?", (body.job_id,)).fetchone():
            raise HTTPException(409, '该失败任务已登记缺陷')
        return _append(c, 'DEFECT', request.state.actor,
                       {'job': job, 'severity': body.severity, 'reason': body.reason,
                        'triage_basis': 'OWNER_DECLARED_LINKED_ACTUAL_FAILURE'}, 'FAILURE')


@router.post('/engineering/defects/{identifier}/resolutions', status_code=201)
def resolve(identifier: str, body: Resolution, request: Request):
    with database(request.app.state.var_dir) as c:
        row = c.execute("SELECT * FROM engineering_observations WHERE id=? AND kind='DEFECT'", (identifier,)).fetchone()
        if not row:
            raise HTTPException(404, '缺陷不存在')
        old = _read(row)
        if c.execute("SELECT 1 FROM engineering_observations WHERE parent_id=? AND kind='DEFECT_RESOLUTION'", (identifier,)).fetchone():
            raise HTTPException(409, '该缺陷已有关闭记录')
        job = _job(c, body.verification_job_id)
        if job['status'] != 'SUCCEEDED' or job['kind'] != old['facts']['job']['kind'] or job['created_at'] <= old['facts']['job']['updated_at']:
            raise HTTPException(409, '关闭需要后续同类成功任务及所有者复核理由')
        return _append(c, 'DEFECT_RESOLUTION', request.state.actor,
                       {'job': job, 'reason': body.reason,
                        'scope': 'OWNER_TRIAGE_WITH_SUCCESSFUL_RECHECK_NOT_PROOF_ALL_DEFECTS_FIXED'}, 'SUCCESS', identifier)


@router.post('/engineering/backup-drills', status_code=201)
def backup_drill(body: Drill, request: Request):
    from .platform import restore_backup
    var = Path(request.app.state.var_dir)
    source = var/'backups'/body.backup_id
    if not source.is_dir() or source.is_symlink() or source.parent.is_symlink():
        raise HTTPException(404, '指定备份不存在')
    started = now()
    # Caller selects only an existing server backup ID; never an arbitrary path.
    facts = dict(backup_id=body.backup_id, started_at=started,
                 scope='ISOLATED_LOCAL_RESTORE_NO_ACTIVE_RUNTIME_REPLACEMENT', credentials_restored=False)
    try:
        if any(p.is_symlink() for p in source.rglob('*')):
            raise ValueError('symlink')
        raw = (source/'manifest.json').read_bytes()
        manifest = json.loads(raw)
        if manifest.get('id') != body.backup_id or manifest.get('status') != 'VERIFIED' or manifest.get('schema_version') != 1:
            raise ValueError('identity')
        names = [x['path'] for x in manifest['files']]
        if len(names) != len(set(names)) or not {'business.sqlite','research_catalog.sqlite'}.issubset(names):
            raise ValueError('required databases')
        facts['manifest_sha256'] = digest(raw)
        with tempfile.TemporaryDirectory(prefix='ashare-metrics-drill-') as temporary:
            target = Path(temporary)/'restored'
            restore_backup(source, target)
            facts['verified_files'] = len(names)
            facts['database_integrity'] = 'PASS'
        outcome = 'SUCCESS'
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
        outcome = 'FAILURE'
        facts['failure_code'] = 'BACKUP_RESTORE_VERIFICATION_FAILED'
    facts['finished_at'] = now()
    with database(var) as c:
        return _append(c, 'BACKUP_DRILL', request.state.actor, facts, outcome)


@router.get('/engineering/observations')
def observations(request: Request):
    with database(request.app.state.var_dir) as c:
        return {'items': [_read(r) for r in c.execute('SELECT * FROM engineering_observations ORDER BY rowid DESC')]}


@router.get('/engineering/observations/{identifier}')
def observation(identifier: str, request: Request):
    with database(request.app.state.var_dir) as c:
        row = c.execute('SELECT * FROM engineering_observations WHERE id=?', (identifier,)).fetchone()
        if not row:
            raise HTTPException(404, '工程观察记录不存在')
        return _read(row)


def _compatibility_outcome(entry, checked, root, cases):
    if checked.get('integrity_status') == 'PASS':
        return {'PASS':'SUCCESS', 'FAIL':'FAILURE'}.get(entry.result, 'UNKNOWN')
    # The requirement index intentionally rejects failed runs as acceptance evidence.
    # A metrics denominator must still retain an independently verifiable failed run.
    if entry.result != 'FAIL':
        return 'UNKNOWN'
    try:
        import xml.etree.ElementTree as ET
        from scripts.check_evidence import safe_path, sha, check_record, junit_node_id
        path = safe_path(root, entry.run_record.path)
        if sha(path) != entry.run_record.sha256:
            return 'UNKNOWN'
        run = json.loads(path.read_text())
        check = check_record(path, root)
        if check['unverifiable'] or set(check['errors']) != {'command:not_successful'}:
            return 'UNKNOWN'
        if type(run['exit_code']) is not int or run['exit_code'] == 0:
            return 'UNKNOWN'
        if (entry.code_version != run['source_sha256'] or entry.environment != run['environment']
                or entry.started_at != run['started_at'] or entry.command != run['command']
                or entry.data_version != run['data_version']):
            return 'UNKNOWN'
        found = {}
        for artifact in entry.artifacts:
            file = safe_path(root, artifact.path)
            if sha(file) != artifact.sha256:
                return 'UNKNOWN'
            if file.suffix == '.xml':
                for case in ET.parse(file).iter('testcase'):
                    key = junit_node_id(case.attrib.get('classname',''),case.attrib.get('name',''),root)
                    found[key] = any(case.find(tag) is not None for tag in ('failure','error'))
        return 'FAILURE' if set(cases).issubset(found) and any(found[x] for x in cases) else 'UNKNOWN'
    except (OSError, ValueError, KeyError, TypeError, ET.ParseError):
        return 'UNKNOWN'


def collect_engineering(var, project_root):
    """Read immutable observations and separately verified engineering case evidence."""
    output = {n: {'availability':'AVAILABLE', 'objects':[]} for n in ('severe_defects','backup_drills','interface_compatibility')}
    try:
        with sqlite3.connect((Path(var)/'business.sqlite').resolve().as_uri()+'?mode=ro', uri=True) as c:
            c.row_factory = sqlite3.Row
            rows = [_read(x) for x in c.execute('SELECT * FROM engineering_observations LIMIT 10001')]
        if len(rows) > 10000:
            raise ValueError('observation budget')
        closed = {x['parent_id']:x for x in rows if x['kind']=='DEFECT_RESOLUTION'}
        for row in rows:
            if row['kind'] not in ('DEFECT','BACKUP_DRILL'):
                continue
            category = 'severe_defects' if row['kind']=='DEFECT' else 'backup_drills'
            obj = {k:row[k] for k in ('id','occurred_at','outcome','provenance','source_sha256','facts')}
            obj.update(api_path='/engineering/observations/'+row['id'], reason_codes=[])
            if row['kind']=='DEFECT':
                if row['facts']['severity'] not in ('S0','S1'):
                    obj.update(outcome='EXCLUDED', reason_codes=['BELOW_SEVERE_THRESHOLD'])
                elif row['id'] in closed:
                    obj.update(outcome='SUCCESS', reason_codes=['OWNER_CLOSED_WITH_LATER_SUCCESSFUL_RECHECK'])
                    obj['facts'] = {**obj['facts'], 'resolution':closed[row['id']]}
            output[category]['objects'].append(obj)
    except (OSError, ValueError, KeyError, sqlite3.Error, HTTPException):
        for category in ('severe_defects','backup_drills'):
            output[category] = {'availability':'UNAVAILABLE', 'objects':[], 'reason':'ENGINEERING_REGISTRY_UNREADABLE'}
    try:
        from .evidence_index import inspect_index, decode, read_bounded, INDEX
        root = Path(project_root)
        report = inspect_index(root)
        checked = {e['evidence_id']:e for e in report['entries']}
        entries = decode(read_bounded(root/INDEX))
        for e in entries:
            cases = [s for s in e.case_ids if any(t in s.lower() for t in ('contract','compatib','legacy'))]
            if not cases:
                continue
            outcome = _compatibility_outcome(e, checked.get(e.evidence_id, {}), root, cases)
            output['interface_compatibility']['objects'].append(dict(
                id=e.evidence_id, occurred_at=e.started_at, outcome=outcome,
                provenance='ENGINEERING_TEST', api_path='/engineering/evidence/report',
                source_sha256=digest(e.model_dump(mode='json')), reason_codes=[] if outcome!='UNKNOWN' else ['CURRENT_EVIDENCE_INVALID'],
                facts={'case_ids':cases, 'result':e.result, 'code_version':e.code_version,
                       'scope':'RECORDED_COMPATIBILITY_CASES_NOT_PRODUCTION_SLA', 'run_record':e.run_record.model_dump()}))
    except (OSError, ValueError, KeyError, TypeError):
        output['interface_compatibility'] = {'availability':'UNAVAILABLE','objects':[], 'reason':'EVIDENCE_INDEX_UNREADABLE'}
    return output
