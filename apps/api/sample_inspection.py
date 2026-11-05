"""No-publication local sample check using the real import normalizer/calendar.

Evidence bytes authenticate only the declared file digest, never license rights.
Local inspection time is not a provider receipt or a historical forward arrival.
"""
from datetime import datetime, timezone
from typing import Literal
import json
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from fastapi import HTTPException
from . import data, raw_normalization as normalizer
from .reference_data import ReferenceImport, bind_rows
from .core import digest


class Declaration(BaseModel):
    model_config=ConfigDict(extra='forbid')
    source_id:str=Field(min_length=1,max_length=200)
    synthetic:bool=Field(strict=True)
    format:Literal['csv','json']
    units:normalizer.Units
    sample_sha256:str=Field(pattern='^[a-f0-9]{64}$')
    reference_sha256:str=Field(pattern='^[a-f0-9]{64}$')
    license_evidence_sha256:str=Field(pattern='^[a-f0-9]{64}$')
    permission_assertion:Literal['SELF_AUTHORED_SYNTHETIC','USER_DECLARED_SAMPLE_CHECK_PERMISSION','UNKNOWN']
    permission_scope:Literal['OFFLINE_SAMPLE_CHECK']
    valid_from:str
    valid_until:str


def strict_json(raw):
    def unique(pairs):
        result={}
        for k,v in pairs:
            if k in result:raise ValueError('DUPLICATE_JSON_KEY')
            result[k]=v
        return result
    def nonfinite(_):raise ValueError('NONFINITE_JSON')
    return json.loads(raw,object_pairs_hook=unique,parse_constant=nonfinite)


def inspect_sample(content,reference_bytes,license_bytes,declaration):
    received=datetime.now(timezone.utc).isoformat()
    errors=[];summary=None;bindings=None
    def require(ok,code):
        if not ok:raise ValueError(code)
    try:
        spec=Declaration.model_validate(declaration)
        require(0<len(content)<=5*1024*1024 and 0<len(reference_bytes)<=4*1024*1024
            and 0<len(license_bytes)<=1024*1024,'SAMPLE_INPUT_SIZE')
        require(spec.permission_assertion!='UNKNOWN','SAMPLE_PERMISSION_MISSING')
        require(spec.synthetic==(spec.permission_assertion=='SELF_AUTHORED_SYNTHETIC'),'SAMPLE_PERMISSION_SCOPE_MISMATCH')
        require(data.aware(spec.valid_from)<=data.aware(received)<=data.aware(spec.valid_until),'SAMPLE_PERMISSION_EXPIRED_OR_NOT_YET_VALID')
        for raw,expected,code in [(content,spec.sample_sha256,'SAMPLE_DIGEST_MISMATCH'),
            (reference_bytes,spec.reference_sha256,'REFERENCE_DIGEST_MISMATCH'),
            (license_bytes,spec.license_evidence_sha256,'LICENSE_EVIDENCE_DIGEST_MISMATCH')]:
            require(digest(raw)==expected,code)
        reference=ReferenceImport.model_validate(strict_json(reference_bytes)).model_dump(mode='json')
        require(reference['synthetic']==spec.synthetic,'SAMPLE_REFERENCE_SYNTHETIC_MISMATCH')
        require(reference['license'].strip().upper() not in ('','UNKNOWN','UNVERIFIED','NONE'),'REFERENCE_LICENSE_DECLARATION_MISSING')
        ref_hash=digest(reference)
        # Local-only identity; never inserted into the application's registry.
        reference.update(id='local_reference_'+ref_hash[:24],content_sha256=ref_hash,created_at=received)
        normalized=normalizer.normalize_bytes(content,spec.format,spec.units,received)
        rows,quality=data.canonical_rows([data.DailyBar.model_validate(r) for r in normalized],received)
        if quality['status']!='PASS':
            errors.extend(sorted({i['code'] for i in quality['issues']}))
            raise ValueError('SAMPLE_DATA_QUALITY_FAILED')
        rows,quality=bind_rows(rows,quality,reference,spec.synthetic)
        if quality['status']!='PASS':
            errors.extend(sorted({i['code'] for i in quality['issues']}))
        else:
            summary={'rows':len(rows),'symbols':sorted({r['symbol'] for r in rows}),
                'start_date':min(r['date'] for r in rows),'end_date':max(r['date'] for r in rows),
                'unit_factors':normalizer.factors(spec.units),'normalized_rows_sha256':digest(rows),
                'available_at_min':min((r['available_at'] for r in rows),key=data.aware),
                'available_at_max':max((r['available_at'] for r in rows),key=data.aware),
                'ingestion_time_policy':'CLIENT_INGESTED_AT_REPLACED_BY_LOCAL_INSPECTION_TIME'}
            bindings={'source_id':spec.source_id,'sample_sha256':digest(content),
                'reference_file_sha256':digest(reference_bytes),'license_evidence_sha256':digest(license_bytes),
                'declaration_sha256':digest(spec.model_dump(mode='json')),'local_received_at':received}
    except HTTPException as exc:
        errors.append(exc.detail.get('code','SAMPLE_IMPORT_REJECTED') if isinstance(exc.detail,dict) else 'SAMPLE_IMPORT_REJECTED')
    except ValidationError:
        errors.append('SAMPLE_CONTRACT_INVALID')
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError) as exc:
        code=str(exc)
        errors.append(code if code.isupper() and len(code)<100 else 'SAMPLE_CONTRACT_INVALID')
    if errors:summary=bindings=None
    return {'schema_version':'offline-sample-inspection-v1','offline_checks_passed':not errors,
        'errors':sorted(set(errors)),'summary':summary,'bindings':bindings,
        'inspection_received_at':received,'receipt_authority':'LOCAL_FILE_INSPECTION_NOT_PROVIDER_RECEIPT',
        'permission_status':'UNVERIFIED_DECLARATION_ONLY','license_authorized':False,
        'published':False,'real_shadow_start':'BLOCKED','effective_day_increment':0,'live_permission':False}
