"""Source-bound human comparability declarations, never verified investment results."""
from __future__ import annotations
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Literal
from fastapi import APIRouter, Request, Query, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from .core import db, digest, uid, now
from .library import CATALOG, _get, verify_asset, actor, event, fail
from .versioning import current_version, require_version, advance_version

router=APIRouter()
KIND='COMPARABILITY_REVIEW'
FIELDS=('market','universe','delisted_samples','frequency','label','prediction_time','adjustment','split',
        'fees','slippage','capital_constraints','benchmark','data_period','out_of_sample')
INVESTMENT_FIELDS=set(FIELDS)-{'frequency','split','data_period','out_of_sample'}
INVESTMENT_METRICS={'IC','NET_RETURN','SHARPE','ANNUAL_RETURN'}
ENGINEERING_METRICS={'PARSE_SUCCESS_RATE','PARSE_SECONDS','THROUGHPUT','OTHER_ENGINEERING'}
WARNINGS=['原文身份与引文绑定已核对不等于来源结论或人工解读已获系统认证。',
          '字符串相同只表示声明相同；不同市场或频率的指标不得直接排名。',
          'split 与 out_of_sample 应说明训练、验证、测试范围及公开暴露/泄漏局限；不自动认定样本外无污染。']


class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    @field_validator('*',mode='after')
    @classmethod
    def nonblank(cls,value):
        if isinstance(value,str) and not value.strip():raise ValueError('文字不可为空白')
        return value


class Condition(Strict):
    status:Literal['REPORTED','UNKNOWN','NOT_APPLICABLE']
    value:str|None=Field(max_length=2000)
    missing_reason:str|None=Field(max_length=1000)
    evidence_ids:list[str]=Field(max_length=8)
    authority:Literal['SOURCE_REPORTED','REVIEWER_INTERPRETATION']

    @field_validator('evidence_ids')
    @classmethod
    def evidence_unique(cls,values):
        if len(set(values))!=len(values) or any(not v.strip() or len(v)>100 for v in values):raise ValueError('证据身份须非空、唯一且有界')
        return values

    @model_validator(mode='after')
    def state(self):
        if self.status=='REPORTED':
            if self.value is None or not self.evidence_ids or self.missing_reason is not None:
                raise ValueError('已报告条件须有值和原文证据，不能带缺失原因')
        elif self.value is not None or self.missing_reason is None:
            raise ValueError('未知/不适用须null及明确原因')
        return self


class ReportedMetric(Strict):
    metric:Literal['IC','NET_RETURN','SHARPE','ANNUAL_RETURN','PARSE_SUCCESS_RATE','PARSE_SECONDS','THROUGHPUT','OTHER_ENGINEERING']
    baseline_value:str=Field(min_length=1,max_length=100)
    candidate_value:str=Field(min_length=1,max_length=100)
    unit:str=Field(min_length=1,max_length=100)
    evaluation_window:str=Field(min_length=1,max_length=1000)
    definition:str=Field(min_length=1,max_length=2000)
    evidence_ids:list[str]=Field(min_length=1,max_length=8)
    _refs=field_validator('evidence_ids')(Condition.evidence_unique.__func__)

    @field_validator('baseline_value','candidate_value')
    @classmethod
    def finite(cls,value):
        try:
            number=Decimal(value)
            if not number.is_finite() or number.adjusted() not in range(-100,101):raise ValueError('bounded finite decimal required')
        except InvalidOperation:raise ValueError('有限Decimal字符串必需')
        return value


class CardInput(Strict):
    version_id:str=Field(min_length=1,max_length=100)
    expected_version:int=Field(ge=0,strict=True)
    predecessor_id:str|None=Field(default=None,min_length=1,max_length=100)
    purpose:Literal['INVESTMENT_RESEARCH','ENGINEERING_TOOL']
    fields:dict[str,Condition]
    reported_metrics:list[ReportedMetric]=Field(default_factory=list,max_length=8)
    observation:str=Field(min_length=1,max_length=3000)
    reason:str=Field(min_length=1,max_length=1000)

    @model_validator(mode='after')
    def declared_scope(self):
        if set(self.fields)!=set(FIELDS):raise ValueError('须明确完整14项条件，缺失须登记UNKNOWN')
        for key,value in self.fields.items():
            if value.status=='NOT_APPLICABLE' and (self.purpose!='ENGINEERING_TOOL' or key not in INVESTMENT_FIELDS):
                raise ValueError('仅工程用途的投资专属条件可以不适用')
        metrics=[v.metric for v in self.reported_metrics]
        allowed=INVESTMENT_METRICS if self.purpose=='INVESTMENT_RESEARCH' else ENGINEERING_METRICS
        if len(set(metrics))!=len(metrics) or set(metrics)-allowed:raise ValueError('指标不可重复且须符合研究用途')
        return self


def _history(c,item_id):
    _get(c,'research_item',item_id)
    result=[]
    for row in c.execute('SELECT * FROM review WHERE item_id=? ORDER BY rowid',(item_id,)):
        try:
            value=json.loads(row['data'])
            if value.get('kind')!=KIND:continue
            unsigned={k:v for k,v in value.items() if k!='content_sha256'}
            if (value.get('content_sha256')!=digest(unsigned) or value.get('id')!=row['id'] or value.get('item_id')!=row['item_id']
                    or value.get('created_at')!=row['created_at'] or type(value.get('sequence')) is not int
                    or value['sequence']!=len(result)+1 or value.get('predecessor_id')!=(result[-1]['id'] if result else None)):
                raise ValueError('history mismatch')
            parsed=CardInput.model_validate({key:value[key] for key in CardInput.model_fields if key!='expected_version'}|{'expected_version':value['sequence']-1})
            if value.get('evidence')!=_refs(parsed):raise ValueError('evidence union mismatch')
            result.append(value)
        except (ValueError,TypeError,KeyError,AttributeError):
            fail('COMPARABILITY_INTEGRITY','可比性审查记录摘要或链异常',409)
    if len(result)!=current_version(c,'comparability:'+item_id):
        fail('COMPARABILITY_INTEGRITY','可比性审查历史与版本水位不符',409)
    return result


def _refs(body):
    return sorted({identifier for condition in body.fields.values() for identifier in condition.evidence_ids}
                  | {identifier for metric in body.reported_metrics for identifier in metric.evidence_ids})


def _evidence(c,var,item_id,version_id,identifiers):
    from .library_lineage import resolve_evidence
    from .library_translations import require_evidence_eligible
    record=c.execute('SELECT item_id FROM research_version WHERE id=?',(version_id,)).fetchone()
    if not record:fail('NOT_FOUND','资料固定版本不存在',404)
    if record['item_id']!=item_id:fail('LIBRARY_CROSS_VERSION','固定版本不属于当前资料',409)
    if not identifiers:
        try:
            version=_get(c,'research_version',version_id)
            verify_asset(Path(var),version)
        except HTTPException as exc:
            if exc.status_code not in (403,404,409,422):raise
            return None,[],[]
        except OSError:return None,[],[]
        return version.get('sha256'),[],[]
    version=_get(c,'research_version',version_id)
    verify_asset(Path(var),version)
    source=None;snapshots=[];translations=[]
    for identifier in identifiers:
        resolved,snapshot=resolve_evidence(c,var,item_id,version_id,identifier)
        if source is not None and source!=resolved['sha256']:fail('LIBRARY_CROSS_VERSION','审查不能混用不同原件字节',409)
        source=resolved['sha256'];snapshots.append(snapshot)
        if snapshot.get('translation_snapshot'):translations.append({'evidence_id':identifier,'snapshot':snapshot['translation_snapshot']})
    require_evidence_eligible(c,var,identifiers)
    return source or version['sha256'],snapshots,translations


def _overlay(c,var,value):
    from .library_lineage import source_eligibility
    reasons=[]
    state=source_eligibility(c,value['item_id'],[value['version_id']])
    reasons.extend(state['reasons'])
    try:
        source,snapshots,translations=_evidence(c,var,value['item_id'],value['version_id'],value['evidence'])
        if source is None:reasons.append({'code':'COMPARABILITY_SOURCE_UNKNOWN'})
        if source!=value['source_version_sha256'] or snapshots!=value['evidence_snapshots'] or translations!=value['translation_snapshots']:
            reasons.append({'code':'COMPARABILITY_EVIDENCE_CHANGED'})
    except HTTPException as exc:
        if exc.status_code not in (403,404,409,422):raise
        reasons.append({'code':exc.detail.get('code','COMPARABILITY_EVIDENCE_UNAVAILABLE') if isinstance(exc.detail,dict) else 'COMPARABILITY_EVIDENCE_UNAVAILABLE'})
    except OSError:
        reasons.append({'code':'COMPARABILITY_SOURCE_UNAVAILABLE'})
    metrics={v['metric']:v for v in value['reported_metrics']}
    negative=(set(metrics)>={'IC','NET_RETURN'}
              and metrics['IC']['evaluation_window']==metrics['NET_RETURN']['evaluation_window'] and Decimal(metrics['IC']['candidate_value'])>Decimal(metrics['IC']['baseline_value'])
              and Decimal(metrics['NET_RETURN']['candidate_value'])<=Decimal(metrics['NET_RETURN']['baseline_value']))
    return {**value,'current_eligibility':{'eligible':not reasons,'status':'NEEDS_REVIEW' if reasons else 'CURRENT','reasons':reasons},
            'source_reported_observations':['IC_UP_NET_NOT_IMPROVED'] if negative else [],
            'metric_authority':'SOURCE_REPORTED_NOT_PROJECT_MEASUREMENT','warnings':WARNINGS+
            (['METRIC_WINDOWS_DIFFER_NO_COMBINED_NEGATIVE_OBSERVATION'] if set(metrics)>={'IC','NET_RETURN'} and metrics['IC']['evaluation_window']!=metrics['NET_RETURN']['evaluation_window'] else [])}


def _one(c,var,identifier):
    row=c.execute('SELECT item_id,data FROM review WHERE id=?',(identifier,)).fetchone()
    if not row:fail('COMPARABILITY_NOT_FOUND','可比性审查卡不存在',404)
    values=_history(c,row['item_id'])
    value=next((v for v in values if v['id']==identifier),None)
    if not value:fail('COMPARABILITY_NOT_FOUND','指定对象不是可比性审查卡',404)
    return _overlay(c,var,value)


@router.get('/research-items/{item_id}/comparability-cards')
def list_cards(item_id:str,request:Request):
    with db(request,CATALOG) as c:
        values=_history(c,item_id)
        return {'items':[_overlay(c,request.app.state.var_dir,value) for value in values],
                'head_version':len(values),'fields':list(FIELDS)}


@router.post('/research-items/{item_id}/comparability-cards',status_code=201)
def create_card(item_id:str,body:CardInput,request:Request):
    if actor(request) not in ('owner','researcher'):fail('FORBIDDEN','需要研究者或所有者身份',403)
    from .library_lineage import require_source_eligible
    with db(request,CATALOG) as c:
        history=_history(c,item_id)
        current=require_version(c,'comparability:'+item_id,request,body.expected_version,
                                {'head_id':history[-1]['id'] if history else None},body.model_dump(),'comparability_review')
        if body.predecessor_id!=(history[-1]['id'] if history else None):
            fail('COMPARABILITY_PREDECESSOR','修订必须明确引用当前同资料审查头',409)
        require_source_eligible(c,item_id,[body.version_id])
        ids=_refs(body)
        source,snapshots,translations=_evidence(c,request.app.state.var_dir,item_id,body.version_id,ids)
        value={**body.model_dump(exclude={'expected_version'}),'id':uid('comparability'),'item_id':item_id,'kind':KIND,
               'source_version_sha256':source,'sequence':current+1,'actor':actor(request),'created_at':now(),
               'evidence':ids,'evidence_snapshots':snapshots,'translation_snapshots':translations}
        value['content_sha256']=digest(value)
        c.execute('INSERT INTO review VALUES(?,?,?,?)',(value['id'],item_id,value['created_at'],json.dumps(value,ensure_ascii=False)))
        advance_version(c,'comparability:'+item_id,current)
        event(c,item_id,'comparability_review_created',{'review_id':value['id'],'version_id':body.version_id,'sequence':current+1})
        return _overlay(c,request.app.state.var_dir,value)


@router.get('/research-comparability')
def compare_cards(request:Request,ids:str=Query(min_length=1,max_length=300)):
    selected=ids.split(',')
    if len(selected)!=2 or len(set(selected))!=2 or any(not v or len(v)>100 for v in selected):
        fail('COMPARABILITY_SIZE','必须选择两张不同的固定审查卡',422)
    with db(request,CATALOG) as c:
        values=[_one(c,request.app.state.var_dir,identifier) for identifier in selected]
        fields=[];blockers=[]
        if values[0]['purpose']!=values[1]['purpose']:blockers.append({'code':'PURPOSE_DIFFERENT'})
        for value in values:
            if not value['current_eligibility']['eligible']:blockers.append({'code':'SOURCE_REVIEW_REQUIRED','card_id':value['id']})
        for field in FIELDS:
            cells=[{'card_id':value['id'],**value['fields'][field]} for value in values]
            states={cell['status'] for cell in cells}
            status=('UNKNOWN' if 'UNKNOWN' in states else 'NOT_APPLICABLE' if 'NOT_APPLICABLE' in states
                    else 'DECLARED_MATCH' if cells[0]['value']==cells[1]['value'] else 'DIFFERENT')
            fields.append({'field':field,'status':status,'values':cells})
            if status in ('UNKNOWN','DIFFERENT'):
                blockers.append({'code':('MARKET_DIFFERENT' if field=='market' else 'FREQUENCY_DIFFERENT' if field=='frequency' else 'CONDITION_DIFFERENT') if status=='DIFFERENT' else 'CONDITION_UNKNOWN','field':field})
            if status=='NOT_APPLICABLE' and states!={'NOT_APPLICABLE'}:blockers.append({'code':'APPLICABILITY_DIFFERENT','field':field})
        metrics=[]
        maps=[{metric['metric']:metric for metric in value['reported_metrics']} for value in values]
        for metric in sorted(set(maps[0])|set(maps[1])):
            cells=[{'card_id':card['id'],'reported_metric':mapping.get(metric)} for card,mapping in zip(values,maps)]
            parts=[]
            for key in ('unit','evaluation_window','definition'):
                pair=[mapping.get(metric,{}).get(key) for mapping in maps]
                status='UNKNOWN' if None in pair else 'DECLARED_MATCH' if pair[0]==pair[1] else 'DIFFERENT'
                parts.append({'field':key,'status':status,'values':pair})
            status='UNKNOWN' if any(p['status']=='UNKNOWN' for p in parts) else 'DIFFERENT' if any(p['status']=='DIFFERENT' for p in parts) else 'DECLARED_MATCH'
            metrics.append({'metric':metric,'status':status,'comparison_fields':parts,'values':cells,'ranking_allowed':False})
            if status!='DECLARED_MATCH':blockers.append({'code':'METRIC_CONTEXT_'+status,'metric':metric})
        return {'items':values,'comparison_fields':fields,'metric_comparison':metrics,'blockers':blockers,'ranking_allowed':False,
                'conclusion':'INCONCLUSIVE','warnings':WARNINGS}
