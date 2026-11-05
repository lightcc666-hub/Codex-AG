"""Mandatory synthetic runtime admission, never a real-forward authorization.

Caller must hold the existing business write transaction at mutation boundaries.
No caller-supplied offline report or readiness flag is an admission credential.
"""
from fastapi import HTTPException


def reject(code):
    raise HTTPException(409, {'code':code,'message':'合成运行准入未通过；真实观察及实盘保持关闭'})


def require_synthetic_account(content):
    if (content.get('mode') not in ('BACKFILL','SYNTHETIC_SHADOW')
            or content.get('synthetic') is not True
            or content.get('real_forward_verified') is not False
            or content.get('live_enabled') is not False):
        reject('SHADOW_ACCOUNT_ADMISSION_REJECTED')


def require_synthetic_result(result):
    if (result.get('synthetic') is not True or result.get('live_authorized') is not False
            or type(result.get('effective_forward_days')) is not int
            or result['effective_forward_days'] != 0
            or result.get('mode') not in ('BACKFILL','SYNTHETIC_SHADOW')):
        reject('SHADOW_REAL_CREDIT_FORBIDDEN')


def admit_snapshot(var, identifier):
    """Re-read retained metadata/source/receipt bytes; no reusable grant issued.

    Legacy manual synthetic imports remain declared local fixtures, not licensed
    forward feeds. Paged inputs require their exact self-authored fixture license
    and unchanged governance event; revoke+restore cannot revive an old run.
    """
    from .data import get_dataset_manifest
    from . import data_continuity as paging, raw_inputs
    from .core import digest
    meta = get_dataset_manifest(var, identifier)
    if meta.get('synthetic') is not True:
        reject('SHADOW_SYNTHETIC_ONLY')
    license_text = meta.get('license')
    if not isinstance(license_text, str) or not license_text.strip() or license_text.strip().upper() in ('UNKNOWN','UNVERIFIED','NONE'):
        reject('SHADOW_LICENSE_DECLARATION_REQUIRED')
    from .checked_sample_import import LICENSE_PREFIX, verify_checked_snapshot
    if license_text.startswith(LICENSE_PREFIX):
        verify_checked_snapshot(var, meta)
    lineage = meta.get('paged_ingestion_lineage')
    if lineage:
        run = paging.get_run(var, lineage['run_id'])
        source = paging.eligible(var, run)
        spec = source['spec']
        if (spec.get('synthetic') is not True or spec.get('mode') != 'SYNTHETIC_PAGED'
                or spec.get('purpose') != 'LOCAL_RESEARCH'
                or spec.get('license') != 'synthetic-engineering-only'
                or license_text != spec['license']):
            reject('SHADOW_SYNTHETIC_SOURCE_LICENSE_REQUIRED')
        paging.verify_dataset_lineage(var, meta)
        for receipt in paging.collect_receipts(var, run):
            raw, content = raw_inputs.raw_content(var, receipt['raw_file_id'])
            plan=run['spec']['pages'][receipt['sequence']]
            expected={'file_name':f'{run["id"]}-{receipt["sequence"]}.{plan["format"]}',
                'format':plan['format'],'source':spec['source'],'license':spec['license'],
                'synthetic':True,'raw_sha256':receipt['raw_sha256']}
            if digest(content) != receipt['raw_sha256'] or raw['declaration'] != expected:
                reject('SHADOW_RAW_RECEIPT_BINDING_MISMATCH')
            paging.blob(var, receipt['normalized_blob_sha256'])
    return meta
