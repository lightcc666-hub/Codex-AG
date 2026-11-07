"""No-publication local sample check using the real import normalizer/calendar.

Evidence bytes authenticate only the declared file digest, never license rights.
Local inspection time is not a provider receipt or a historical forward arrival.
"""
from datetime import datetime, timezone
from typing import Literal
import json
import re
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
    errors=[];diagnostics=[];summary=None;bindings=None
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
        code=exc.detail.get('code','SAMPLE_IMPORT_REJECTED') if isinstance(exc.detail,dict) else 'SAMPLE_IMPORT_REJECTED'
        errors.append(code)
        if isinstance(exc.detail,dict):
            location=normalizer.safe_location(getattr(exc,'normalization_location',None))
            if location is not None:diagnostics.append({'code':code,**location})
    except ValidationError:
        errors.append('SAMPLE_CONTRACT_INVALID')
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError) as exc:
        code=str(exc)
        errors.append(code if code.isupper() and len(code)<100 else 'SAMPLE_CONTRACT_INVALID')
    if errors:summary=bindings=None
    result={'schema_version':'offline-sample-inspection-v1','offline_checks_passed':not errors,
        'errors':sorted(set(errors)),'summary':summary,'bindings':bindings,
        'inspection_received_at':received,'receipt_authority':'LOCAL_FILE_INSPECTION_NOT_PROVIDER_RECEIPT',
        'permission_status':'UNVERIFIED_DECLARATION_ONLY','license_authorized':False,
        'published':False,'real_shadow_start':'BLOCKED','effective_day_increment':0,'live_permission':False}
    # Successful reports/bindings and legacy failure codes keep their semantics.
    if diagnostics:result['diagnostics']=diagnostics
    return result


class SampleCheckFailed(ValueError):
    """Stable error code plus bounded, data-free validation diagnostics."""
    def __init__(self, errors, code='OFFLINE_SAMPLE_REJECTED', *, diagnostics=()):
        super().__init__(code)
        self.codes=tuple(sorted({v for v in errors if isinstance(v,str) and re.fullmatch('[A-Z][A-Z0-9_]{0,99}',v)}))[:20]
        positions=[]
        if isinstance(diagnostics,(list,tuple)):
            for item in diagnostics[:20]:
                if not isinstance(item,dict) or item.get('code') not in self.codes:continue
                location=normalizer.safe_location(item)
                if location is not None:positions.append({'code':item['code'],**location})
        self.diagnostics=tuple(positions)


def sample_error_message(error):
    labels={
      'MISSING_FIELDS':'行情缺少必需列；CSV须用逗号分隔，包含symbol/date/open/high/low/close/volume/amount/available_at。',
      'VOLUME_AMOUNT_ZERO_CONFLICT':'成交量与成交额相矛盾：换算后须同时为零或同时为正。请核对字段映射和股/手、元/千元单位；缺失值、四舍五入为零或占位零不能当作真实成交额，也不能按收盘价补造。',
      'UNIT_CONFLICT':'行内单位与声明不同；请按供应商字段说明核对股/手、元/千元，不自动猜测。',
      'UNKNOWN_FIELDS':'行情含不支持的列。请按日线字段说明明确映射；不自动识别中文列名、vol、turnover或复权标记。',
      'INVALID_TRADE_STATUS':'停牌或退市状态不能同时有成交量，请核对证券历史状态；不能把缺行情当成停牌。',
      'INVALID_CSV_HEADER':'CSV表头缺失或重名，请保留唯一列名。',
      'RAGGED_CSV':'CSV记录的字段数量与表头不一致，请检查分隔符、引号及缺失单元格，不自动补列。',
      'INVALID_NUMBER':'数值字段格式无效；请核对原始值，不使用千位逗号、货币符号或缺失占位文字。',
      'FRACTIONAL_QUANTITY':'成交量按声明单位换算后须为整数股，禁止四舍五入修补。',
      'INVALID_DAILY_BAR':'行情行字段格式或范围不符合要求。请核对证券代码、日期与带时区时间、正数价格及最多6位小数、按声明单位换算后为非负整数股数的成交量和交易状态；不要通过猜测或静默四舍五入修补原件。',
      'INVALID_BUSINESS_DATE':'行情date须为有效的上海业务日期YYYY-MM-DD。不能填Unix时间戳、Excel日期序号、紧凑日期或带时间/时区的时刻；请按原始来源核对交易日，不自动转换、截断或猜测。available_at另填有依据且带时区的历史可用时点。',
      'INVALID_JSON':'JSON须为有效数组，不能有重复字段或非有限数值。',
      'INVALID_ENCODING':'文件必须使用UTF-8编码。',
      'SAMPLE_DIGEST_MISMATCH':'行情文件已变化，与声明摘要不符；核对后用新目录重新生成声明。',
      'REFERENCE_DIGEST_MISMATCH':'证券/日历文件与声明摘要不符。',
      'LICENSE_EVIDENCE_DIGEST_MISMATCH':'许可原件与声明摘要不符。',
      'SAMPLE_PERMISSION_EXPIRED_OR_NOT_YET_VALID':'样本检查许可当前未生效或已过期。',
      'REFERENCE_COVERAGE':'证券与交易日历未覆盖行情区间。',
      'CALENDAR_CLOSED_OR_MISSING':'存在休市或日历缺失日期，不能直接导入该行。',
      'MISSING_OPEN_DAY_BAR':'存在应交易但缺行情的日期，不能当成休市或静默补值。',
      'REFERENCE_NOT_AVAILABLE':'主数据的可用时点晚于行情可用时点，请核对历史证据。',
      'CLOSED_CALENDAR_NOT_AVAILABLE':'完整行情区间内有休市日历记录晚于该日上海时间18:00才可用，不能据此排除交易日或隐藏缺行情；请核对原始日历证据，不要倒填时点。选取子区间不能绕过此检查。',
      'UNKNOWN_INSTRUMENT':'行情含未在主数据登记的证券。',
      'STATUS_MISMATCH':'行情交易状态与主数据历史不一致。',
      'INVALID_TIME':'时间字段须为带时区的ISO时间。',
      'SAMPLE_CONTRACT_INVALID':'声明或主数据格式不符合要求，请核对必填字段和类型。',
      'SAMPLE_REFERENCE_SYNTHETIC_MISMATCH':'行情与主数据的来源类别不一致，不能用合成日历冒充用户历史来源。'}
    positions=[]
    for item in error.diagnostics:
        position=('CSV记录' if item['format']=='csv' else 'JSON条目')+str(item['record'])
        if item['fields']:position+='，字段 '+', '.join(item['fields'])
        positions.append(position+'（'+item['code']+'）')
    guidance=('行情定位：'+'；'.join(positions)+'。CSV表头算记录1，带引号的换行不增加记录号；JSON条目从1开始。' if positions else '')
    return '检查未通过：'+guidance+'；'.join(labels.get(code,'请核对校验项 '+code) for code in error.codes)+' 未生成报告。'
