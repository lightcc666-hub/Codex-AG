"""Internal, bounded material snapshot for the existing paper calculation.

Parsing and hash consistency are NOT authorization or provider attestation.
There is no route, trust resolver, flag override, acquisition or order method.
Original source/reference authenticity and original timestamps are retained.
"""
from dataclasses import dataclass
import json

from fastapi import HTTPException

from . import data, raw_normalization, reference_data
from .core import digest

SCHEMA = 'paper-standardized-engine-input-v1'
# In-memory bound, using the existing paper store's total resource ceiling.
# Snapshots are not a new store; DAY retains only their identity/length.
MAX_BYTES = 4 * 1024 * 1024
MATERIAL_KEYS = ('source', 'reference', 'rules', 'rules_received_at', 'bindings')
EXPLICIT = {'company_action', 'price_type', 'trade_status', 'limit_up_price', 'limit_down_price'}


def require(ok, code):
    if not ok:
        raise HTTPException(409, {'code': 'PAPER_ENGINE_INPUT_' + code,
            'message': '标准化计算材料不完整、时点或摘要不一致；未计算或提交'})


def encode(value):
    result = bytearray()
    for part in json.JSONEncoder(sort_keys=True, ensure_ascii=False, separators=(',', ':'),
                                 allow_nan=False).iterencode(value):
        block = part.encode('utf-8')
        require(len(result) + len(block) <= MAX_BYTES, 'BUDGET')
        result.extend(block)
    return bytes(result)


@dataclass(frozen=True)
class FrozenInput:
    data: bytes
    sha256: str


def binding(frozen):
    return {'schema': SCHEMA, 'sha256': frozen.sha256, 'bytes': len(frozen.data),
            'authorization': 'NOT_ESTABLISHED', 'real_forward_day_credit': 0}


def _validate(value):
    from . import paper_virtual as virtual
    from .portfolio_engine import RuleSet
    require(value['schema'] == SCHEMA, 'VERSION')
    plan = value['plan']; session = value['session']; records = value['records']
    spec = plan['content']['spec']; days = value['days']; m = value['materials']
    source = m['source']; ref = m['reference']; bindings = m['bindings']
    require(1 <= len(days) <= virtual.MAX_DAYS and len(records) + 1 == len(days), 'RANGE')
    require(session['content']['plan_id'] == plan['id']
            and digest(plan['content']) == plan['sha256']
            and digest(session['content']) == session['sha256'], 'IDENTITY')
    require(len(spec['symbols']) == len(set(spec['symbols'])) == 2, 'UNIVERSE')
    require(type(source['spec']['synthetic']) is bool and type(ref['synthetic']) is bool
            and source['spec']['synthetic'] == ref['synthetic'], 'AUTHENTICITY')
    require(digest(source) == bindings['source_sha256']
            and source['id'] == spec['source_version_id']
            and ref['id'] == bindings['reference_version_id'] == source['spec']['reference_version_id']
            and ref['content_sha256'] == bindings['reference_sha256'] == source['spec']['reference_sha256']
            and digest({k: ref[k] for k in reference_data.ReferenceImport.model_fields}) == ref['content_sha256']
            and digest(m['rules']) == bindings['rules_sha256']
            and session['content']['bindings'] == bindings, 'MATERIAL_BINDING')
    # Validate the declared unit contract, but never convert normalized rows twice.
    raw_normalization.Units.model_validate(source['spec']['units'])
    reference_data.ReferenceImport.model_validate({k: ref[k] for k in reference_data.ReferenceImport.model_fields})
    RuleSet.model_validate(m['rules'])
    first_cutoff = data.aware(days[0]['check']['decision_cutoff'])
    require(data.aware(ref['created_at']) <= first_cutoff
            and data.aware(m['rules_received_at']) <= first_cutoff, 'REFERENCE_RECEIVED_LATE')
    for index, item in enumerate(days):
        check = item['check']; rows = item['rows']; request = check['request']
        day = request['business_date']; cutoff = data.aware(check['decision_cutoff'])
        observed = data.aware(records[index]['content']['observed_at'] if index < len(records) else value['observed_at'])
        require(day == session['content']['sessions'][index]
                and cutoff == data.aware(day + 'T' + spec['signal_time'] + ':00+08:00')
                and cutoff <= observed <= data.aware(value['observed_at']), 'CLOCK')
        require(check['plan_id'] == plan['id'] and request['purpose'] == 'DAILY_REVIEW'
                and request['run_id'] == check['run']['id'] and check['run']['status'] == 'PUBLISHED'
                and check['material_checks'] == 'ENGINEERING_CHECKS_PASSED'
                and not check['issues'] and check['preparation_bindings'] == bindings
                and check['source_review']['source_sha256'] == bindings['source_sha256']
                and check['reference_review']['sha256'] == ref['content_sha256']
                and check['normalized_rows_sha256'] == digest(rows), 'DAILY_BINDING')
        require(len(rows) == 2 and {(r['symbol'], r['date']) for r in rows}
                == {(s, day) for s in spec['symbols']}, 'UNIVERSE')
        receipts = check['receipts']
        require(1 <= len(receipts) <= 2 and sum(r['rows'] for r in receipts) == 2, 'RECEIPTS')
        for receipt in receipts:
            require(EXPLICIT <= set(receipt['explicit_fields']), 'EXPLICIT_FACTS_REQUIRED')
            require(data.aware(receipt['received_at']) <= cutoff, 'RECEIVED_LATE')
        for row in rows:
            require(row['currency'] == 'CNY' and row['volume_unit'] == 'shares'
                    and row['amount_cny'] is not None, 'UNITS')
            require(row['price_type'] == 'raw' and row['company_action'] == 'NONE'
                    and row['revision'] == 1 and row['limit_up_price'] is not None
                    and row['limit_down_price'] is not None, 'ACTION_OR_PRICE')
            require(data.aware(row['event_time']) <= data.aware(row['available_at'])
                    <= data.aware(row['ingested_at']) <= cutoff
                    and any(data.aware(row['ingested_at']) == data.aware(r['received_at']) for r in receipts)
                    and data.aware(row['reference_available_at']) <= cutoff
                    and data.aware(row['reference_ingested_at']) == data.aware(ref['created_at']), 'ROW_TIME')
        # Reuse normalization/reference validators; do not infer a missing calendar,
        # permanent security identity, status interval or company-action fact.
        bars = [data.DailyBar.model_validate({k: r[k] for k in data.DailyBar.model_fields}) for r in rows]
        canonical, quality = data.canonical_rows(bars, value['observed_at'])
        canonical, quality = reference_data.bind_rows(canonical, quality, ref, source['spec']['synthetic'])
        require(not quality['issues'] and canonical == rows, 'CANONICAL_ROWS')
        if index < len(records):
            record = records[index]
            require(record['business_date'] == day and digest(record['content']) == record['sha256']
                    and record['content']['session_id'] == session['id']
                    and record['content']['previous_id'] == (records[index-1]['id'] if index else None)
                    and record['content']['material_proof'] == {'daily_check': check, 'rows_sha256': digest(rows)},
                    'PREVIOUS_BINDING')


def decode(frozen):
    """Return detached standard materials; valid hashes never confer trust."""
    try:
        require(isinstance(frozen, FrozenInput) and type(frozen.data) is bytes
                and 0 < len(frozen.data) <= MAX_BYTES and digest(frozen.data) == frozen.sha256, 'INTEGRITY')
        value = json.loads(frozen.data)
        require(encode(value) == frozen.data, 'CANONICAL_ENCODING')
        _validate(value)
        reviewed = [({**value['materials'], 'daily_check': d['check']}, d['rows']) for d in value['days']]
        return {k: value[k] for k in ('session', 'plan', 'records', 'observed_at')} | {'reviewed': reviewed}
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, RecursionError):
        require(False, 'INVALID')


def freeze(session, plan, reviewed, records, observed_at):
    """Freeze exactly the existing engine's arguments, without source I/O."""
    try:
        require(1 <= len(reviewed) <= 10, 'RANGE')
        materials = {k: reviewed[0][0][k] for k in MATERIAL_KEYS}
        require(all({k: m[k] for k in MATERIAL_KEYS} == materials for m, _ in reviewed), 'MATERIAL_CHANGED')
        value = {'schema': SCHEMA, 'session': session, 'plan': plan, 'records': records,
            'observed_at': observed_at, 'materials': materials,
            'days': [{'check': m['daily_check'], 'rows': rows} for m, rows in reviewed]}
        encoded = encode(value); frozen = FrozenInput(encoded, digest(encoded))
        decode(frozen)
        return frozen
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, RecursionError):
        require(False, 'INVALID')
