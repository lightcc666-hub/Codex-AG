"""Immutable, importer-declared securities and calendar reference versions.

These contracts validate consistency, not the authority of a data provider.
"""
from __future__ import annotations
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from .core import database, db, digest, now

router = APIRouter()


def reject(code, message, status=422):
    raise HTTPException(status, {'code': code, 'message': message})


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class TimedInterval(StrictModel):
    effective_from: date
    effective_to: date | None = None  # exclusive
    available_at: datetime

    @field_validator('available_at')
    @classmethod
    def zoned(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError('available_at必须包含时区')
        return value.astimezone(timezone.utc)

    @model_validator(mode='after')
    def interval(self):
        if self.effective_to is not None and self.effective_to <= self.effective_from:
            raise ValueError('历史有效区间必须非空，结束日期不包含在区间内')
        return self


class NameHistory(TimedInterval):
    name: str = Field(min_length=1, max_length=100)


class StatusHistory(TimedInterval):
    status: Literal['TRADING', 'SUSPENDED', 'RISK_WARNING', 'DELISTED']


class Instrument(StrictModel):
    instrument_id: str = Field(pattern=r'^ins_[A-Za-z0-9_-]{1,80}$')
    exchange: Literal['SH', 'SZ']
    local_code: str = Field(pattern=r'^[0-9]{6}$')
    security_type: Literal['STOCK'] = 'STOCK'
    board: Literal['MAINBOARD'] = 'MAINBOARD'
    currency: Literal['CNY'] = 'CNY'
    listed_at: date
    delisted_at: date | None = None
    name_history: list[NameHistory] = Field(min_length=1, max_length=500)
    status_history: list[StatusHistory] = Field(min_length=1, max_length=500)

    @model_validator(mode='after')
    def scope_and_intervals(self):
        prefixes = ('600', '601', '603', '605') if self.exchange == 'SH' else ('000', '001', '002', '003')
        if not self.local_code.startswith(prefixes):
            raise ValueError('仅接受沪深主板股票，代码必须与交易所一致')
        if self.delisted_at is not None and self.delisted_at <= self.listed_at:
            raise ValueError('退市日期必须晚于上市日期')
        for history in (self.name_history, self.status_history):
            ordered = sorted(history, key=lambda item: item.effective_from)
            for left, right in zip(ordered, ordered[1:]):
                if left.effective_to is None or left.effective_to > right.effective_from:
                    raise ValueError('同一版本内历史区间不能重叠；更正须导入新版本')
        return self


class CalendarDay(StrictModel):
    exchange: Literal['SH', 'SZ']
    date: date
    is_open: bool = Field(strict=True)
    available_at: datetime
    reason: str = Field(default='', max_length=300)

    @field_validator('available_at')
    @classmethod
    def zoned(cls, value):
        return TimedInterval.zoned(value)


class ReferenceImport(StrictModel):
    name: str = Field(min_length=1, max_length=120)
    source: str = Field(min_length=1, max_length=300)
    source_version: str = Field(min_length=1, max_length=120)
    license: str = Field(min_length=1, max_length=1000)
    source_document: str = Field(min_length=1, max_length=2000)
    synthetic: bool = Field(strict=True)
    provenance: Literal['synthetic_fixture', 'manual_declaration']
    coverage_start: date
    coverage_end: date
    instruments: list[Instrument] = Field(min_length=1, max_length=10000)
    calendar: list[CalendarDay] = Field(min_length=2, max_length=7320)

    @model_validator(mode='after')
    def consistency(self):
        if self.synthetic != (self.provenance == 'synthetic_fixture'):
            raise ValueError('合成标记与来源声明不一致')
        days = (self.coverage_end - self.coverage_start).days + 1
        if not 1 <= days <= 3660:
            raise ValueError('覆盖区间必须为1至3660个自然日')
        ids = [item.instrument_id for item in self.instruments]
        symbols = [(item.exchange, item.local_code) for item in self.instruments]
        if len(set(ids)) != len(ids) or len(set(symbols)) != len(symbols):
            raise ValueError('永久证券ID和交易所代码在版本内均须唯一')
        expected = {(exchange, self.coverage_start + timedelta(days=i)) for exchange in ('SH', 'SZ') for i in range(days)}
        actual = [(day.exchange, day.date) for day in self.calendar]
        if len(actual) != len(set(actual)) or set(actual) != expected:
            raise ValueError('日历必须完整覆盖沪深两个交易所的每个自然日（含休市日），不能缺失或重复')
        if any(day.is_open and day.date.weekday() >= 5 for day in self.calendar):
            raise ValueError('本研究契约不允许周末作为沪深主板交易日')
        return self


def init_storage(var_dir):
    with database(var_dir) as conn:
        conn.executescript('''
        CREATE TABLE IF NOT EXISTS reference_versions(
          id TEXT PRIMARY KEY, content_sha256 TEXT NOT NULL UNIQUE,
          created_at TEXT NOT NULL, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS instrument_registry(
          instrument_id TEXT PRIMARY KEY, exchange TEXT NOT NULL, local_code TEXT NOT NULL,
          UNIQUE(exchange,local_code));
        CREATE TRIGGER IF NOT EXISTS reference_versions_no_update BEFORE UPDATE ON reference_versions
          BEGIN SELECT RAISE(ABORT,'reference versions are immutable'); END;
        CREATE TRIGGER IF NOT EXISTS reference_versions_no_delete BEFORE DELETE ON reference_versions
          BEGIN SELECT RAISE(ABORT,'reference versions are immutable'); END;
        CREATE TRIGGER IF NOT EXISTS instrument_registry_no_update BEFORE UPDATE ON instrument_registry
          BEGIN SELECT RAISE(ABORT,'instrument identity is permanent'); END;
        CREATE TRIGGER IF NOT EXISTS instrument_registry_no_delete BEFORE DELETE ON instrument_registry
          BEGIN SELECT RAISE(ABORT,'instrument identity is permanent'); END;
        ''')


def materialize(record):
    payload = json.loads(record['payload'])
    content = digest(payload)
    if content != record['content_sha256'] or record['id'] != 'ref_' + content[:24]:
        reject('REFERENCE_INTEGRITY', '主数据日历版本摘要不匹配', 409)
    return {**payload, 'id': record['id'], 'created_at': record['created_at'],
            'content_sha256': content, 'master_version': 'master_' + digest(payload['instruments']),
            'calendar_version': 'calendar_' + digest(payload['calendar']),
            'instrument_count': len(payload['instruments']), 'calendar_count': len(payload['calendar']),
            'provider_verified': False, 'pit_provenance': 'IMPORTER_ASSERTED',
            'schema_version': 'reference-data-v1', 'immutable': True,
            'limitations': ['历史可用时间由导入者声明，未完成真实供应商核验',
                            '当前不支持证券代码迁移；完整历史交易规则、公司行为与指数股票池另行验证']}


def get_reference(var_dir, reference_id):
    path = Path(var_dir).resolve() / 'business.sqlite'
    if not path.exists():
        reject('REFERENCE_NOT_FOUND', '主数据日历版本不存在', 404)
    conn = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
    conn.row_factory = sqlite3.Row
    try:
        try:
            record = conn.execute('SELECT * FROM reference_versions WHERE id=?', (reference_id,)).fetchone()
        except sqlite3.OperationalError:
            record = None
        if record is None:
            reject('REFERENCE_NOT_FOUND', '主数据日历版本不存在', 404)
        return materialize(record)
    finally:
        conn.close()


@router.post('/data/reference-versions', status_code=201)
def import_reference(body: ReferenceImport, request: Request):
    payload = body.model_dump(mode='json')
    payload['instruments'].sort(key=lambda item: item['instrument_id'])
    for item in payload['instruments']:
        for key in ('name_history', 'status_history'):
            item[key].sort(key=lambda interval: interval['effective_from'])
    payload['calendar'].sort(key=lambda day: (day['date'], day['exchange']))
    content = digest(payload)
    identifier = 'ref_' + content[:24]
    with db(request) as conn:
        for item in payload['instruments']:
            prior = conn.execute('SELECT * FROM instrument_registry WHERE instrument_id=? OR (exchange=? AND local_code=?)',
                                 (item['instrument_id'], item['exchange'], item['local_code'])).fetchall()
            if any((row['instrument_id'], row['exchange'], row['local_code']) !=
                   (item['instrument_id'], item['exchange'], item['local_code']) for row in prior):
                reject('INSTRUMENT_IDENTITY_CONFLICT', '永久证券ID或代码已有其他映射；当前不支持代码迁移', 409)
        existing = conn.execute('SELECT * FROM reference_versions WHERE id=?', (identifier,)).fetchone()
        if existing:
            return {**materialize(existing), 'duplicate': True}
        for item in payload['instruments']:
            conn.execute('INSERT OR IGNORE INTO instrument_registry VALUES(?,?,?)',
                         (item['instrument_id'], item['exchange'], item['local_code']))
        stamp = now()
        conn.execute('INSERT INTO reference_versions VALUES(?,?,?,?)',
                     (identifier, content, stamp, json.dumps(payload, ensure_ascii=False)))
    return {**get_reference(request.app.state.var_dir, identifier), 'duplicate': False}


@router.get('/data/reference-versions')
def list_references(request: Request):
    with db(request) as conn:
        items = [materialize(row) for row in conn.execute('SELECT * FROM reference_versions ORDER BY created_at DESC')]
    return {'items': [{k: v for k, v in item.items() if k not in ('instruments', 'calendar')} for item in items]}


@router.get('/data/reference-versions/{reference_id}')
def reference_detail(reference_id: str, request: Request):
    return get_reference(request.app.state.var_dir, reference_id)


def active_interval(history, day):
    return next((item for item in history if item['effective_from'] <= day and
                 (item['effective_to'] is None or day < item['effective_to'])), None)


def bind_rows(rows, quality, reference, synthetic):
    """Conservative validation of imported rows; never infer absent sessions."""
    instruments = {item['exchange'] + '.' + item['local_code']: item for item in reference['instruments']}
    calendar = {(item['exchange'], item['date']): item for item in reference['calendar']}
    issues = quality['issues']
    reference_issue_count = 0
    rejected = set()
    observed = {(row['symbol'], row['date']) for row in rows}
    def issue(code, message, row=None):
        nonlocal reference_issue_count
        reference_issue_count += 1
        if row and (row['symbol'], row['date']) in observed:
            rejected.add((row['symbol'], row['date']))
        if reference_issue_count <= 2000:
            issues.append({'code': code, 'message': message, **({'symbol': row['symbol'], 'date': row['date']} if row else {})})
    if reference['synthetic'] and not synthetic:
        issue('SYNTHETIC_REFERENCE', '合成主数据日历不能绑定为真实来源行情')
    if rows[0]['date'] < reference['coverage_start'] or rows[-1]['date'] > reference['coverage_end']:
        issue('REFERENCE_COVERAGE', '行情日期超出主数据日历覆盖范围')
    for row in rows:
        instrument = instruments.get(row['symbol'])
        if instrument is None:
            issue('UNKNOWN_INSTRUMENT', '未登记的证券不得发布', row)
            continue
        row['instrument_id'] = instrument['instrument_id']
        row['reference_version_id'] = reference['id']
        row['reference_ingested_at'] = reference['created_at']
        if row['date'] < instrument['listed_at'] or (instrument['delisted_at'] and row['date'] >= instrument['delisted_at']):
            issue('OUTSIDE_LISTING', '行情日期不在证券上市有效期内', row)
        day = calendar.get((instrument['exchange'], row['date']))
        status = active_interval(instrument['status_history'], row['date'])
        name = active_interval(instrument['name_history'], row['date'])
        if day is None or not day['is_open']:
            issue('CALENDAR_CLOSED_OR_MISSING', '休市或未覆盖日期不能发布日线', row)
        if status is None or name is None:
            issue('REFERENCE_HISTORY_MISSING', '缺少该日证券名称或状态历史', row)
        elif status['status'] != row['trade_status']:
            issue('STATUS_MISMATCH', '行情状态与版本化历史状态不一致', row)
        available = [item['available_at'] for item in (day, status, name) if item]
        if available:
            stamp = max(datetime.fromisoformat(value) for value in available)
            row['reference_available_at'] = stamp.isoformat()
            if stamp > datetime.fromisoformat(row['available_at']):
                issue('REFERENCE_NOT_AVAILABLE', '证券状态或日历在该行情可用时点尚不可知', row)
        if name:
            row['historical_name'] = name['name']
    # Only the observed symbol universe is requested. A broader reference is not a mandate to import every security.
    selected = {row['symbol'] for row in rows}
    present = {(row['symbol'], row['date']) for row in rows}
    span = (date.fromisoformat(rows[-1]['date']) - date.fromisoformat(rows[0]['date'])).days + 1
    if len(selected) * span > 1_000_000:
        issue('REFERENCE_SCAN_BUDGET', '本次完整性检查超过一百万证券日，请缩小导入范围')
    else:
        for symbol in sorted(selected & instruments.keys()):
            instrument = instruments[symbol]
            for offset in range(span):
                day = (date.fromisoformat(rows[0]['date']) + timedelta(days=offset)).isoformat()
                session = calendar.get((instrument['exchange'], day))
                listed = day >= instrument['listed_at'] and (instrument['delisted_at'] is None or day < instrument['delisted_at'])
                if session and session['is_open'] and listed and (symbol, day) not in present:
                    issue('MISSING_OPEN_DAY_BAR', '交易日缺数不能冒充休市或静默补值', {'symbol': symbol, 'date': day})
    quality['status'] = 'FAIL' if issues else 'PASS'
    quality['reference_issue_count'] = reference_issue_count
    quality['reference_issues_truncated'] = reference_issue_count > 2000
    quality['reference_rejected_rows'] = sum((row['symbol'], row['date']) in rejected for row in rows)
    quality['checks'] += ['reference_integrity', 'permanent_instrument_identity', 'calendar_coverage', 'historical_status', 'reference_availability', 'open_day_completeness']
    quality['warnings'] = [item for item in quality['warnings'] if item['code'] not in ('UNVERIFIED_CALENDAR', 'UNIVERSE_NOT_VERIFIED')]
    quality['warnings'] += [
        {'code': 'REFERENCE_IMPORTER_ASSERTED', 'message': '已按绑定主数据日历检查；来源和历史可用时间仍是导入者声明，未经供应商核验'},
        {'code': 'RULES_NOT_VERIFIED', 'message': '历史交易规则、上市初期限制与完整市场覆盖尚未核验；不得作为实盘或策略准入证据'}]
    return rows, quality
