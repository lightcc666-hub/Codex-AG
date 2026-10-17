"""Versioned local ridge research parameters; never changes live permissions or old runs."""
from __future__ import annotations
import json
import re
from decimal import Decimal
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictStr
from .core import database, db, digest, now, uid
from .versioning import current_version, require_version, advance_version

router=APIRouter()
PARAMETERS=('factors','lookback','horizon','candidate_alphas','max_rows','max_seconds')
UNITS={'factors':'预审因子（逗号分隔）','lookback':'快照交易日','horizon':'交易日','candidate_alphas':'有限 alpha 网格（逗号分隔）','max_rows':'输入行','max_seconds':'墙钟秒'}

def reject(code,message,status=422):raise HTTPException(status,{'code':code,'message':message})
def init_db(var_dir):
    with database(var_dir) as c:
        c.executescript('''CREATE TABLE IF NOT EXISTS model_config_drafts(id TEXT PRIMARY KEY,payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS model_config_versions(id TEXT PRIMARY KEY,payload TEXT NOT NULL,sha256 TEXT NOT NULL);
        CREATE TRIGGER IF NOT EXISTS model_config_no_update BEFORE UPDATE ON model_config_versions BEGIN SELECT RAISE(ABORT,'published configurations are immutable'); END;
        CREATE TRIGGER IF NOT EXISTS model_config_no_delete BEFORE DELETE ON model_config_versions BEGIN SELECT RAISE(ABORT,'published configurations are immutable'); END;''')

def parse_input(raw):
    from .models import ModelExperiment
    if set(raw)!=set(PARAMETERS):reject('CONFIG_FIELDS','必须明确提供全部本地模型参数；未知字段不接受')
    if any(not isinstance(value,str) or not value.strip() or len(value)>500 for value in raw.values()):reject('CONFIG_EMPTY_VALUE','关键参数必须为非空文本，空值不能替代为零')
    values={}
    for key in ('lookback','horizon','max_rows','max_seconds'):
        if not re.fullmatch(r'[0-9]{1,6}',raw[key]):reject('CONFIG_INTEGER','交易日和资源上限必须为明确整数')
        values[key]=int(raw[key])
    try:
        values['factors']=[v.strip() for v in raw['factors'].split(',')]
        numbers=[Decimal(v.strip()) for v in raw['candidate_alphas'].split(',')]
        if any(not v.is_finite() for v in numbers):raise ValueError()
        values['candidate_alphas']=[float(v) for v in numbers]
        return ModelExperiment.model_validate({'name':'配置校验','dataset_id':'ds_'+'0'*24,**values}).model_dump(include=set(PARAMETERS))
    except (ValueError,ArithmeticError):reject('CONFIG_RANGE','因子、候选网格、交易日或资源上限不符合本地模型约束')

def read_version(c,identifier):
    row=c.execute('SELECT * FROM model_config_versions WHERE id=?',(identifier,)).fetchone()
    if row is None:reject('CONFIG_VERSION_NOT_FOUND','发布配置版本不存在',404)
    value=json.loads(row['payload'])
    if digest(value)!=row['sha256']:reject('CONFIG_INTEGRITY','发布配置摘要不一致，禁止用于实验',409)
    if value.get('schema_version')!='local-ridge-config-v1' or value.get('scope')!='local_model_research_only':reject('CONFIG_SCHEMA_UNSUPPORTED','配置模式或作用域不兼容，请迁移配置或明确选择兼容的历史版本',409)
    if parse_input(value['raw_input'])!=value['parsed']:reject('CONFIG_PARSED_MISMATCH','配置原始输入与解析参数不一致，禁止用于实验',409)
    return {**value,'sha256':row['sha256']}

def get_version(var_dir,identifier):
    with database(var_dir) as c:return read_version(c,identifier)

def read_draft(c,identifier):
    row=c.execute('SELECT payload FROM model_config_drafts WHERE id=?',(identifier,)).fetchone()
    if row is None:reject('CONFIG_DRAFT_NOT_FOUND','配置草稿不存在',404)
    return {**json.loads(row[0]),'version':current_version(c,'model-config:'+identifier)}

class DraftCreate(BaseModel):
    model_config=ConfigDict(extra='forbid')
    name:str=Field(min_length=1,max_length=120)
    raw_input:dict[str,StrictStr]|None=None
    base_version_id:str|None=None
class DraftUpdate(DraftCreate):
    expected_version:int=Field(ge=0,strict=True)
class Publish(BaseModel):
    model_config=ConfigDict(extra='forbid')
    expected_version:int=Field(ge=0,strict=True)
    preview_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')

def make_payload(body,c):
    base=read_version(c,body.base_version_id) if body.base_version_id else None
    raw=body.raw_input if body.raw_input is not None else base['raw_input'] if base else None
    if raw is None:reject('CONFIG_INPUT_REQUIRED','新草稿需要完整原始参数，或明确选择已发布版本作为回退起点')
    return {'name':body.name,'raw_input':raw,'parsed':parse_input(raw),'base_version_id':body.base_version_id,'schema_version':'local-ridge-config-v1','scope':'local_model_research_only','units':UNITS}

@router.get('/model-configs/drafts')
def drafts(request:Request):
    with db(request) as c:return {'items':[read_draft(c,row[0]) for row in c.execute('SELECT id FROM model_config_drafts ORDER BY rowid DESC')]}
@router.post('/model-configs/drafts',status_code=201)
def create_draft(body:DraftCreate,request:Request):
    with db(request) as c:
        identifier=uid('mcd');value={**make_payload(body,c),'id':identifier,'created_at':now(),'updated_at':now()}
        current_version(c,'model-config:'+identifier)
        c.execute('INSERT INTO model_config_drafts VALUES(?,?)',(identifier,json.dumps(value,ensure_ascii=False)));advance_version(c,'model-config:'+identifier,0)
        return read_draft(c,identifier)
@router.get('/model-configs/drafts/{identifier}')
def draft_detail(identifier:str,request:Request):
    with db(request) as c:return read_draft(c,identifier)
@router.put('/model-configs/drafts/{identifier}')
def update_draft(identifier:str,body:DraftUpdate,request:Request):
    with db(request) as c:
        old=read_draft(c,identifier);revision=require_version(c,'model-config:'+identifier,request,body.expected_version,{'name':old['name'],**old['raw_input'],'updated_at':old['updated_at']},{'name':body.name,**(body.raw_input or {})},'local_model_config')
        value={**old,**make_payload(body,c),'updated_at':now()};value.pop('version',None)
        c.execute('UPDATE model_config_drafts SET payload=? WHERE id=?',(json.dumps(value,ensure_ascii=False),identifier));advance_version(c,'model-config:'+identifier,revision)
        return read_draft(c,identifier)

def preview(c,identifier):
    draft=read_draft(c,identifier);base=read_version(c,draft['base_version_id']) if draft['base_version_id'] else None
    difference=[{'field':field,'unit':UNITS[field],'raw_input':draft['raw_input'][field],'parsed':draft['parsed'][field],'previous':base['parsed'][field] if base else None,'changed':not base or base['parsed'][field]!=draft['parsed'][field]} for field in PARAMETERS]
    value={'draft':draft,'base_version_id':draft['base_version_id'],'diff':difference,'scope':'local_model_research_only','limitations':['仅本地岭回归；不覆盖数据处理、实时风控或付费模型','货币政策由独立预算快照约束；不扩大实盘或资金权限']}
    return {**value,'preview_sha256':digest(value)}
@router.get('/model-configs/drafts/{identifier}/preview')
def preview_draft(identifier:str,request:Request):
    with db(request) as c:return preview(c,identifier)
@router.post('/model-configs/drafts/{identifier}/publish',status_code=201)
def publish_draft(identifier:str,body:Publish,request:Request):
    with db(request) as c:
        draft=read_draft(c,identifier);revision=require_version(c,'model-config:'+identifier,request,body.expected_version,{'name':draft['name']},{},'local_model_config')
        review=preview(c,identifier)
        if review['preview_sha256']!=body.preview_sha256:reject('CONFIG_PREVIEW_STALE','差异预览与当前草稿不一致，请重新核对后发布',409)
        parsed=parse_input(draft['raw_input'])
        value={k:v for k,v in draft.items() if k not in ('id','version')}
        value.update(id=uid('mcv'),draft_id=identifier,draft_version=revision,parsed=parsed,published_at=now(),published_by=getattr(request.state,'actor','unknown'),preview_sha256=body.preview_sha256)
        checksum=digest(value);c.execute('INSERT INTO model_config_versions VALUES(?,?,?)',(value['id'],json.dumps(value,ensure_ascii=False),checksum))
        advance_version(c,'model-config:'+identifier,revision)
        return {**value,'sha256':checksum}
@router.get('/model-configs/versions')
def versions(request:Request):
    with db(request) as c:return {'items':[read_version(c,row[0]) for row in c.execute('SELECT id FROM model_config_versions ORDER BY rowid DESC')]}
@router.get('/model-configs/versions/{identifier}')
def version_detail(identifier:str,request:Request):
    return get_version(request.app.state.var_dir,identifier)
