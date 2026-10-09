"""Requirement-linked evidence inspection. Never executes recorded commands or approves requirements."""
from __future__ import annotations
import json
import hashlib
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
import xml.etree.ElementTree as ET
from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from scripts.check_evidence import check_record, safe_path, sha, junit_node_id

router = APIRouter()
INDEX = 'docs/engineering/evidence_index.jsonl'
MANIFEST = 'docs/engineering/evidence_index.manifest.json'
HISTORY = 'docs/engineering/evidence_history'
MAX_BYTES = 20 * 1024 * 1024


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Artifact(Strict):
    path: str = Field(min_length=1)
    sha256: str = Field(pattern=r'^[a-f0-9]{64}$')


class Reviewer(Strict):
    identity: str = Field(min_length=1)
    kind: Literal['independent', 'author', 'unreviewed']
    artifact: Artifact | None = None

    @model_validator(mode='after')
    def reviewed(self):
        if self.kind == 'independent' and self.artifact is None:
            raise ValueError('independent reviewer requires a recorded review artifact')
        return self


class Evidence(Strict):
    schema_version: Literal[1] = 1
    evidence_id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,120}$')
    requirement_ids: list[str] = Field(min_length=1)
    case_ids: list[str] = Field(min_length=1)
    code_version: str = Field(pattern=r'^[a-f0-9]{64}$')
    environment: dict = Field(min_length=1)
    data_version: str = Field(min_length=1)
    command: list[str] = Field(min_length=1)
    started_at: str
    result: Literal['PASS', 'FAIL', 'UNVERIFIABLE']
    artifacts: list[Artifact] = Field(min_length=1)
    reviewer: Reviewer
    limitations: list[str] = Field(min_length=1)
    run_record: Artifact

    @field_validator('environment', mode='before')
    @classmethod
    def finite_environment(cls, value):
        json.dumps(value, allow_nan=False)
        return value

    @field_validator('started_at')
    @classmethod
    def actual_time(cls, value):
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if stamp.tzinfo is None or stamp.utcoffset() is None:
            raise ValueError('actual execution timestamp requires timezone')
        return value

    @field_validator('requirement_ids', 'case_ids', 'command', 'limitations')
    @classmethod
    def nonempty(cls, values):
        if any(not isinstance(value, str) or not value.strip() for value in values):
            raise ValueError('empty string is not evidence')
        return values


def strict_json(text):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('duplicate JSON key')
            result[key] = value
        return result
    def invalid(_):
        raise ValueError('nonfinite JSON value')
    try:
        return json.loads(text, object_pairs_hook=unique, parse_constant=invalid)
    except RecursionError as exc:
        raise ValueError('JSON nesting too deep') from exc


def read_bounded(path):
    with path.open('rb') as handle:
        content = handle.read(MAX_BYTES+1)
    if len(content) > MAX_BYTES:
        raise ValueError('evidence metadata too large')
    return content


def decode(content):
    if len(content) > MAX_BYTES:
        raise ValueError('index too large')
    entries = [Evidence.model_validate(strict_json(line)) for line in content.decode('utf-8').splitlines() if line.strip()]
    identifiers = [entry.evidence_id for entry in entries]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError('duplicate evidence ID')
    return entries


def atomic_write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix='.evidence-', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'wb') as handle:
            handle.write(content); handle.flush(); os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def publish_bytes(root, content):
    import hashlib
    entries = decode(content)
    root = Path(root).resolve()
    audit = strict_json(safe_path(root, 'docs/requirements-audit.json').read_text(encoding='utf-8'))
    known = {row['requirement_id'] for row in audit['requirements']}
    if any(requirement not in known for entry in entries for requirement in entry.requirement_ids):
        raise ValueError('unknown requirement')
    for name in (INDEX, MANIFEST, HISTORY):
        current = root
        for part in name.split('/'):
            current = current / part
            if current.is_symlink():
                raise ValueError('publication path cannot be a symlink')
    for entry in entries:
        artifacts = entry.artifacts + [entry.run_record] + ([entry.reviewer.artifact] if entry.reviewer.artifact else [])
        for item in artifacts:
            path = safe_path(root, item.path)
            if not path.is_file():
                raise ValueError('artifact missing: '+item.path)
    checksum = hashlib.sha256(content).hexdigest()
    history = safe_path(root, HISTORY+'/'+checksum+'.jsonl')
    history.parent.mkdir(parents=True, exist_ok=True)
    try:
        with history.open('xb') as handle:
            handle.write(content); handle.flush(); os.fsync(handle.fileno())
    except FileExistsError:
        if history.is_symlink() or history.read_bytes() != content:
            raise ValueError('immutable evidence history damaged')
    manifest = {'schema_version': 1, 'sha256': checksum, 'index': INDEX, 'entries': len(entries)}
    # Two replacements intentionally fail closed on interruption; immutable history permits explicit recovery.
    atomic_write(safe_path(root, INDEX), content)
    atomic_write(safe_path(root, MANIFEST), (json.dumps(manifest, sort_keys=True)+'\n').encode())
    return manifest


def publish_index(root, entries):
    content = ''.join(json.dumps(Evidence.model_validate(item).model_dump(mode='json'), ensure_ascii=False, sort_keys=True)+'\n' for item in entries).encode()
    return publish_bytes(root, content)


def recover_index(root, checksum):
    if not re.fullmatch('[a-f0-9]{64}', checksum):
        raise ValueError('invalid recovery identity')
    path = safe_path(Path(root).resolve(), HISTORY+'/'+checksum+'.jsonl')
    if not path.is_file() or sha(path) != checksum:
        raise ValueError('recovery history missing or damaged')
    return publish_bytes(root, path.read_bytes())


def inspect_index(root):
    root = Path(root).resolve()
    issues, summaries, entries = [], [], []
    requirements = {}
    def issue(code, message, **detail):
        item = {'code': code, 'message': message, **detail}; issues.append(item); return item
    try:
        audit = strict_json(safe_path(root, 'docs/requirements-audit.json').read_text(encoding='utf-8'))
        for row in audit['requirements']:
            if row['requirement_id'] in requirements or row['status'] not in ('implemented','partial','not_implemented','blocked'):
                raise ValueError('invalid matrix')
            requirements[row['requirement_id']] = row['status']
        if not requirements:
            raise ValueError('empty matrix')
    except (OSError, ValueError, KeyError, TypeError):
        issue('REQUIREMENT_MATRIX_INVALID', '需求矩阵缺失、无效或重复')
    index_valid = True
    try:
        index_path = safe_path(root, INDEX)
        manifest_path = safe_path(root, MANIFEST)
        manifest = strict_json(read_bounded(manifest_path))
        if not isinstance(manifest, dict):
            raise ValueError('manifest must be an object')
        content = read_bounded(index_path)
        if manifest.get('schema_version') != 1 or manifest.get('index') != INDEX or hashlib.sha256(content).hexdigest() != manifest.get('sha256'):
            raise ValueError('index hash mismatch')
        entries = decode(content)
        if manifest.get('entries') != len(entries):
            raise ValueError('entry count mismatch')
    except FileNotFoundError:
        index_valid = False; issue('INDEX_MISSING', '证据索引或提交清单不存在，不能视为已验证')
    except (OSError, ValueError, TypeError, KeyError):
        index_valid = False; issue('INDEX_INTEGRITY_INVALID', '索引格式、提交摘要或路径无效')
    coverage = set()
    valid_count = 0
    for entry in entries if index_valid else []:
        local = []
        def invalid(code, message, **detail):
            item = issue(code, message, evidence_id=entry.evidence_id, **detail); local.append(item)
        def check_artifact(artifact):
            try:
                path = safe_path(root, artifact.path)
                if not path.is_file():
                    invalid('ARTIFACT_MISSING', '证据产物路径失效', path=artifact.path); return None
                if sha(path) != artifact.sha256:
                    invalid('ARTIFACT_HASH_MISMATCH', '证据产物摘要不匹配', path=artifact.path); return None
                return path
            except (OSError, ValueError):
                invalid('PATH_UNSAFE', '证据路径越界或不可读取', path=artifact.path); return None
        paths = [check_artifact(item) for item in entry.artifacts]
        if entry.reviewer.artifact:
            check_artifact(entry.reviewer.artifact)
        run_path = check_artifact(entry.run_record)
        for requirement in entry.requirement_ids:
            if requirement not in requirements:
                invalid('UNKNOWN_REQUIREMENT', '证据引用未知需求', requirement_id=requirement)
        if run_path:
            try:
                run = strict_json(read_bounded(run_path))
                if not isinstance(run, dict):
                    raise ValueError('run record must be an object')
                expected_result = 'PASS' if run.get('exit_code') == 0 else 'FAIL'
                if (entry.code_version != run['source_sha256'] or entry.environment != run['environment']
                    or entry.command != run['command'] or entry.started_at != run['started_at'] or entry.result != expected_result
                    or entry.data_version != run.get('data_version')):
                    invalid('RUN_RECORD_MISMATCH', '索引与实际运行时间、源码、环境、数据范围、命令或结果不一致')
                if 'data_version' not in run or 'data_inputs' not in run:
                    invalid('DATA_VERSION_UNVERIFIABLE', '旧运行记录未固定实际输入版本，不能支持当前完成声明')
                checked = check_record(run_path, root)
                if checked['status'] != 'PASS':
                    code = 'EVIDENCE_STALE' if any(error.startswith(('files:', 'dependency_locks:', 'source_')) for error in checked.get('errors', [])) else 'RUN_EVIDENCE_INVALID'
                    invalid(code, '运行证据不是当前完整有效的通过证据', details=checked)
            except (OSError, ValueError, KeyError, TypeError):
                invalid('RUN_RECORD_INVALID', '运行记录无法核验')
        test_cases = [case for case in entry.case_ids if case.startswith('tests/')]
        if test_cases:
            passed = set()
            for path in paths:
                if path and path.suffix == '.xml':
                    try:
                        if path.stat().st_size > MAX_BYTES:
                            raise ValueError('JUnit too large')
                        tree = ET.fromstring(path.read_bytes())
                        for case in tree.iter('testcase'):
                            if not any(case.find(tag) is not None for tag in ('failure', 'error', 'skipped')):
                                passed.add(junit_node_id(case.attrib.get('classname', ''),case.attrib.get('name', ''),root))
                    except (OSError, ValueError, ET.ParseError):
                        invalid('TEST_ARTIFACT_INVALID', 'JUnit测试结果不可读', path=str(path.relative_to(root)))
            if not set(test_cases).issubset(passed):
                invalid('CASE_NOT_PASSED', '关联用例没有对应的实际通过结果', case_ids=sorted(set(test_cases)-passed))
        if entry.result != 'PASS':
            invalid('EVIDENCE_NOT_PASS', '本条实际结果不是通过，不支持完成声明')
        integrity = 'FAIL' if local else 'PASS'
        if not local:
            valid_count += 1
            if entry.reviewer.kind == 'independent':
                coverage.update(entry.requirement_ids)
        summaries.append({'evidence_id': entry.evidence_id, 'requirement_ids': entry.requirement_ids,
            'result': entry.result, 'integrity_status': integrity, 'issues': local})
    for requirement, status in requirements.items():
        if status == 'implemented' and requirement not in coverage:
            issue('COMPLETED_WITHOUT_VALID_EVIDENCE', '已完成需求缺少当前有效、记录独立复核的通过证据', requirement_id=requirement)
    if index_valid and not entries:
        issue('NO_EVIDENCE', '索引为空，不能视为已验证')
    unknown_codes = {'INDEX_MISSING', 'NO_EVIDENCE'}
    status = 'FAIL' if any(item['code'] not in unknown_codes for item in issues) else ('UNVERIFIABLE' if issues else 'PASS')
    return {'status': status, 'checked_at': datetime.now(timezone.utc).isoformat(),
        'summary': {'requirements_total': len(requirements), 'completed_requirements': sum(s=='implemented' for s in requirements.values()),
            'evidence_total': len(entries), 'valid_evidence': valid_count, 'issue_count': len(issues)},
        'issues': issues, 'entries': summaries,
        'scope': '机器核验记录、当前源码、依赖锁、产物和完成声明的一致性；不自动批准需求',
        'limitations': ['复核身份与结论为具名记录，不是身份认证或电子签名', '测试通过不证明真实市场数据、模型服务、Windows部署或前向观察完成', '历史证据可保留但不能冒充当前版本通过']}


def markdown_report(report):
    lines = ['# 项目证据核验报告', '', '状态：'+report['status'], '', '实际核验时间：'+report['checked_at'], '',
        '证据条数：'+str(report['summary']['evidence_total']), '有效证据：'+str(report['summary']['valid_evidence']),
        '问题数量：'+str(report['summary']['issue_count']), '', report['scope'], '', '## 不一致项', '']
    for item in report['issues']:
        lines.append('- '+item['code']+' · '+item.get('requirement_id', item.get('evidence_id', '索引'))+'：'+item['message'])
    if not report['issues']:
        lines.append('未发现本检查范围内的不一致；不等于全项目验收通过。')
    lines.extend(['', '## 已核验记录', ''])
    for item in report['entries']:
        lines.append('- '+item['evidence_id']+'：'+item['integrity_status']+'；关联 '+', '.join(item['requirement_ids']))
    lines.extend(['', '## 未验证与限制', '']+['- '+text for text in report['limitations']])
    return '\n'.join(lines)+'\n'


def project_root(request):
    return Path(getattr(request.app.state, 'project_root', Path(__file__).resolve().parents[2]))


@router.get('/engineering/evidence/report')
def evidence_report(request: Request, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    return inspect_index(project_root(request))


@router.get('/engineering/evidence/report/download')
def evidence_download(request: Request):
    return Response(markdown_report(inspect_index(project_root(request))), media_type='text/markdown; charset=utf-8',
        headers={'Content-Disposition': 'attachment; filename="evidence-report.md"', 'Cache-Control': 'no-store'})
