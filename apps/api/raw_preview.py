"""Bounded, nonpublishing inspection of retained originals; never an admission token.

GET rereads immutable metadata and bytes on every request. Local records describe
receipt/registration, not historical provider availability or protection against a
privileged local database rewrite. Publication independently repeats its checks.
"""
from __future__ import annotations

from datetime import date
from contextlib import closing
from pathlib import Path
import re
import sqlite3
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import ValidationError

from . import baostock_candidate, data, raw_inputs, raw_normalization as converter, reference_data
from .core import digest

router = APIRouter()
MAX_BYTES = 65536
MAX_ROWS = 128
MAX_DEPTH = 8
MAX_REFERENCE_BYTES = 262144
MAX_DATE_SPAN = 366
EXPLICIT_FIELDS = {'price_type', 'trade_status', 'company_action', 'currency',
                   'event_time', 'limit_up_price', 'limit_down_price'}
BAOSTOCK_ERRORS = {
    'BAOSTOCK_CSV_BYTES': '原件须为1字节至64 KiB，超限整件拒绝',
    'BAOSTOCK_CSV_ENCODING': '仅严格按 UTF-8 解码（可含 BOM）；不探测或转码 GBK',
    'BAOSTOCK_CSV_HEADER': '须恰含 date,code,open,high,low,close,volume,amount,adjustflag,tradestatus,isST 各一列；不支持额外列或其他分隔符',
    'BAOSTOCK_CSV_ROW_SHAPE': '数据行列数须与表头一致，单元格须非空且不超过40字符',
    'BAOSTOCK_CSV_SYMBOL': 'code 须为明确小写 sh. 或 sz. 加六位 ASCII 数字的受限代码；不补零或猜交易所',
    'BAOSTOCK_CSV_DATE': 'date 须为有效 YYYY-MM-DD 日期，不推断时区',
    'BAOSTOCK_CSV_DUPLICATE': '同证券同日期重复或冲突，整件拒绝，不覆盖或去重',
    'BAOSTOCK_CSV_SYMBOL_BUDGET': '窄格式仅支持沪深各最多一只证券的代码形状，不证明实际证券身份',
    'BAOSTOCK_CSV_DATE_BUDGET': '日期跨度最多7个自然日，不等于交易日完整性已核实',
    'BAOSTOCK_CSV_ROWS': '窄格式最多14行，整件拒绝，不截断',
    'BAOSTOCK_CSV_ADJUSTMENT': 'adjustflag 必须逐行为字面3（文件声明未复权）；不改变复权价格',
    'BAOSTOCK_CSV_NUMBER': '行情字段须为不超界的有限非负 ASCII 十进制数，保留字面精度，不补丢失小数',
    'BAOSTOCK_CSV_OHLC': 'OHLC 内部关系不符或含零价格；本窄格式不猜测停牌填充值',
    'BAOSTOCK_CSV_ACTIVITY': '成交量与成交额的零值声明冲突；不据此猜测停牌',
    'BAOSTOCK_CSV_STATUS': 'tradestatus 与 isST 均须明确为字面0或1；空值或未知值不得默认补0',
    'BAOSTOCK_CSV_SUSPENSION': '停牌声明须满足成交量和成交额均为0、OHLC相等；未核实前一交易日收盘价，不补价',
    'BAOSTOCK_CSV_EMPTY': 'CSV 没有数据行；空结果不代表已接收到行情',
    'BAOSTOCK_CSV_SYNTAX': 'CSV 引号或行结构无效；原件未被修改',
}


def reject(code, message):
    raise HTTPException(422, {'code': code, 'message': message})


def json_depth(content):
    # Scan before json.loads; quoted braces/escaped quotes do not count as nesting.
    depth = 0
    quoted = escaped = False
    for byte in content:
        if quoted:
            if escaped: escaped = False
            elif byte == 92: escaped = True
            elif byte == 34: quoted = False
        elif byte == 34: quoted = True
        elif byte in (91, 123):
            depth += 1
            if depth > MAX_DEPTH:
                reject('PREVIEW_JSON_DEPTH', '样本 JSON 嵌套超过 8 层；请提供平面日线记录数组')
        elif byte in (93, 125): depth -= 1


def bounded_reference(var, identifier):
    # A single read statement also bounds retrieval before decoding the payload.
    with closing(sqlite3.connect((Path(var) / 'business.sqlite').as_uri() + '?mode=ro', uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        record = conn.execute('''SELECT id,content_sha256,created_at,
            CASE WHEN length(CAST(payload AS BLOB))<=? THEN payload END AS payload
            FROM reference_versions WHERE id=?''', (MAX_REFERENCE_BYTES, identifier)).fetchone()
        if record is None:
            reject('REFERENCE_NOT_FOUND', '参考版本不存在；请先导入可核查的证券主数据和交易日历')
        if record['payload'] is None:
            reject('PREVIEW_REFERENCE_LIMIT', '参考版本超过 256 KiB 小样预检限额；本入口未检查该版本')
        return reference_data.materialize(record)


def inspect(var, identifier, units, reference_id, format_profile='project-daily-v1'):
    meta = raw_inputs.read_record(var, 'raw_files', identifier)
    if (identifier != 'raw_' + digest(meta['declaration'])[:24]
            or meta['raw_sha256'] != meta['declaration']['raw_sha256']):
        raw_inputs.reject('RAW_INTEGRITY', '原件声明摘要不匹配')
    converter.timestamp(meta['received_at'], 'received_at')
    result = {'schema': 'raw-intake-preview-v1', 'id': identifier, 'raw_sha256': meta['raw_sha256'],
              'format_profile': format_profile,
              'server_received_at': meta['received_at'], 'row_count': None, 'status': 'BLOCKED',
              'issues': [], 'warnings': [
                  {'code': 'DECLARATIONS_NOT_VERIFIED', 'message': '来源、用途许可及历史可用时间仍是导入者声明；本地接收记录不证明供应商首次可用时间'},
                  {'code': 'NOT_FORWARD_ADMISSION', 'message': '预检不发布、不进入账本、不授予许可；历史补录不计真实观察日，真实运行和交易保持关闭'},
                  {'code': 'RULES_AND_ACTIONS_UNVERIFIED', 'message': '涨跌停价格、证券状态和公司行为仍需可信资料核实；检查一致不代表历史事实已获验证'},
              ], 'checks': {'format': 'NOT_RUN', 'units': 'NOT_RUN', 'reference': 'NOT_RUN'},
              'provided_fields': [], 'reference': None, 'timing': None, 'normalized_rows_sha256': None,
              'limits': {'bytes': MAX_BYTES, 'rows': MAX_ROWS, 'reference_bytes': MAX_REFERENCE_BYTES,
                         'json_depth': MAX_DEPTH, 'date_span_days': MAX_DATE_SPAN},
              'published': False, 'authorization': 'UNVERIFIED', 'provider_verified': False,
              'real_runtime_enabled': False, 'effective_forward_days': 0, 'live_enabled': False, 'broker_calls': 0}
    if format_profile == 'baostock-daily-csv-v1':
        result['limits'] = baostock_candidate.CSV_LIMITS.copy()

    def issue(code, message, **extra):
        result['issues'].append({'code': code, 'message': message, **extra})

    stage = 'format'
    try:
        if type(meta['size_bytes']) is not int or not 1 <= meta['size_bytes'] <= MAX_BYTES:
            reject('PREVIEW_SIZE_LIMIT', '小样预检仅支持 1 字节至 64 KiB 原件；未截断或检查部分内容')
        if meta['format'] not in ('csv', 'json'):
            reject('PREVIEW_FORMAT_LIMIT', '小样预检仅支持 UTF-8 CSV 或 JSON 数组；不解码 Parquet')
        content = raw_inputs.read_blob(var, meta['raw_sha256'], MAX_BYTES)
        if len(content) != meta['size_bytes']:
            raw_inputs.reject('RAW_INTEGRITY', '原件长度与留存记录不符')
        if format_profile == 'baostock-daily-csv-v1':
            if meta['format'] != 'csv':
                reject('BAOSTOCK_CSV_FORMAT', '此显式预检格式仅支持 UTF-8 逗号 CSV；不自动识别或转换其他导出格式')
            try:
                projection = baostock_candidate.inspect_csv(content)
            except baostock_candidate.CandidateError as exc:
                reject(str(exc), BAOSTOCK_ERRORS.get(str(exc), 'BaoStock 窄格式检查失败，未生成部分诊断行情'))
            result['source_projection'] = {**projection, 'source_declaration': meta['source'],
                'license_declaration': meta['license'], 'synthetic': meta['synthetic'],
                'provenance': meta['provenance'], 'provider_verified': False}
            result['row_count'] = len(projection['rows'])
            result['provided_fields'] = sorted(projection['columns'])
            result['checks']['format'] = 'PASS'
            for code, message in (
                ('BAOSTOCK_UNITS_UNVERIFIED', '官方K线定义成交量为股、成交额为人民币元；尚未验证此原件的来源及单位遵循该定义，不换算或生成标准行情'),
                ('BAOSTOCK_REQUEST_UNVERIFIED', 'CSV 不含可核验请求参数；字段或复权标记不证明实际查询频率、范围与完整性'),
                ('BAOSTOCK_TIMING_UNVERIFIED', '只有本项目实际接收时间；业务日期不证明时区、事件时间或历史首次可用时间'),
                ('BAOSTOCK_REFERENCE_UNVERIFIED', '状态/ST枚举及停牌行内一致性已检查；交易日历、历史身份与状态真实性、前收盘、涨跌停和公司行为仍未核实'),
                ('BAOSTOCK_DIAGNOSTIC_ONLY', '本格式仅诊断列与字面值；来源和用途仍未审核，不发布、不进入账本')):
                issue(code, message)
            return result
        if meta['format'] == 'json': json_depth(content)
        source_rows = []
        for item in converter.read_rows(content, meta['format']):
            if len(source_rows) >= MAX_ROWS:
                reject('PREVIEW_ROW_LIMIT', '小样预检最多 128 行；整件拒绝，未将前 128 行标为通过')
            if not isinstance(item, dict): reject('INVALID_ROW', '每行必须为字段对象')
            source_rows.append(item)
        result['row_count'] = len(source_rows)
        result['provided_fields'] = converter.safe_fields(sorted(set.intersection(*(set(r) for r in source_rows))))
        for index, item in enumerate(source_rows):
            location = {'format': meta['format'], 'record': index + (2 if meta['format'] == 'csv' else 1)}
            missing = sorted(converter.REQUIRED - item.keys())
            if missing: issue('MISSING_FIELDS', '数据行缺少标准化必需字段', fields=missing, location={**location, 'fields': missing})
            if set(item) - converter.RAW_FIELDS: issue('UNKNOWN_FIELDS', '输入含未知字段；不回显列名或单元格内容', location={**location, 'fields': []})
            explicit = sorted(k for k in EXPLICIT_FIELDS if k not in item or item[k] in (None, ''))
            if explicit: issue('EXPLICIT_FIELDS_REQUIRED', '请按可核查资料明确状态、未复权类型、公司行为、币种、事件时间和涨跌停价格；不补默认事实', fields=explicit, location={**location, 'fields': explicit})
        if result['issues']:
            result['checks']['format'] = 'FAIL'
        else:
            result['checks']['format'] = 'PASS'
        if units is None: issue('UNITS_REQUIRED', '请明确成交量、成交额和价格单位；按手计量需确认每手 100 股')
        if reference_id is None: issue('REFERENCE_REQUIRED', '未选择主数据日历；交易日、上市和证券状态仍未检查')
        if result['checks']['format'] != 'PASS' or units is None: return result

        stage = 'units'
        normalized = converter.normalize_bytes(content, meta['format'], units, meta['received_at'])
        rows, quality = data.canonical_rows([data.DailyBar.model_validate(r) for r in normalized], meta['received_at'])
        # Same conversion checksum as explicit publication, before reference fields.
        checksum = raw_inputs.normalized_rows_hash(rows)
        result['checks']['units'] = 'PASS' if quality['status'] == 'PASS' else 'FAIL'
        times = [data.aware(r['available_at']) for r in rows]
        result['timing'] = {'declared_available_at_first': min(times).isoformat(),
                            'declared_available_at_last': max(times).isoformat(),
                            'provider_first_availability_verified': False}
        if any(r['company_action'] != 'NONE' for r in rows):
            issue('COMPANY_ACTION_REVIEW_REQUIRED', '存在公司行为或未知标记，需独立核对；本预检不处理分红除权或税后收益')
        stage = 'reference'
        if reference_id is not None:
            span = (date.fromisoformat(rows[-1]['date']) - date.fromisoformat(rows[0]['date'])).days + 1
            if span > MAX_DATE_SPAN:
                reject('PREVIEW_DATE_SPAN_LIMIT', '小样预检日期跨度不得超过 366 个自然日；未执行参考完整性扫描')
            reference = bounded_reference(var, reference_id)
            converter.timestamp(reference['created_at'], 'received_at')
            rows, quality = reference_data.bind_rows(rows, quality, reference, meta['synthetic'])
            result['reference'] = {'id': reference['id'], 'sha256': reference['content_sha256'],
                                   'server_registered_at': reference['created_at'], 'authority': 'IMPORTER_ASSERTED_UNVERIFIED'}
            result['checks']['reference'] = 'PASS' if quality['status'] == 'PASS' else 'FAIL'
        for q in quality['issues']: issue(q['code'], q['message'])
        result['warnings'].extend({'code': q['code'], 'message': q['message']} for q in quality['warnings'])
        if not result['issues']:
            result['status'] = 'CHECKS_PASSED'
            result['normalized_rows_sha256'] = checksum
    except HTTPException as exc:
        if exc.status_code != 422: raise  # integrity or access failures are never a successful preview
        result['checks'][stage] = 'FAIL'
        detail = exc.detail
        extra = {}
        fields = getattr(exc, 'normalization_fields', None)
        if fields: extra['fields'] = fields
        location = getattr(exc, 'normalization_location', None)
        if location: extra['location'] = location
        issue(detail['code'], detail['message'], **extra)
    return result


@router.get('/data/raw-files/{raw_id}/preview')
def preview(raw_id: str, request: Request, response: Response,
            format_profile: Literal['project-daily-v1', 'baostock-daily-csv-v1'] = 'project-daily-v1',
            volume: Literal['shares', 'lots'] | None = None,
            amount: Literal['CNY', 'THOUSAND_CNY'] | None = None,
            price: Literal['CNY_PER_SHARE'] | None = None,
            shares_per_lot: Literal['100'] | None = None,
            reference_version_id: str | None = Query(None, pattern=r'^ref_[a-f0-9]{24}$')):
    response.headers['Cache-Control'] = 'no-store'
    if not re.fullmatch(r'raw_[a-f0-9]{24}', raw_id): reject('INVALID_RAW_ID', '原件标识格式无效')
    allowed = {'format_profile', 'volume', 'amount', 'price', 'shares_per_lot', 'reference_version_id'}
    keys = list(request.query_params.keys())
    if set(keys) - allowed or any(len(request.query_params.getlist(k)) != 1 for k in keys):
        reject('INVALID_PREVIEW_QUERY', '预检参数不得重复或含未知字段')
    if format_profile == 'baostock-daily-csv-v1' and any(v is not None for v in
            (volume, amount, price, shares_per_lot, reference_version_id)):
        reject('BAOSTOCK_PROFILE_DIAGNOSTIC_ONLY', 'BaoStock 窄格式仅做原件诊断；单位或参考版本参数不能解除其阻断')
    units = None
    if any(v is not None for v in (volume, amount, price, shares_per_lot)):
        try:
            units = converter.Units.model_validate({k: v for k, v in {'volume': volume, 'amount': amount, 'price': price,
                'shares_per_lot': 100 if shares_per_lot is not None else None}.items() if v is not None})
        except ValidationError:
            reject('UNITS_INCOMPLETE', '单位必须完整明确；按手计量仅支持显式每手 100 股，按股不得再填每手股数')
    return inspect(request.app.state.var_dir, raw_id, units, reference_version_id, format_profile)
