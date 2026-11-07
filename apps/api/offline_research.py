"""Stateless declared local research; no queue, database or account."""
from pathlib import Path
from decimal import Decimal
from datetime import date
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


def parse_research_window(start, end):
    """An explicit closed interval; never infer or optimize around action dates."""
    if start in (None, '') or end in (None, ''):
        raise ValueError('RESEARCH_WINDOW_PAIR_REQUIRED')
    for value in (start, end):
        if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            raise ValueError('RESEARCH_WINDOW_DATE_INVALID')
        try:date.fromisoformat(value)
        except ValueError:raise ValueError('RESEARCH_WINDOW_DATE_INVALID') from None
    if start >= end:raise ValueError('RESEARCH_WINDOW_ORDER_INVALID')
    return {'start_date':start,'end_date':end}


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
    window_keys={'research_start_date','research_end_date'} & config.keys()
    window=(parse_research_window(config.pop('research_start_date',None),config.pop('research_end_date',None))
            if window_keys else None)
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
        raise SampleCheckFailed(checked['errors'],diagnostics=checked.get('diagnostics',()))
    if historical:
        for source in raw_normalization.read_rows(sample,spec.format):
            # Full-file declarations and unknown facts remain strict, including excluded dates.
            if (source.get('company_action') not in ('NONE','DIVIDEND','SPLIT','BONUS','RIGHTS')
                    or source.get('price_type')!='raw' or 'trade_status' not in source):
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
    # Closed days have no bar on which bind_rows can check calendar availability.
    # Do not let later closure declarations erase a historical session/gap. Check
    # the full source before any user window, using this entry's 18:00 decision cut.
    exchanges = {r['symbol'].split('.')[0] for r in rows}
    if any(not day['is_open'] and day['exchange'] in exchanges
           and rows[0]['date'] <= day['date'] <= rows[-1]['date']
           and data.aware(day['available_at']) > data.aware(day['date']+'T18:00:00+08:00')
           for day in reference['calendar']):
        raise SampleCheckFailed(['CLOSED_CALENDAR_NOT_AVAILABLE'])
    window_record=None
    if window:
        # All original bytes, reference coverage, revisions and price constraints have passed first.
        original_rows=rows
        original_dates=sorted({r['date'] for r in rows})
        start,end=window['start_date'],window['end_date']
        if start<original_dates[0] or end>original_dates[-1]:raise ValueError('RESEARCH_WINDOW_OUTSIDE_SOURCE')
        if start not in original_dates or end not in original_dates:raise ValueError('RESEARCH_WINDOW_SESSION_REQUIRED')
        if any(r.get('company_action')=='UNKNOWN' for r in rows):raise ValueError('RESEARCH_WINDOW_UNKNOWN_ACTION')
        # Preserve all revisions inside the window; simulate still chooses by available_at.
        rows=[r for r in rows if start<=r['date']<=end]
        excluded=[r for r in original_rows if not start<=r['date']<=end]
        window_record={**window,'selection':'EXPLICIT_USER_CLOSED_INTERVAL',
            'source_start_date':original_dates[0],'source_end_date':original_dates[-1],
            'source_rows_including_revisions':len(original_rows),'selected_rows_including_revisions':len(rows),
            'excluded_rows_including_revisions':len(excluded),
            'source_normalized_rows_sha256':digest(original_rows),'selected_normalized_rows_sha256':digest(rows),
            'source_sample_sha256':digest(sample),
            'excluded_action_markers':[{'date':r['date'],'symbol':r['symbol'],'company_action':r['company_action'],
                'revision':r.get('revision',1),'available_at':r['available_at']} for r in excluded if r.get('company_action','NONE')!='NONE'],
            'initial_positions':[],'initial_receivables':'NONE_CREATED_NO_PRIOR_ENTITLEMENTS',
            'pre_window_feature_history_used':False,'continuous_full_source_return':False}
    if historical and any(r.get('company_action')!='NONE' for r in rows):
        raise ValueError('HISTORICAL_EXPLICIT_TRADING_BASIS_REQUIRED')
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
                    '仅现金与同配置等额选股对照；后者沿用每次选股数量及退出规则，不是全股票池买入持有；未接入市场基准、监督训练或隔离保留集',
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
            '研究区间仅支持原始价与无公司行为的日线样本；完整原件的交易字段、涨跌停及质量检查仍执行，区间内公司行为或复权数据拒绝研究',
            *result['warnings'][1:3]]
    result['fee_policy'] = fee_policy.manifest() if fee_policy else {'version':'legacy_fixed_v1','commission':'USER_CONFIGURED_ASSUMPTION_NOT_OFFICIAL_RATE','stamp_tax':settings['stamp_tax'],'transfer_fee':'NOT_MODELED'}
    result['configuration'].update(fee_model=fee_model,transfer_fee_treatment=transfer_treatment)
    if window_record is not None:
        result['research_window']=window_record
        result['configuration'].update(research_start_date=window['start_date'],research_end_date=window['end_date'])
        result['warnings'].extend([
            '本报告仅研究用户明确选择的闭区间；完整原件仍校验并绑定摘要，未自动选择或删除公司行为日期',
            '区间从配置初始现金、零持仓及零应收开始；不继承区间前持仓或登记权益，不使用区间前数据热身；全部对照使用同一区间和资金',
            '区间外公司行为未计入收益；不支持跨公司行为连续回测，分段报告不能拼接为长期收益',
            '事后选择研究区间可能引入选择偏差；未证明样本外有效性，未消除幸存者偏差'
        ])
    if fee_policy:
        result['configuration'].pop('stamp_tax',None)
    result['warnings'].extend([
        ('按成交日选择版本化印花税与过户费；佣金及最低佣金是用户配置假设，不是统一官方费率；过户费处理方式为 '+transfer_treatment+'，请核对是否已包含在佣金中。逐笔四舍五入至分仅为模型假设，不等于券商交割单费用' if fee_policy else '费用仅计配置佣金（按成交笔数应用最低佣金）和卖出印花税；未单列过户费，费率固定且不按历史生效日切换，不等于券商交割单费用'),
        '信号在声明可用时点不晚于当日18:00时形成，次交易日按开盘价加减滑点估算；滑点是等效成本，可超出日线高低价，不是可验证的逐笔成交价格',
        'total_fees仅累计单列佣金、印花税及额外扣收过户费（如模型支持），不含价格内滑点；税费为零不代表没有交易成本。模型先按滑点调整开盘价，再四舍五入到分（ROUND_HALF_UP）；实际价差可能为零或高于设置值且买卖不对称，已影响现金和净值，不可再次扣减；不代表券商全部实际成本',
        '成交量上限使用事后全日成交量，不能证明开盘时可成交数量；触及买入涨停或卖出跌停价一律阻断，未模拟排队与盘中开板',
        '主数据仅支持沪深主板；100股整手、无初始持仓，不支持科创板、创业板、北交所及零股处理；无涨跌幅限制日缺少适用模型',
        '正收益日占比不是逐笔胜率；夏普以零无风险利率计算，短于20个观测日不展示年化收益；期末持仓按可用收盘价估值，不强制清仓，缺新价格时可能沿用旧价',
        '股票池由输入决定，未消除幸存者偏差；未证明策略盈利或通过样本外验证'
    ])
    result['result_sha256'] = digest(result)
    return result
