"""Generate explicit user declarations, never data rights or provider receipts."""
import json
import os
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from .core import digest
from .data import aware
from .sample_inspection import Declaration,inspect_sample,SampleCheckFailed
from .offline_research import HistoricalPermission
from .release_runtime import safe_directory
from .workbench_writer import owner_session,WriterUnavailable


class DeclarationForm(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    sample:str=Field(min_length=1)
    reference:str=Field(min_length=1)
    license:str=Field(min_length=1)
    output_directory:str=Field(min_length=1)
    source_id:str=Field(min_length=1,max_length=200)
    format:Literal['csv','json']
    volume:Literal['shares','lots']
    amount:Literal['CNY','THOUSAND_CNY']
    valid_from:str
    valid_until:str
    sample_check_confirmed:bool
    local_research_confirmed:bool


def generate(values):
    form=DeclarationForm.model_validate(values)
    if not form.sample_check_confirmed or not form.local_research_confirmed:
        raise ValueError('DECLARATION_PERMISSION_REQUIRED')
    if not form.source_id.strip():raise ValueError('DECLARATION_SOURCE_REQUIRED')
    start,end=aware(form.valid_from),aware(form.valid_until)
    if start>=end:raise ValueError('DECLARATION_TIME_RANGE')
    output=safe_directory(Path(form.output_directory).absolute())
    if output.exists() or output.is_symlink():raise ValueError('DECLARATION_DIRECTORY_EXISTS')
    if not output.parent.is_dir():raise ValueError('OUTPUT_DIRECTORY_REQUIRED')
    opening_owner=owner_session(output.parent)
    raw={}
    for key,limit in [('sample',5*1024*1024),('reference',4*1024*1024),('license',1024*1024)]:
        path=Path(getattr(form,key))
        if not path.is_file():raise ValueError('INPUT_FILE_REQUIRED')
        with path.open('rb') as handle:content=handle.read(limit+1)
        if not 0<len(content)<=limit:raise ValueError('INPUT_SIZE')
        raw[key]=content
    if not raw['license'].strip():raise ValueError('HISTORICAL_LICENSE_EVIDENCE_EMPTY')
    units={'volume':form.volume,'amount':form.amount,'price':'CNY_PER_SHARE'}
    if form.volume=='lots':units['shares_per_lot']=100
    declaration=Declaration.model_validate({'source_id':form.source_id,'synthetic':False,'format':form.format,
        'units':units,'sample_sha256':digest(raw['sample']),'reference_sha256':digest(raw['reference']),
        'license_evidence_sha256':digest(raw['license']),'permission_assertion':'USER_DECLARED_SAMPLE_CHECK_PERMISSION',
        'permission_scope':'OFFLINE_SAMPLE_CHECK','valid_from':form.valid_from,'valid_until':form.valid_until}).model_dump(mode='json',exclude_none=True)
    permission=HistoricalPermission.model_validate({'assertion':'USER_DECLARED_HISTORICAL_RESEARCH_PERMISSION',
        'scope':'LOCAL_BACKTEST_ONLY','source_id':form.source_id,'license_evidence_sha256':digest(raw['license']),
        'valid_from':form.valid_from,'valid_until':form.valid_until}).model_dump(mode='json')
    checked=inspect_sample(raw['sample'],raw['reference'],raw['license'],declaration)
    if not checked['offline_checks_passed']:raise SampleCheckFailed(checked['errors'],'DECLARATION_SAMPLE_REJECTED')
    if owner_session(output.parent)!=opening_owner:raise WriterUnavailable('DECLARATION_OWNER_CHANGED')
    output.mkdir(mode=0o700)  # Exclusive; even an existing empty directory is refused.
    identity=output.stat(follow_symlinks=False)
    def check():
        safe_directory(output)
        current=output.stat(follow_symlinks=False)
        if (current.st_dev,current.st_ino)!=(identity.st_dev,identity.st_ino) or owner_session(output)!=opening_owner:
            raise WriterUnavailable('DECLARATION_DIRECTORY_CHANGED')
    # Partial failures are retained in this new directory, never deleted or adopted.
    for name,value in [('declaration.json',declaration),('research-permission.json',permission)]:
        check()
        fd=os.open(output/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,'O_NOFOLLOW',0),0o600)
        with os.fdopen(fd,'wb') as handle:
            handle.write((json.dumps(value,ensure_ascii=False,indent=2)+'\n').encode());handle.flush();os.fsync(handle.fileno())
    check()
    return {'declaration':str(output/'declaration.json'),'permission':str(output/'research-permission.json'),
            'permission_status':'USER_DECLARATION_NOT_INDEPENDENTLY_VERIFIED','license_authorized':False,
            'effective_forward_days':0,'live_enabled':False}
