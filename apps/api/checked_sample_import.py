"""Explicit self-authored synthetic research import after local sample checks.

An offline inspection is never a research permission or forward receipt.
The existing raw and normalization APIs remain the publication authority.
"""
import base64
import json
from typing import Literal
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from . import sample_inspection as inspection, raw_inputs, reference_data
from .core import digest

router = APIRouter()
LICENSE_PREFIX = 'SELF_AUTHORED_SYNTHETIC_RESEARCH; evidence-sha256='


class CheckedImport(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1, max_length=120)
    sample_base64: str = Field(max_length=6990508)
    reference_base64: str = Field(max_length=5592408)
    license_evidence_base64: str = Field(max_length=1398104)
    declaration: inspection.Declaration
    research_permission: Literal['SELF_AUTHORED_SYNTHETIC_RESEARCH']


@router.post('/data/checked-sample-imports', status_code=201)
def import_checked(body: CheckedImport, request: Request):
    declaration = body.declaration.model_dump(mode='json', exclude_none=True)
    if len(json.dumps(declaration,ensure_ascii=False).encode())>65536:
        raise HTTPException(413, {'code':'CHECKED_DECLARATION_SIZE_LIMIT'})
    raw_inputs.raw_folder(request.app.state.var_dir)
    if not body.declaration.source_id.strip():
        raise HTTPException(422, {'code':'CHECKED_IMPORT_SOURCE_REQUIRED'})
    if body.declaration.synthetic is not True:
        raise HTTPException(409, {'code':'CHECKED_IMPORT_SYNTHETIC_ONLY'})
    try:
        sample, reference, license_bytes = [base64.b64decode(s, validate=True) for s in
            (body.sample_base64, body.reference_base64, body.license_evidence_base64)]
    except ValueError:
        raise HTTPException(422, {'code':'INVALID_BASE64'})
    report = inspection.inspect_sample(sample, reference, license_bytes, declaration)
    if not report['offline_checks_passed']:
        raise HTTPException(422, {'code':'CHECKED_SAMPLE_REJECTED',
            'message':'样本检查未通过：'+', '.join(report['errors'])})
    # Retain the exact evidence and declaration before publishing. These are
    # user declarations, not independently verified licenses or provider receipts.
    # Check the evidence reader's capacity before any registered object is created.
    provisional = {'declaration':declaration,'research_permission':body.research_permission,
        'reference_version_id':'ref_'+'0'*24,'license_evidence_base64':body.license_evidence_base64}
    if len(json.dumps(provisional,sort_keys=True,ensure_ascii=False).encode())>2*1024*1024:
        raise HTTPException(413, {'code':'CHECKED_EVIDENCE_SIZE_LIMIT'})
    ref = reference_data.import_reference(reference_data.ReferenceImport.model_validate(
        inspection.strict_json(reference)), request)
    evidence = {'declaration':declaration,'research_permission':body.research_permission,
        'reference_version_id':ref['id'],
        'license_evidence_base64':body.license_evidence_base64}
    evidence_bytes = json.dumps(evidence, sort_keys=True, ensure_ascii=False).encode()
    evidence_sha = digest(evidence_bytes)
    raw_inputs.retain_bytes(request.app.state.var_dir, evidence_sha, evidence_bytes)
    raw_inputs.retain_bytes(request.app.state.var_dir, declaration['reference_sha256'], reference)
    raw = raw_inputs.upload_raw(raw_inputs.RawUpload(file_name='checked-sample.'+declaration['format'],
        format=declaration['format'], content_base64=body.sample_base64,
        source=declaration['source_id'], license=LICENSE_PREFIX+evidence_sha,
        synthetic=True), request)
    result = raw_inputs.normalize(raw_inputs.NormalizeRequest(raw_file_id=raw['id'],name=body.name,
        reference_version_id=ref['id'],units=body.declaration.units), request)
    return {'dataset_id':result['dataset_id'],'normalization_id':result['id'],
        'raw_file_id':raw['id'],'reference_version_id':ref['id'],'evidence_sha256':evidence_sha,
        'duplicate':result['duplicate'],'published':True,'synthetic':True,
        'permission_status':'SELF_AUTHORED_DECLARATION_NOT_VERIFIED_LICENSE',
        'license_authorized':False,'real_shadow_start':'BLOCKED','effective_day_increment':0,
        'next':{'dataset':'/api/v1/datasets/'+result['dataset_id'],
            'accounts':'/api/v1/shadow-accounts','runs':'/api/v1/shadow-runs',
            'reports':'/api/v1/shadow-reports'}}


def verify_checked_snapshot(var, meta):
    """Recheck this import's retained declarations at every runtime admission."""
    def read(sha, limit):
        return raw_inputs.read_blob(var,sha,limit)
    try:
        raw_inputs.verify_dataset_lineage(var,meta)
        raw, sample=raw_inputs.raw_content(var,meta['normalization_lineage']['raw_file_id'])
        if raw['license']!=meta['license'] or raw['source']!=meta['source']:raise ValueError('source')
        evidence=inspection.strict_json(read(meta['license'][len(LICENSE_PREFIX):],2*1024*1024))
        if evidence['research_permission']!='SELF_AUTHORED_SYNTHETIC_RESEARCH':raise ValueError('permission')
        declaration=inspection.Declaration.model_validate(evidence['declaration'])
        if not declaration.synthetic or declaration.source_id!=raw['source']:raise ValueError('source')
        lineage=meta['normalization_lineage']
        if (lineage['units']!=declaration.units.model_dump(mode='json',exclude_none=True)
                or lineage['reference_version_id']!=evidence['reference_version_id']
                or meta['reference_version_id']!=evidence['reference_version_id']
                or raw['format']!=declaration.format):raise ValueError('normalization binding')
        report=inspection.inspect_sample(sample,read(declaration.reference_sha256,4*1024*1024),
            base64.b64decode(evidence['license_evidence_base64'],validate=True),evidence['declaration'])
        if not report['offline_checks_passed']:raise ValueError('inspection')
    except (ValueError,TypeError,KeyError,OSError,HTTPException):
        raise HTTPException(409,{'code':'CHECKED_SAMPLE_EVIDENCE_UNAVAILABLE',
            'message':'合成样本来源或研究许可声明不可核验，停止模拟运行'})
