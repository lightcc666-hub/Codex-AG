"""Local skeletons enumerate structure, never infer market facts."""
from datetime import date, timedelta
import importlib.util
from pathlib import Path
import re
from pydantic import ValidationError
from .reference_data import ReferenceImport
from .sample_inspection import strict_json

GUIDANCE = {
    'is_open': '按对应交易所证据填写 true 或 false；不要按工作日猜测。',
    'available_at': '填写有依据的历史可用时点及其时区；不能使用程序运行时间或倒填公告日期。',
    'listed_at': '填写有证据的上市日期。',
    'effective_from': '填写这项名称或状态开始生效的日期。',
    'name': '填写有依据的名称或版本名称。',
    'status': '填写 TRADING、SUSPENDED、RISK_WARNING 或 DELISTED。',
    'license': '填写你实际拥有的使用权限；公开可查不代表授权。',
}


def template(start, end, symbols):
    start, end = date.fromisoformat(start), date.fromisoformat(end)
    days = (end-start).days+1
    if not 1 <= days <= 3660:
        raise ValueError('REFERENCE_RANGE')
    if not isinstance(symbols, str) or len(symbols) > 10000:
        raise ValueError('REFERENCE_SYMBOLS')
    codes = [x.strip() for x in symbols.split(',')]
    if not 1 <= len(codes) <= 100 or len(set(codes)) != len(codes):
        raise ValueError('REFERENCE_SYMBOLS')
    instruments = []
    for symbol in codes:
        if not re.fullmatch(r'(SH\.(600|601|603|605)|SZ\.(000|001|002|003))[0-9]{3}', symbol):
            raise ValueError('REFERENCE_SYMBOLS')
        exchange, code = symbol.split('.')
        instruments.append({
            'instrument_id': 'ins_'+exchange+'_'+code, 'exchange': exchange,
            'local_code': code, 'security_type': 'STOCK', 'board': 'MAINBOARD',
            'currency': 'CNY', 'listed_at': None, 'delisted_at': None,
            'name_history': [{'name': None, 'effective_from': None, 'effective_to': None, 'available_at': None}],
            'status_history': [{'status': None, 'effective_from': None, 'effective_to': None, 'available_at': None}],
        })
    return {
        'name': None, 'source': None, 'source_version': None, 'license': None,
        'source_document': None, 'synthetic': False, 'provenance': 'manual_declaration',
        'coverage_start': start.isoformat(), 'coverage_end': end.isoformat(),
        'instruments': instruments,
        'calendar': [{'exchange': ex, 'date': (start+timedelta(days=i)).isoformat(),
                      'is_open': None, 'available_at': None, 'reason': ''}
                     for i in range(days) for ex in ('SH', 'SZ')],
    }


def save_template(output, start, end, symbols):
    value = template(start, end, symbols)
    write_new_json(output, value)
    return {'status': 'DRAFT_REQUIRES_EVIDENCE', 'calendar_rows': len(value['calendar']),
            'license_authorized': False, 'effective_forward_days': 0}


def write_new_json(output, value):
    script = Path(__file__).resolve().parents[2]/'scripts/paper-recovery-bundle.py'
    spec = importlib.util.spec_from_file_location('reference_template_output', script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.write_new(output, value)


def check(raw):
    """Locations only: no input echo and no claim of PIT or permission proof."""
    value = strict_json(raw)
    schema = ReferenceImport.model_json_schema()
    allowed = set(schema['properties'])
    for definition in schema.get('$defs', {}).values():
        allowed.update(definition.get('properties', {}))
    def location(parts):
        return '.'.join(str(x) if (isinstance(x, int) and 0 <= x < 10000) or (isinstance(x, str) and x in allowed) else 'unknown_field' for x in parts)[:240] or 'reference'
    try:
        ReferenceImport.model_validate(value)
    except ValidationError as exc:
        errors = exc.errors(include_input=False, include_url=False, include_context=False)
        return {'valid_structure': False, 'error_count': len(errors),
                'errors': [{'field': location(e['loc']),
                            'message': GUIDANCE.get(str(e['loc'][-1]) if e['loc'] else '',
                                '请核对格式、沪深自然日完整性、重复项及证券历史区间。')}
                           for e in errors[:30]],
                'license_authorized': False, 'effective_forward_days': 0}
    return {'valid_structure': True, 'errors': [], 'license_authorized': False,
            'effective_forward_days': 0,
            'notice': '仅结构通过；仍须通过行情时点、原件摘要和研究许可检查。'}
