"""Stateless self-authored synthetic research; no queue, database or account."""
from pathlib import Path
import re
from . import data, raw_normalization
from .core import digest
from .sample_inspection import inspect_sample, strict_json, Declaration
from .reference_data import ReferenceImport, bind_rows
from .quant import ExperimentInput, simulate, _source_identity


def research(sample, reference_bytes, license_bytes, declaration, config, permission):
    if permission != 'SELF_AUTHORED_SYNTHETIC_RESEARCH':
        raise ValueError('RESEARCH_PERMISSION_REQUIRED')
    spec = Declaration.model_validate(declaration)
    if spec.synthetic is not True or spec.permission_assertion != 'SELF_AUTHORED_SYNTHETIC':
        raise ValueError('OFFLINE_SYNTHETIC_ONLY')
    if not spec.source_id.strip():
        raise ValueError('SOURCE_REQUIRED')
    if not isinstance(config, dict) or {'dataset_id', 'configuration_version_id'} & config.keys():
        raise ValueError('OFFLINE_CONFIG_ID_FORBIDDEN')
    for key in ('initial_cash','stop_loss','commission_rate','minimum_commission','stamp_tax','slippage_bps','max_participation'):
        if key in config and (not isinstance(config[key],str) or not re.fullmatch(r'[0-9]{1,16}(?:\.[0-9]{1,12})?',config[key])):
            raise ValueError('OFFLINE_DECIMAL_FORMAT')
    settings = ExperimentInput.model_validate({**config, 'dataset_id':'offline-self-authored'}).model_dump()
    checked = inspect_sample(sample, reference_bytes, license_bytes, declaration)
    if not checked['offline_checks_passed']:
        raise ValueError('OFFLINE_SAMPLE_REJECTED')
    received = checked['inspection_received_at']
    reference = ReferenceImport.model_validate(strict_json(reference_bytes)).model_dump(mode='json')
    ref_hash = digest(reference)
    reference.update(id='local_reference_'+ref_hash[:24], content_sha256=ref_hash, created_at=received)
    normalized = raw_normalization.normalize_bytes(sample, spec.format, spec.units, received)
    rows, quality = data.canonical_rows([data.DailyBar.model_validate(r) for r in normalized], received)
    rows, quality = bind_rows(rows, quality, reference, True)
    if quality['status'] != 'PASS' or digest(rows) != checked['summary']['normalized_rows_sha256']:
        raise ValueError('OFFLINE_NORMALIZATION_MISMATCH')
    # Completeness and calendar validity have been enforced by bind_rows.
    exchanges = {r['symbol'].split('.')[0] for r in rows}
    sessions = sorted({day['date'] for day in reference['calendar'] if day['is_open']
        and day['exchange'] in exchanges and rows[0]['date'] <= day['date'] <= rows[-1]['date']})
    if len(sessions) < 2:
        raise ValueError('RESEARCH_HISTORY_TOO_SHORT')
    results = {strategy:simulate(rows, {**settings, 'strategy':strategy}, True, sessions)
               for strategy in set((settings['strategy'], 'cash', 'equal_weight'))}
    identity = _source_identity()
    identity['offline_modules'] = {name:digest(Path(__file__).with_name(name).read_bytes())
        for name in ('offline_research.py','sample_inspection.py','raw_normalization.py','reference_data.py')}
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
    result['result_sha256'] = digest(result)
    return result
