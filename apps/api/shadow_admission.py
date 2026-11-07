"""Mandatory synthetic runtime admission, never a real-forward authorization.

Caller must hold the existing business write transaction at mutation boundaries.
No caller-supplied offline report or readiness flag is an admission credential.
"""
from fastapi import HTTPException

# Includes the selected snapshot, not just its ancestors. No partial traversal
# may grant admission; this is a software work budget, not a license decision.
MAX_PAGED_SNAPSHOTS = 256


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
    Every inherited paging generation must retain its original receipt and
    governance binding; a fresh EXTEND cannot reauthorize an older generation.
    Metadata/raw-byte checks only: never decode protected research rows here.
    """
    return admit_snapshots(var, [identifier])[0]


def admit_snapshots(var, identifiers):
    """Batch checks within the caller's existing business write transaction.

    Reuse only successful single-snapshot checks within this call. Every root
    still walks ALL edges with its own cycle/depth guard. Nothing is cached
    across requests, compute/publication phases, or exposed as an admission flag.
    """
    checked = {}

    def visit(identifier):
        root, expected, visited = None, None, set()
        for _ in range(MAX_PAGED_SNAPSHOTS):
            if identifier in visited:
                reject('SHADOW_PAGED_ANCESTRY_CYCLE')
            visited.add(identifier)
            if identifier not in checked:
                meta = _admit_one_snapshot(var, identifier)
                if meta.get('id') != identifier:
                    reject('SHADOW_PAGED_PARENT_BINDING_MISMATCH')
                checked[identifier] = meta
            meta = checked[identifier]
            lineage = meta.get('paged_ingestion_lineage')
            if expected and (not lineage or meta['content_sha256'] != expected['sha256']
                    or any(lineage.get(k) != expected[k] for k in
                           ('source_version_id', 'source_sha256', 'scope_id', 'reference_sha256'))):
                reject('SHADOW_PAGED_PARENT_BINDING_MISMATCH')
            if root is None:
                root = meta
            if not lineage or lineage.get('parent_dataset_id') is None:
                return root
            expected = {'sha256': lineage['parent_sha256'], **{k: lineage[k] for k in
                ('source_version_id', 'source_sha256', 'scope_id', 'reference_sha256')}}
            identifier = lineage['parent_dataset_id']
        reject('SHADOW_PAGED_ANCESTRY_BUDGET')

    return [visit(identifier) for identifier in identifiers]


def _admit_one_snapshot(var, identifier):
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
        if (meta.get('parent_dataset_id') != lineage.get('parent_dataset_id')
                or lineage.get('parent_dataset_id') != run['spec'].get('parent_dataset_id')
                or (run['spec']['run_kind'] == 'INITIAL') != (lineage.get('parent_dataset_id') is None)):
            reject('SHADOW_PAGED_PARENT_BINDING_MISMATCH')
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
