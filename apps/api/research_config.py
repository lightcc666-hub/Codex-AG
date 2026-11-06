"""Versioned daily research parameters; never changes live permissions or old runs."""
from __future__ import annotations
import json
import re
from decimal import Decimal
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictStr
from .core import database, db, digest, now, uid
from .versioning import current_version, require_version, advance_version

router=APIRouter()
PARAMETERS=('strategy','initial_cash','lookback','top_n','holding_days','stop_loss','commission_rate','minimum_commission','stamp_tax','slippage_bps','train_ratio','max_participation','annualization_days','fee_model','transfer_fee_treatment')
FEE_DEFAULTS={'fee_model':'legacy_fixed_v1','transfer_fee_treatment':'separate'}
UNITS={'fee_model':'版本化费用模型','transfer_fee_treatment':'过户费另收/已含','strategy':'策略','initial_cash':'人民币元','lookback':'交易日','top_n':'只','holding_days':'交易日','stop_loss':'比例（0.08=8%）','commission_rate':'比例','minimum_commission':'人民币元','stamp_tax':'比例','slippage_bps':'基点','train_ratio':'比例','max_participation':'成交量比例','annualization_days':'交易日/年'}

def reject(code,message,status=422):raise HTTPException(status,{'code':code,'message':message})
def init_db(var_dir):
    with database(var_dir) as c:
        c.executescript('''CREATE TABLE IF NOT EXISTS research_config_drafts(id TEXT PRIMARY KEY,payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS research_config_versions(id TEXT PRIMARY KEY,payload TEXT NOT NULL,sha256 TEXT NOT NULL);
        CREATE TRIGGER IF NOT EXISTS research_config_no_update BEFORE UPDATE ON research_config_versions BEGIN SELECT RAISE(ABORT,'published configurations are immutable'); END;
        CREATE TRIGGER IF NOT EXISTS research_config_no_delete BEFORE DELETE ON research_config_versions BEGIN SELECT RAISE(ABORT,'published configurations are immutable'); END;''')

def parse_input(raw):
    from .quant import ExperimentInput
    if set(raw) not in (set(PARAMETERS),set(PARAMETERS)-set(FEE_DEFAULTS)):reject('CONFIG_FIELDS','必须明确提供全部日线参数；未知字段不接受')
    if any(not isinstance(value,str) or not value.strip() or len(value)>120 for value in raw.values()):reject('CONFIG_EMPTY_VALUE','配置参数必须为非空、有限长度的原始文本；空值不能替代为零')
    values=dict(raw)
    for key in ('lookback','top_n','holding_days','annualization_days'):
        if not re.fullmatch(r'[0-9]{1,6}',values[key]):reject('CONFIG_INTEGER','交易日和证券数量必须为整数')
        values[key]=int(values[key])
    try:
        number=Decimal(values['train_ratio'])
        if not number.is_finite():raise ValueError()
        values['train_ratio']=float(number)
        parsed=ExperimentInput.model_validate({'name':'配置校验','dataset_id':'validation',**values}).model_dump(exclude={'name','dataset_id','configuration_version_id'})
    except (ValueError,ArithmeticError):reject('CONFIG_RANGE','配置字段类型、精度或范围不符合日线研究约束')
    if parsed['strategy']!='cash' and Decimal(parsed['initial_cash'])<=Decimal(parsed['minimum_commission'])*parsed['top_n']:
        reject('CONFIG_RELATION','非现金策略的研究资金必须大于持仓数量乘最低佣金；请核对金额与数量')
    if 'fee_model' not in raw:
        for key in FEE_DEFAULTS:parsed.pop(key)
    return parsed

def read_version(c,identifier):
    row=c.execute('SELECT * FROM research_config_versions WHERE id=?',(identifier,)).fetchone()
    if row is None:reject('CONFIG_VERSION_NOT_FOUND','发布配置版本不存在',404)
    value=json.loads(row['payload'])
    if digest(value)!=row['sha256']:reject('CONFIG_INTEGRITY','发布配置摘要不一致，禁止用于实验',409)
    if value.get('schema_version')!='daily-research-config-v1' or value.get('scope')!='daily_research_only':reject('CONFIG_SCHEMA_UNSUPPORTED','配置模式或作用域不兼容，请迁移配置或明确选择兼容的历史版本',409)
    if parse_input(value['raw_input'])!=value['parsed']:reject('CONFIG_PARSED_MISMATCH','配置原始输入与解析参数不一致，禁止用于实验',409)
    return {**value,'sha256':row['sha256']}

def get_version(var_dir,identifier):
    with database(var_dir) as c:return read_version(c,identifier)

def read_draft(c,identifier):
    row=c.execute('SELECT payload FROM research_config_drafts WHERE id=?',(identifier,)).fetchone()
    if row is None:reject('CONFIG_DRAFT_NOT_FOUND','配置草稿不存在',404)
    return {**json.loads(row[0]),'version':current_version(c,'research-config:'+identifier)}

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
    return {'name':body.name,'raw_input':raw,'parsed':parse_input(raw),'base_version_id':body.base_version_id,'schema_version':'daily-research-config-v1','scope':'daily_research_only','units':UNITS}

@router.get('/research-configs/drafts')
def drafts(request:Request):
    with db(request) as c:return {'items':[read_draft(c,row[0]) for row in c.execute('SELECT id FROM research_config_drafts ORDER BY rowid DESC')]}
@router.post('/research-configs/drafts',status_code=201)
def create_draft(body:DraftCreate,request:Request):
    with db(request) as c:
        identifier=uid('rcd');value={**make_payload(body,c),'id':identifier,'created_at':now(),'updated_at':now()}
        current_version(c,'research-config:'+identifier)
        c.execute('INSERT INTO research_config_drafts VALUES(?,?)',(identifier,json.dumps(value,ensure_ascii=False)));advance_version(c,'research-config:'+identifier,0)
        return read_draft(c,identifier)
@router.get('/research-configs/drafts/{identifier}')
def draft_detail(identifier:str,request:Request):
    with db(request) as c:return read_draft(c,identifier)
@router.put('/research-configs/drafts/{identifier}')
def update_draft(identifier:str,body:DraftUpdate,request:Request):
    with db(request) as c:
        old=read_draft(c,identifier);revision=require_version(c,'research-config:'+identifier,request,body.expected_version,{'name':old['name'],**old['raw_input'],'updated_at':old['updated_at']},{'name':body.name,**(body.raw_input or {})},'daily_research_config')
        value={**old,**make_payload(body,c),'updated_at':now()};value.pop('version',None)
        c.execute('UPDATE research_config_drafts SET payload=? WHERE id=?',(json.dumps(value,ensure_ascii=False),identifier));advance_version(c,'research-config:'+identifier,revision)
        return read_draft(c,identifier)

def preview(c,identifier):
    draft=read_draft(c,identifier);base=read_version(c,draft['base_version_id']) if draft['base_version_id'] else None
    difference=[{'field':field,'unit':UNITS[field],'raw_input':draft['raw_input'][field],'parsed':draft['parsed'][field],'previous':base['parsed'].get(field,FEE_DEFAULTS.get(field)) if base else None,'changed':not base or base['parsed'].get(field,FEE_DEFAULTS.get(field))!=draft['parsed'][field]} for field in PARAMETERS if field in draft['parsed']]
    value={'draft':draft,'base_version_id':draft['base_version_id'],'diff':difference,'scope':'daily_research_only','limitations':['不覆盖模型、数据处理、实时风控或费用预算配置','仅研究参数；不扩大实盘或资金权限']}
    return {**value,'preview_sha256':digest(value)}
@router.get('/research-configs/drafts/{identifier}/preview')
def preview_draft(identifier:str,request:Request):
    with db(request) as c:return preview(c,identifier)
@router.post('/research-configs/drafts/{identifier}/publish',status_code=201)
def publish_draft(identifier:str,body:Publish,request:Request):
    with db(request) as c:
        draft=read_draft(c,identifier);revision=require_version(c,'research-config:'+identifier,request,body.expected_version,{'name':draft['name']},{},'daily_research_config')
        review=preview(c,identifier)
        if review['preview_sha256']!=body.preview_sha256:reject('CONFIG_PREVIEW_STALE','差异预览与当前草稿不一致，请重新核对后发布',409)
        parsed=parse_input(draft['raw_input'])
        value={k:v for k,v in draft.items() if k not in ('id','version')}
        value.update(id=uid('rcv'),draft_id=identifier,draft_version=revision,parsed=parsed,published_at=now(),published_by=getattr(request.state,'actor','unknown'),preview_sha256=body.preview_sha256)
        checksum=digest(value);c.execute('INSERT INTO research_config_versions VALUES(?,?,?)',(value['id'],json.dumps(value,ensure_ascii=False),checksum))
        advance_version(c,'research-config:'+identifier,revision)
        return {**value,'sha256':checksum}
@router.get('/research-configs/versions')
def versions(request:Request):
    with db(request) as c:return {'items':[read_version(c,row[0]) for row in c.execute('SELECT id FROM research_config_versions ORDER BY rowid DESC')]}
@router.get('/research-configs/versions/{identifier}')
def version_detail(identifier:str,request:Request):
    return get_version(request.app.state.var_dir,identifier)
