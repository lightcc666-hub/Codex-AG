"""Stateless declared local research; no queue, database or account."""
from pathlib import Path
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
import re
from . import data, raw_normalization
from .core import digest
from .sample_inspection import inspect_sample, strict_json, Declaration, SampleCheckFailed
from .reference_data import ReferenceImport, bind_rows
from .quant import ExperimentInput, simulate, _source_identity


class HistoricalPermission(BaseModel):
    model_config=ConfigDict(extra='forbid')
    assertion:Literal['USER_DECLARED_HISTORICAL_RESEARCH_PERMISSION']
    scope:Literal['LOCAL_BACKTEST_ONLY']
    source_id:str=Field(min_length=1,max_length=200)
    license_evidence_sha256:str=Field(pattern='^[a-f0-9]{64}$')
    valid_from:str
    valid_until:str


def research(sample, reference_bytes, license_bytes, declaration, config, permission, *, historical_permission=None):
    historical=historical_permission is not None
    if not historical and permission != 'SELF_AUTHORED_SYNTHETIC_RESEARCH':
        raise ValueError('RESEARCH_PERMISSION_REQUIRED')
    spec = Declaration.model_validate(declaration)
    if historical:
        if permission!='USER_DECLARED_HISTORICAL_RESEARCH':raise ValueError('HISTORICAL_PERMISSION_REQUIRED')
        rights=HistoricalPermission.model_validate(historical_permission)
        if not license_bytes.strip():raise ValueError('HISTORICAL_LICENSE_EVIDENCE_EMPTY')
        if spec.synthetic is not False or spec.permission_assertion!='USER_DECLARED_SAMPLE_CHECK_PERMISSION':
            raise ValueError('HISTORICAL_DECLARATION_MISMATCH')
        if rights.source_id!=spec.source_id or rights.license_evidence_sha256!=digest(license_bytes):
            raise ValueError('HISTORICAL_PERMISSION_BINDING')
    elif spec.synthetic is not True or spec.permission_assertion != 'SELF_AUTHORED_SYNTHETIC':
        raise ValueError('OFFLINE_SYNTHETIC_ONLY')
    if not spec.source_id.strip():
        raise ValueError('SOURCE_REQUIRED')
    if not isinstance(config, dict) or {'dataset_id', 'configuration_version_id'} & config.keys():
        raise ValueError('OFFLINE_CONFIG_ID_FORBIDDEN')
    config = dict(config)
    fee_model = config.pop('fee_model', 'cn_a_history_v1' if historical else 'legacy_fixed_v1')
    transfer_treatment = config.pop('transfer_fee_treatment', 'separate')
    from .historical_fees import HistoricalFees
    if fee_model not in ('cn_a_history_v1','legacy_fixed_v1'):raise ValueError('FEE_MODEL_INVALID')
    if fee_model == 'legacy_fixed_v1' and transfer_treatment != 'separate':raise ValueError('FEE_CONFIG_CONFLICT')
    if fee_model == 'cn_a_history_v1' and 'stamp_tax' in config:raise ValueError('FEE_CONFIG_CONFLICT')
    fee_policy = HistoricalFees(transfer_treatment) if fee_model == 'cn_a_history_v1' else None
    for key in ('initial_cash','stop_loss','commission_rate','minimum_commission','stamp_tax','slippage_bps','max_participation'):
        if key in config and (not isinstance(config[key],str) or not re.fullmatch(r'[0-9]{1,16}(?:\.[0-9]{1,12})?',config[key])):
            raise ValueError('OFFLINE_DECIMAL_FORMAT')
    settings = ExperimentInput.model_validate({**config, 'dataset_id':'offline-user-declared-history' if historical else 'offline-self-authored'}).model_dump()
    checked = inspect_sample(sample, reference_bytes, license_bytes, declaration)
    if not checked['offline_checks_passed']:
        raise SampleCheckFailed(checked['errors'])
    if historical:
        for source in raw_normalization.read_rows(sample,spec.format):
            if source.get('company_action')!='NONE' or source.get('price_type')!='raw' or 'trade_status' not in source:
                raise ValueError('HISTORICAL_EXPLICIT_TRADING_BASIS_REQUIRED')
    received = checked['inspection_received_at']
    if historical and not data.aware(rights.valid_from)<=data.aware(received)<=data.aware(rights.valid_until):
        raise ValueError('HISTORICAL_PERMISSION_EXPIRED_OR_NOT_YET_VALID')
    reference = ReferenceImport.model_validate(strict_json(reference_bytes)).model_dump(mode='json')
    ref_hash = digest(reference)
    reference.update(id='local_reference_'+ref_hash[:24], content_sha256=ref_hash, created_at=received)
    normalized = raw_normalization.normalize_bytes(sample, spec.format, spec.units, received)
    rows, quality = data.canonical_rows([data.DailyBar.model_validate(r) for r in normalized], received)
    rows, quality = bind_rows(rows, quality, reference, spec.synthetic)
    if quality['status'] != 'PASS' or digest(rows) != checked['summary']['normalized_rows_sha256']:
        raise ValueError('OFFLINE_NORMALIZATION_MISMATCH')
    if historical and any(not r.get('limit_up_price') or not r.get('limit_down_price') for r in rows):
        raise ValueError('HISTORICAL_LIMIT_PRICES_REQUIRED')
    if historical and any(Decimal(r['high']) > Decimal(r['limit_up_price']) or Decimal(r['low']) < Decimal(r['limit_down_price']) for r in rows):
        raise ValueError('HISTORICAL_PRICES_OUTSIDE_LIMITS')
    # Completeness and calendar validity have been enforced by bind_rows.
    exchanges = {r['symbol'].split('.')[0] for r in rows}
    sessions = sorted({day['date'] for day in reference['calendar'] if day['is_open']
        and day['exchange'] in exchanges and rows[0]['date'] <= day['date'] <= rows[-1]['date']})
    if len(sessions) < 2:
        raise ValueError('RESEARCH_HISTORY_TOO_SHORT')
    results = {strategy:simulate(rows, {**settings, 'strategy':strategy}, spec.synthetic, sessions, fee_policy=fee_policy)
               for strategy in set((settings['strategy'], 'cash', 'equal_weight'))}
    identity = _source_identity()
    identity['offline_modules'] = {name:digest(Path(__file__).with_name(name).read_bytes())
        for name in ('offline_research.py','sample_inspection.py','raw_normalization.py','reference_data.py','historical_fees.py')}
    identity['offline_code_sha256'] = digest(identity['offline_modules'])
    result = {'schema_version':'offline-synthetic-research-v1', 'status':'COMPLETED',
        'mode':'OFFLINE_SYNTHETIC_RESEARCH', 'synthetic':True, 'published':False,
        'license_authorized':False, 'real_shadow_start':'BLOCKED', 'effective_forward_days':0,
        'live_enabled':False, 'account_created':False, 'research_conclusion':'INCONCLUSIVE',
        'configuration':settings, 'inspection':checked, 'identity':identity,
        'result':results[settings['strategy']], 'cash_baseline':results['cash'],
        'equal_weight_baseline':results['equal_weight'],
        'warnings':['自编合成历史研究，不证明市场有效性或收益；不是前向观察或模拟账户',
                    '日线撮合、滑点和成交量上限为估计，费用采用简化假设',
                    '仅现金与同股票池等权对照；未接入市场基准、监督训练或隔离保留集',
                    '本地接收时点和主数据是声明证据，不是供应商授权或历史前向回执']}
    if historical:
        result.update(schema_version='offline-user-history-research-v1',mode='OFFLINE_USER_DECLARED_HISTORY',
            synthetic=False,permission_status='USER_DECLARATION_NOT_INDEPENDENTLY_VERIFIED',
            historical_permission=rights.model_dump(mode='json'),
            historical_permission_sha256=digest(rights.model_dump(mode='json')))
        result['warnings']=[
            '用户提供历史文件；本地研究许可由用户声明，系统未独立验证许可有效性',
            'available_at与主数据时点按文件声明校验，不证明实际历史接收时间或供应商前向回执',
            '历史回测不是前向观察，不创建模拟账户，不授权真实行情接入或实盘',
            '仅支持原始价与无公司行为的日线样本；缺涨跌停价格、公司行为或复权数据拒绝研究',
            *result['warnings'][1:3]]
    result['fee_policy'] = fee_policy.manifest() if fee_policy else {'version':'legacy_fixed_v1','commission':'USER_CONFIGURED_ASSUMPTION_NOT_OFFICIAL_RATE','stamp_tax':settings['stamp_tax'],'transfer_fee':'NOT_MODELED'}
    result['configuration'].update(fee_model=fee_model,transfer_fee_treatment=transfer_treatment)
    if fee_policy:
        result['configuration'].pop('stamp_tax',None)
    result['warnings'].extend([
        ('按成交日选择版本化印花税与过户费；佣金及最低佣金是用户配置假设，不是统一官方费率；过户费处理方式为 '+transfer_treatment+'，请核对是否已包含在佣金中。逐笔四舍五入至分仅为模型假设，不等于券商交割单费用' if fee_policy else '费用仅计配置佣金（按成交笔数应用最低佣金）和卖出印花税；未单列过户费，费率固定且不按历史生效日切换，不等于券商交割单费用'),
        '信号在声明可用时点不晚于当日18:00时形成，次交易日按开盘价加减滑点估算；滑点是等效成本，可超出日线高低价，不是可验证的逐笔成交价格',
        '成交量上限使用事后全日成交量，不能证明开盘时可成交数量；触及买入涨停或卖出跌停价一律阻断，未模拟排队与盘中开板',
        '主数据仅支持沪深主板；100股整手、无初始持仓，不支持科创板、创业板、北交所及零股处理；无涨跌幅限制日缺少适用模型',
        '正收益日占比不是逐笔胜率；夏普以零无风险利率计算，短于20个观测日不展示年化收益；期末持仓按可用收盘价估值，不强制清仓，缺新价格时可能沿用旧价',
        '股票池由输入决定，未消除幸存者偏差；未证明策略盈利或通过样本外验证'
    ])
    result['result_sha256'] = digest(result)
    return result
