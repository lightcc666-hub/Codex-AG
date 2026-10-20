"""Candidate3 tiny targeted preflight; no recovery or old round-budget reuse."""
from common import *
def prepare(b,name,attempt,planned,free):
    if name!='round1':raise ValueError('Candidate3 targeted preflight uses round1 label only')
    origin=b['preflight_accounting_origin_free_bytes'];used=max(0,origin-free['/workspace'])
    if used+planned>b['preflight_increment_limit_bytes']:raise RuntimeError('Candidate3 cumulative32MiB preflight allocation unavailable')
    marker={'origin_free_bytes':origin,'attempt':attempt,'planned_bytes':planned,'approval_sha256':verify_approval(),'budget_sha256':metadata_hash(str(BUDGET_PATH.relative_to(ROOT))),'opened_at':stamp()}
    write_new(Path(b['runtime_root'])/'candidate-3-preflight-accounting'/(attempt+'.json'),marker)
    return marker
def monitor(b,marker,free):
    if max(0,marker['origin_free_bytes']-free['/workspace'])>b['preflight_increment_limit_bytes']:raise RuntimeError('Candidate3 cumulative32MiB preflight cap exceeded')
