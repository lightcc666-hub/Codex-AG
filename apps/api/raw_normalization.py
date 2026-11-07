"""Strict, explicit-unit daily-bar normalization; no data acquisition or I/O."""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, localcontext
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from .data import DailyBar, MAX_ROWS

CONVERTER_VERSION = 'daily-units-v1'
REQUIRED = {'symbol', 'date', 'open', 'high', 'low', 'close', 'volume', 'amount', 'available_at'}
UNIT_FIELDS = {'amount_unit', 'volume_unit', 'price_unit'}
PRICE_FIELDS = {'open', 'high', 'low', 'close', 'limit_up_price', 'limit_down_price'}
MAX_AMOUNT = Decimal('999999999999999999.999999')


def reject(code, message):
    raise HTTPException(status_code=422, detail={'code': code, 'message': message})


class Units(BaseModel):
    model_config = ConfigDict(extra='forbid')
    volume: Literal['shares', 'lots']
    shares_per_lot: Literal[100] | None = None
    amount: Literal['CNY', 'THOUSAND_CNY']
    price: Literal['CNY_PER_SHARE']

    @model_validator(mode='before')
    @classmethod
    def explicit_lot_size(cls, value):
        if isinstance(value, dict):
            if value.get('volume') == 'lots' and (type(value.get('shares_per_lot')) is not int or value['shares_per_lot'] != 100):
                raise ValueError('lots 必须显式声明 shares_per_lot=100')
            if value.get('volume') == 'shares' and 'shares_per_lot' in value:
                raise ValueError('shares 不得声明 shares_per_lot')
        return value


def factors(units: Units) -> dict[str, str]:
    return {'volume_to_shares': '100' if units.volume == 'lots' else '1',
            'amount_to_cny': '1000' if units.amount == 'THOUSAND_CNY' else '1',
            'price_to_cny_per_share': '1'}


def decimal_value(value, field):
    # Bound before arithmetic/conversion to prevent exponent and coefficient bombs.
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
        reject('INVALID_NUMBER', f'{field} 必须为明确的有限十进制数')
    text = str(value)
    if len(text) > 128 or not re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?', text):
        reject('INVALID_NUMBER', f'{field} 数值格式无效或超长')
    try:
        number = Decimal(text)
    except InvalidOperation:
        reject('INVALID_NUMBER', f'{field} 数值无效')
    components = number.as_tuple()
    if not number.is_finite() or len(components.digits) > 64 or not -100 <= components.exponent <= 30:
        reject('NUMBER_OUT_OF_RANGE', f'{field} 数值精度或指数超限')
    return number


def converted(value, factor, maximum, decimals, field):
    number = decimal_value(value, field)
    if number < 0:
        reject('NEGATIVE_QUANTITY', f'{field} 不能为负数')
    with localcontext() as context:
        context.prec = 80
        if number > maximum / factor:
            reject('NUMBER_OUT_OF_RANGE', f'{field} 换算后超出范围')
        result = number * factor
        if result != result.quantize(Decimal(1).scaleb(-decimals)):
            reject('FRACTIONAL_QUANTITY' if decimals == 0 else 'AMOUNT_PRECISION', f'{field} 换算后精度不满足契约，禁止舍入')
        return result


def timestamp(value, field):
    if not isinstance(value, str):
        reject('INVALID_TIME', f'{field} 必须为带时区 ISO 时间')
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError
        return parsed
    except (ValueError, OverflowError):
        reject('INVALID_TIME', f'{field} 必须为带时区 ISO 时间')


def business_date(value):
    # Pydantic accepts midnight timestamps/epoch values as dates. Raw files must
    # explicitly declare the Shanghai business date, without guessing a timezone.
    try:
        if not isinstance(value, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
            raise ValueError
        date.fromisoformat(value)
    except ValueError:
        reject('INVALID_BUSINESS_DATE', 'date 必须为有效的 YYYY-MM-DD 上海业务日期；不自动转换时间戳或带时区时刻')


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            reject('DUPLICATE_JSON_KEY', 'JSON 对象含重复字段')
        result[key] = value
    return result


def read_rows(content, format):
    if format == 'parquet':
        from .raw_parquet import decode_parquet
        yield from decode_parquet(content)
        return
    if format not in ('csv', 'json'):
        reject('UNSUPPORTED_FORMAT', '只支持 csv、JSON 数组或受限 Parquet 格式')
    if not isinstance(content, bytes):
        reject('INVALID_CONTENT', '原始输入必须为字节')
    try:
        text = content.decode('utf-8-sig')
    except UnicodeDecodeError:
        reject('INVALID_ENCODING', '原始输入必须使用 UTF-8')
    if format == 'json':
        def nonfinite(_):
            reject('INVALID_NUMBER', 'JSON 禁止非有限数值')
        try:
            rows = json.loads(text, parse_float=Decimal, parse_int=Decimal,
                              parse_constant=nonfinite, object_pairs_hook=unique_object)
        except (ValueError, RecursionError, InvalidOperation):
            reject('INVALID_JSON', 'JSON 格式无效')
        if not isinstance(rows, list):
            reject('INVALID_JSON', 'JSON 顶层必须为数组')
        if not 1 <= len(rows) <= MAX_ROWS:
            reject('ROW_LIMIT', f'行数必须介于 1 和 {MAX_ROWS}')
        yield from rows
    else:
        reader = csv.reader(io.StringIO(text, newline=''), strict=True)
        try:
            headers = next(reader, None)
            if not headers or len(headers) != len(set(headers)):
                reject('INVALID_CSV_HEADER', 'CSV 必须含唯一字段名表头')
            if not REQUIRED.issubset(headers):
                reject('MISSING_FIELDS', 'CSV 缺少标准化必需字段')
            count = 0
            for values in reader:
                if len(values) != len(headers):
                    reject('RAGGED_CSV', 'CSV 每行字段数量必须与表头一致')
                count += 1
                if count > MAX_ROWS:
                    reject('ROW_LIMIT', f'行数不得超过 {MAX_ROWS}')
                yield dict(zip(headers, values))
            if count == 0:
                reject('ROW_LIMIT', '输入必须包含数据行')
        except csv.Error:
            reject('INVALID_CSV', 'CSV 格式无效')


def normalize_bytes(content: bytes, format: str, units: Units, received_at: str) -> list[dict]:
    received = timestamp(received_at, 'received_at')
    allowed = (set(DailyBar.model_fields) - {'amount_cny'}) | {'amount'} | UNIT_FIELDS
    conversion = factors(units)
    rows = []
    for source in read_rows(content, format):
        if not isinstance(source, dict):
            reject('INVALID_ROW', '每行必须为字段对象')
        if set(source) - allowed:
            reject('UNKNOWN_FIELDS', '输入含未知字段或非原始成交额字段')
        if not REQUIRED.issubset(source):
            reject('MISSING_FIELDS', '数据行缺少标准化必需字段')
        business_date(source['date'])
        for key, declared in [('amount_unit', units.amount), ('volume_unit', units.volume), ('price_unit', units.price)]:
            if key in source and source[key] != declared:
                reject('UNIT_CONFLICT', '行单位声明与导入单位契约冲突')
        row = {key: value for key, value in source.items() if key not in UNIT_FIELDS | {'amount'}}
        for field in PRICE_FIELDS & row.keys():
            if row[field] is not None:
                row[field] = decimal_value(row[field], field)
        if 'ingested_at' in source:
            timestamp(source['ingested_at'], 'ingested_at')
        timestamp(source['available_at'], 'available_at')
        if row.get('event_time') is not None:
            timestamp(row['event_time'], 'event_time')
        row['ingested_at'] = received
        row['volume'] = int(converted(source['volume'], Decimal(conversion['volume_to_shares']), Decimal(10**15), 0, 'volume'))
        row['amount_cny'] = converted(source['amount'], Decimal(conversion['amount_to_cny']), MAX_AMOUNT, 6, 'amount')
        if 'revision' in row:
            revision = row['revision']
            if isinstance(revision, bool) or not isinstance(revision, (str, int, Decimal)) or not re.fullmatch(r'[1-9]\d{0,17}', str(revision)):
                reject('INVALID_REVISION', 'revision 必须为正整数')
            row['revision'] = int(revision)
        try:
            rows.append(DailyBar.model_validate(row).model_dump(mode='json'))
        except ValidationError:
            reject('INVALID_DAILY_BAR', '数据行不满足标准日线契约')
    return rows
