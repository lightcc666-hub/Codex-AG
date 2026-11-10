"""Versioned market-data snapshots. The API never treats fixture data as market evidence."""
from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

import pyarrow as pa
import pyarrow.parquet as pq
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .core import database, db, digest, now, uid
from .artifact_publication import owner_reference, pending_guard, pending_value
from .artifact_publication import register_owner, stage_file, bind_after_commit, verify_publication

router = APIRouter()
SHANGHAI = ZoneInfo("Asia/Shanghai")
SCHEMA_VERSION = "daily-bar-v1"
MAX_ROWS = 100_000


def failure(code: str, message: str, status: int = 422):
    raise HTTPException(status_code=status, detail={"code": code, "message": message})


def aware(value: str | datetime) -> datetime:
    try:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        failure("INVALID_TIME", "时间必须为带时区的 ISO 8601 格式")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        failure("TIMEZONE_REQUIRED", "时间必须包含时区")
    return parsed.astimezone(timezone.utc)


def ensure_schema(conn: sqlite3.Connection):
    conn.execute("""CREATE TABLE IF NOT EXISTS datasets (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, source TEXT NOT NULL,
        synthetic INTEGER NOT NULL, status TEXT NOT NULL, row_count INTEGER NOT NULL,
        created_at TEXT NOT NULL, content_sha256 TEXT NOT NULL UNIQUE,
        metadata TEXT NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS data_ingestion_runs (
        id TEXT PRIMARY KEY, dataset_id TEXT, status TEXT NOT NULL,
        started_at TEXT NOT NULL, finished_at TEXT NOT NULL, details TEXT NOT NULL)""")


def _publication_owner(var_dir, record):
    path = Path(var_dir).resolve() / 'business.sqlite'
    with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as conn:
        row = conn.execute('SELECT metadata FROM datasets WHERE id=?', (record['owner_id'],)).fetchone()
    if not row: return 'ORPHAN'
    metadata = json.loads(row[0])
    reference = owner_reference(metadata)
    return 'COMMITTED' if reference.get('publication_id') == record['id'] else 'UNKNOWN'


register_owner('dataset', _publication_owner)


def init_storage(var_dir):
    with database(var_dir) as conn:
        ensure_schema(conn)


class DailyBar(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(pattern=r"^(?:SH\.(?:600|601|603|605)[0-9]{3}|SZ\.(?:000|001|002|003)[0-9]{3})$")
    date: date
    open: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    high: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    low: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    close: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    volume: int = Field(ge=0, le=10**15, strict=True)
    amount_cny: Decimal | None = Field(default=None, ge=0, max_digits=24, decimal_places=6, allow_inf_nan=False)
    available_at: datetime
    event_time: datetime | None = None
    ingested_at: datetime | None = None
    revision: int = Field(default=1, ge=1, strict=True)
    trade_status: Literal["TRADING", "SUSPENDED", "DELISTED", "RISK_WARNING"] = "TRADING"
    limit_up_price: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=6)
    limit_down_price: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=6)
    price_type: Literal["raw"] = "raw"
    currency: Literal["CNY"] = "CNY"
    volume_unit: Literal["shares"] = "shares"
    company_action: Literal["NONE", "DIVIDEND", "SPLIT", "BONUS", "RIGHTS", "UNKNOWN"] = "NONE"

    @field_validator("available_at", "event_time", "ingested_at")
    @classmethod
    def timezone_required(cls, value):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("时间必须包含时区")
        return value.astimezone(timezone.utc) if value else value


class DatasetImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    source: str = Field(min_length=1, max_length=300)
    license: str = Field(min_length=1, max_length=1000)
    synthetic: bool = False
    reference_version_id: str | None = Field(default=None, pattern=r"^ref_[a-f0-9]{24}$")
    rows: list[DailyBar] = Field(min_length=1, max_length=MAX_ROWS)


def canonical_rows(bars: list[DailyBar], ingestion_time: str) -> tuple[list[dict], dict]:
    rows, issues, seen = [], [], set()
    for index, bar in enumerate(bars):
        row = bar.model_dump(mode="json")
        if row["amount_cny"] is None:
            row.pop("amount_cny")
        event = bar.event_time or datetime.combine(bar.date, time(15, 0), SHANGHAI).astimezone(timezone.utc)
        row["event_time"] = event.isoformat()
        row["available_at"] = bar.available_at.isoformat()
        # Supplied reception timestamps are provenance asserted by the importer, not proof of historical execution.
        row["ingested_at"] = bar.ingested_at.isoformat() if bar.ingested_at else ingestion_time
        row["instrument_id"] = bar.symbol
        row["session_scope"] = "regular_daily"
        key = (bar.symbol, bar.date.isoformat(), bar.revision)
        def issue(code, message):
            issues.append({"row": index, "symbol": bar.symbol, "date": str(bar.date), "code": code, "message": message})
        if key in seen:
            issue("DUPLICATE_KEY", "证券、日期、修订号重复")
        seen.add(key)
        if not (bar.low <= bar.open <= bar.high and bar.low <= bar.close <= bar.high):
            issue("INVALID_OHLC", "开盘价与收盘价必须位于最高最低价之间")
        if event.astimezone(SHANGHAI).date() != bar.date:
            issue("EVENT_DATE_MISMATCH", "事件时间与上海业务日期不一致")
        if event < datetime.combine(bar.date, time(15, 0), SHANGHAI).astimezone(timezone.utc):
            issue("DAILY_BAR_NOT_CLOSED", "完整日线事件时间不能早于收盘")
        if bar.available_at < event:
            issue("FUTURE_LEAKAGE", "日线可用时间不能早于事件发生时间")
        if aware(row["ingested_at"]) < bar.available_at:
            issue("INVALID_RECEPTION_TIME", "系统接收时间不能早于市场可用时间")
        if bar.trade_status in {"SUSPENDED", "DELISTED"} and bar.volume != 0:
            issue("INVALID_TRADE_STATUS", "停牌或已退市日不得具有成交量")
        if bar.amount_cny is not None and ((bar.volume == 0) != (bar.amount_cny == 0)):
            issue("VOLUME_AMOUNT_ZERO_CONFLICT", "成交量与成交额必须同时为零或同时为正；未知或舍入占位值不能当作真实零值")
        if bar.limit_up_price is not None and bar.limit_down_price is not None and bar.limit_down_price > bar.limit_up_price:
            issue("INVALID_PRICE_LIMITS", "跌停价不得高于涨停价")
        if bar.date.weekday() >= 5:
            issue("WEEKEND_BAR", "沪深主板日线不能使用周末交易日")
        rows.append(row)
    if any("amount_cny" in row for row in rows):
        for row in rows:
            row.setdefault("amount_cny", None)
    grouped: dict[tuple, list] = {}
    for row in rows:
        grouped.setdefault((row["symbol"], row["date"]), []).append(row)
    for key, values in grouped.items():
        ordered = sorted(values, key=lambda x: x["revision"])
        if any(aware(a["available_at"]) >= aware(b["available_at"]) for a, b in zip(ordered, ordered[1:])):
            issues.append({"symbol": key[0], "date": key[1], "code": "REVISION_TIME_ORDER", "message": "后续修订必须在更晚时点公开"})
    rows.sort(key=lambda row: (row["date"], row["symbol"], row["revision"]))
    warnings = [
        {"code": "UNVERIFIED_CALENDAR", "message": "仅核验周末；节假日历尚未连接授权数据，不能作为完整市场覆盖证明"},
        {"code": "UNIVERSE_NOT_VERIFIED", "message": "快照为用户提供的证券集合；上市退市、历史风险状态与成分股覆盖未经外部核验"},
        {"code": "CORPORATE_ACTIONS_NOT_VERIFIED", "message": "公司行为字段由导入者声明，真实行情需另行核对授权公司行为数据"},
    ]
    return rows, {"status": "FAIL" if issues else "PASS", "checks": ["unique_revision_key", "ohlc", "nonnegative_volume", "volume_amount_zero_consistency", "timezones", "daily_close_availability", "revision_order", "raw_cny_price", "shares_unit", "trade_status"], "issues": issues, "warnings": warnings, "rejected_rows": len({i.get('row') for i in issues if 'row' in i}), "schema_version": SCHEMA_VERSION}


def _write_parquet(path: Path, rows: list[dict]):
    prepared = []
    for row in rows:
        row = dict(row)
        for key in ["open", "high", "low", "close", "limit_up_price", "limit_down_price", "amount_cny"]:
            if key in row:
                row[key] = Decimal(row[key]) if row[key] is not None else None
        prepared.append(row)
    fields = []
    for key in prepared[0]:
        if key == "amount_cny":
            typ = pa.decimal128(24, 6)
        elif key in {"open", "high", "low", "close", "limit_up_price", "limit_down_price"}:
            typ = pa.decimal128(24, 6)
        elif key in {"volume", "revision"}:
            typ = pa.int64()
        else:
            typ = pa.string()
        fields.append(pa.field(key, typ))
    table = pa.Table.from_pylist(prepared, schema=pa.schema(fields))
    pq.write_table(table, path, compression="zstd")
    with path.open("rb") as fh:
        os.fsync(fh.fileno())
    if pq.ParquetFile(path).metadata.num_rows != len(rows):
        failure("PARQUET_VALIDATION", "写入行数核对失败", 500)


def publish_dataset(request: Request, body: DatasetImport, normalization_lineage=None, paged_ingestion_lineage=None):
    timestamp, run_id = now(), uid("ing")
    rows, quality = canonical_rows(body.rows, timestamp)
    schema_version = "daily-bar-v2" if any("amount_cny" in row for row in rows) else SCHEMA_VERSION
    quality["schema_version"] = schema_version
    reference = None
    if body.reference_version_id:
        from .reference_data import get_reference, bind_rows
        reference = get_reference(request.app.state.var_dir, body.reference_version_id)
        rows, quality = bind_rows(rows, quality, reference, body.synthetic)
    with db(request) as conn:
        ensure_schema(conn)
        if quality["status"] != "PASS":
            conn.execute("INSERT INTO data_ingestion_runs VALUES (?,?,?,?,?,?)", (run_id, None, "FAILED", timestamp, now(), json.dumps(quality, ensure_ascii=False)))
    if quality["status"] != "PASS":
        raise HTTPException(422, {"code": "DATA_QUALITY_FAILED", "message": "数据质量门禁未通过，未发布快照", "run_id": run_id, "quality_report": quality})
    # Reception time is audit provenance, excluded from identity for repeat imports without asserted reception time.
    identity_rows = [{k: v for k, v in row.items() if k != "ingested_at"} | ({"ingested_at": row["ingested_at"]} if bar.ingested_at else {}) for row, bar in zip(rows, sorted(body.rows, key=lambda b: (b.date, b.symbol, b.revision)))]
    content_sha = digest({**({"normalization_lineage": normalization_lineage} if normalization_lineage else {}), **({"paged_ingestion_lineage": paged_ingestion_lineage} if paged_ingestion_lineage else {}), **({"reference_version_id": reference["id"], "reference_sha256": reference["content_sha256"]} if reference else {}), "source": body.source, "license": body.license, "synthetic": body.synthetic, "schema": schema_version, "rows": identity_rows})
    dataset_id = "ds_" + content_sha[:24]
    with db(request) as conn:
        ensure_schema(conn)
        existing = conn.execute("SELECT metadata FROM datasets WHERE content_sha256=?", (content_sha,)).fetchone()
        if existing:
            pending_guard(json.loads(existing["metadata"]))
            conn.execute("INSERT INTO data_ingestion_runs VALUES (?,?,?,?,?,?)", (run_id, dataset_id, "DUPLICATE", timestamp, now(), json.dumps({"raw_rows": len(rows), "accepted_rows": 0, "duplicate_rows": len(rows)})))
            return {**json.loads(existing["metadata"]), "duplicate": True, "ingestion_run_id": run_id}
        folder = Path(request.app.state.var_dir) / "datasets"
        folder.mkdir(parents=True, exist_ok=True)
        temp_path = folder / f".{dataset_id}.{run_id}.tmp"
        try:
            def validate_parquet(path):
                table = pq.read_table(path)
                if table.num_rows != len(rows) or not {'symbol', 'date', 'open', 'high', 'low', 'close', 'volume'}.issubset(table.column_names):
                    failure('PARQUET_VALIDATION', '日线产物结构校验失败', 500)
            publication = stage_file(request.app.state.var_dir, 'dataset', dataset_id, run_id,
                lambda path: _write_parquet(path, rows), validate_parquet, f'datasets/{dataset_id}.parquet')
            checksum = publication['sha256']
            metadata = {
                "id": dataset_id, "name": body.name, "source": body.source, "license": body.license,
                "synthetic": body.synthetic, "status": "PASS", "row_count": len(rows), "created_at": timestamp,
                "content_sha256": content_sha, "sha256": checksum, "path": f"datasets/{dataset_id}.parquet",
                "start_date": rows[0]["date"], "end_date": rows[-1]["date"], "symbols": sorted({row["symbol"] for row in rows}),
                "schema_version": schema_version, "quality_report": quality,
                "manifest": {"format": "parquet", "schema_version": schema_version, "sha256": checksum, "row_count": len(rows), "immutable": True,
                    "currency": "CNY", "price_unit": "CNY/share", "volume_unit": "shares", "price_type": "raw", "timezone": "Asia/Shanghai",
                    "synthetic": body.synthetic, "source": body.source, "license": body.license, "warnings": quality["warnings"],
                    "universe_version": "importer-asserted-v1", "calendar_version": "weekday-only-unverified", "rule_set_id": "research-mainboard-v1",
                    "knowledge_modes": ["historical", "replay"], "actual_runtime_replay_verified": False},
                "reference_version_id": reference["id"] if reference else None,
                "reference_provenance": {key: reference[key] for key in ("id", "source", "source_version", "source_document", "license", "synthetic", "provenance", "provider_verified", "pit_provenance", "created_at", "content_sha256")} if reference else None,
                "contains_revisions": any(len(values) > 1 for values in _group_rows(rows).values()),
            }
            if normalization_lineage:
                metadata["normalization_lineage"] = normalization_lineage
                metadata["manifest"]["normalization_lineage"] = normalization_lineage
            if paged_ingestion_lineage:
                metadata["paged_ingestion_lineage"] = paged_ingestion_lineage
                metadata["manifest"]["paged_ingestion_lineage"] = paged_ingestion_lineage
                metadata["parent_dataset_id"] = paged_ingestion_lineage.get("parent_dataset_id")
            if reference:
                metadata["manifest"].update(reference_version_id=reference["id"], reference_sha256=reference["content_sha256"],
                    universe_version=reference["master_version"], calendar_version=reference["calendar_version"],
                    provider_verified=False, pit_provenance="IMPORTER_ASSERTED")
            metadata['publication_ref'] = publication
            metadata['publication_status'] = 'PUBLISHED'
            metadata['publication_protocol'] = 'artifact-publication-v1'
            conn.execute("INSERT INTO datasets VALUES (?,?,?,?,?,?,?,?,?)", (dataset_id, body.name, body.source, int(body.synthetic), "PASS", len(rows), timestamp, content_sha, json.dumps(pending_value(metadata), ensure_ascii=False)))
            conn.execute("INSERT INTO data_ingestion_runs VALUES (?,?,?,?,?,?)", (run_id, dataset_id, "COMPLETED", timestamp, now(), json.dumps({"raw_rows": len(rows), "accepted_rows": len(rows), "rejected_rows": 0, "request_count": 0, "source": "manual_import", "budget_consumed": "0"})))
            bind_after_commit(request.app.state.var_dir, publication['publication_id'])
            return {**metadata, "duplicate": False, "ingestion_run_id": run_id}
        finally:
            temp_path.unlink(missing_ok=True)


def _group_rows(rows):
    grouped = {}
    for row in rows:
        grouped.setdefault((row["symbol"], row["date"]), []).append(row)
    return grouped


def get_dataset_manifest(var_dir: str | Path, dataset_id: str, *, allow_withdrawn: bool = False) -> dict:
    path = Path(var_dir).resolve() / "business.sqlite"
    if not path.is_file():
        failure("DATASET_NOT_FOUND", "数据快照不存在", 404)
    conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        try:
            record = conn.execute("SELECT metadata FROM datasets WHERE id=?", (dataset_id,)).fetchone()
        except sqlite3.OperationalError as exc:
            if "no such table" not in str(exc):
                raise
            record = None
        if not record:
            failure("DATASET_NOT_FOUND", "数据快照不存在", 404)
        result = json.loads(record["metadata"])
        pending_guard(result)
        if not allow_withdrawn:
            from .data_withdrawals import assert_dataset_active
            assert_dataset_active(var_dir,dataset_id)
        if result["status"] not in {"PASS", "PASS_WITH_EXCLUSIONS"}:
            failure("DATASET_BLOCKED", "数据快照未通过发布门禁", 409)
        if result.get("publication_ref"):
            try:
                verify_publication(var_dir, result["publication_ref"])
            except HTTPException as exc:
                if isinstance(exc.detail, dict) and exc.detail.get('code') == 'ARTIFACT_CONTENT_INTEGRITY':
                    failure('DATASET_INTEGRITY', '数据文件摘要不符', 409)
                raise
            result['publication_status'] = 'PUBLISHED'
            result['publication_protocol'] = 'artifact-publication-v1'
        else:
            result['publication_status'] = 'LEGACY_DOMAIN_RECORD'
            result['publication_protocol'] = 'legacy-domain-and-hash' 
        if result.get("normalization_lineage") and not result.get("quarantine_identity"):
            from .raw_inputs import verify_dataset_lineage
            verify_dataset_lineage(var_dir, result)
        if result.get("paged_ingestion_lineage") and not result.get("quarantine_identity"):
            from .data_continuity import verify_dataset_lineage
            verify_dataset_lineage(var_dir, result)
        if result.get("quarantine_identity"):
            from .data_quarantine import verify_derivation
            verify_derivation(var_dir,result)
        return result
    finally:
        conn.close()


def load_rows(var_dir: str | Path, dataset_id: str, as_of: str | datetime | None = None, include_revisions: bool = False, knowledge_mode: str = "historical", *, allow_withdrawn: bool = False, include_excluded: bool = False) -> list[dict]:
    meta = get_dataset_manifest(var_dir, dataset_id, allow_withdrawn=allow_withdrawn)
    base = Path(var_dir).resolve()
    path = (base / meta["path"]).resolve()
    if not path.is_relative_to(base / "datasets"):
        failure("INVALID_DATASET_PATH", "快照路径不在指定目录", 409)
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != meta["sha256"]:
        failure("DATASET_INTEGRITY", "数据快照摘要不匹配，禁止继续使用", 409)
    if meta.get("reference_version_id"):
        from .reference_data import get_reference
        reference = get_reference(var_dir, meta["reference_version_id"])
        if reference["content_sha256"] != meta["manifest"]["reference_sha256"]:
            failure("REFERENCE_INTEGRITY", "快照引用的主数据日历版本摘要不匹配", 409)
    from .research_access import read_bounds
    research_bound=read_bounds(var_dir,meta,as_of)
    filters=[('date','>=',research_bound['start']),('date','<=',research_bound['end'])] if research_bound else None
    if research_bound and (meta.get('normalization_lineage') or meta.get('paged_ingestion_lineage')):
        failure('WALKFORWARD_NORMALIZED_INPUT_UNSUPPORTED','封存读取暂不支持需要全行语义复核的规范化派生快照',409)
    rows = pq.read_table(path,filters=filters).to_pylist() if filters else pq.read_table(path).to_pylist()
    if (pq.read_metadata(path).num_rows if research_bound else len(rows)) != meta["row_count"]:
        failure("DATASET_INTEGRITY", "数据快照行数不匹配", 409)
    for row in rows:
        for field in ["open", "high", "low", "close", "limit_up_price", "limit_down_price", "amount_cny"]:
            if row.get(field) is not None:
                row[field] = str(row[field])
    if meta.get("normalization_lineage"):
        from .raw_inputs import normalized_rows_hash
        if normalized_rows_hash(rows) != meta["normalization_lineage"]["normalized_rows_sha256"]:
            failure("NORMALIZATION_INTEGRITY", "标准化快照与固定换算结果不一致", 409)
    if meta.get("paged_ingestion_lineage") and not meta.get("quarantine_identity"):
        from .data_continuity import verify_dataset_rows
        verify_dataset_rows(var_dir, meta, rows)
    if not include_excluded and meta.get("excluded_ranges"):
        from .data_quarantine import filter_rows
        rows=filter_rows(rows,meta)
    if knowledge_mode not in {"historical", "replay"}:
        failure("INVALID_KNOWLEDGE_MODE", "knowledge_mode 必须为 historical 或 replay")
    if as_of is not None:
        cutoff = aware(as_of)
        rows = [row for row in rows if aware(row["available_at"]) <= cutoff and (knowledge_mode != "replay" or aware(row["ingested_at"]) <= cutoff and (not row.get("reference_ingested_at") or aware(row["reference_ingested_at"]) <= cutoff)) and (not row.get("reference_available_at") or aware(row["reference_available_at"]) <= cutoff)]
    elif knowledge_mode == "replay":
        failure("CUTOFF_REQUIRED", "运行重放必须提供明确截止时间")
    if not include_revisions:
        selected = {}
        for row in rows:
            key = row["symbol"], row["date"]
            previous = selected.get(key)
            if previous is None or (aware(row["available_at"]), row["revision"]) > (aware(previous["available_at"]), previous["revision"]):
                selected[key] = row
        rows = list(selected.values())
    return sorted(rows, key=lambda row: (row["date"], row["symbol"], row["revision"]))


@router.get("/datasets")
@router.get("/data/snapshots")
def datasets(request: Request):
    with db(request) as conn:
        ensure_schema(conn)
        items = [json.loads(row["metadata"]) for row in conn.execute("SELECT metadata FROM datasets ORDER BY created_at DESC")]
    for item in items:
        if item.get("normalization_lineage") or item.get("publication_ref") or item.get("publication_intent"):
            try:
                get_dataset_manifest(request.app.state.var_dir, item["id"])
            except HTTPException as exc:
                item["published_status"] = item["status"]
                item["status"] = "REVOKED" if isinstance(exc.detail,dict) and exc.detail.get("code")=="DATASET_REVOKED" else "BLOCKED"
                item["publication_status"] = "BLOCKED"
                item["integrity_error"] = exc.detail
    from .data_withdrawals import impact_overlay
    return {"items": [impact_overlay(request.app.state.var_dir,item,[item["id"]]) for item in items]}


@router.post("/datasets/import", status_code=201)
@router.post("/data/ingestion-runs", status_code=201)
def import_dataset(body: DatasetImport, request: Request):
    return publish_dataset(request, body)


def demo_payload() -> DatasetImport:
    rows = []
    current, day_index = date(2025, 1, 2), 0
    while day_index < 80:
        if current.weekday() < 5:
            for index, symbol in enumerate(["SH.600000", "SH.600036", "SZ.000001"]):
                price = Decimal(str(10 + index * 7 + day_index * (0.016 + index * .004) + math.sin(day_index / (4 + index)) * .5)).quantize(Decimal("0.01"))
                opening = (price - Decimal(str(math.sin(day_index) * .06))).quantize(Decimal("0.01"))
                rows.append({"symbol": symbol, "date": current.isoformat(), "open": str(opening), "high": str(max(price, opening) + Decimal("0.12")), "low": str(min(price, opening) - Decimal("0.12")), "close": str(price), "volume": 1_000_000 + day_index * 1000 + index * 500,
                    "available_at": datetime.combine(current, time(15, 5), SHANGHAI).isoformat(), "company_action": "NONE"})
            day_index += 1
        current += timedelta(days=1)
    return DatasetImport(name="合成日线演示 · 80 个工作日 / 3 只证券", source="deterministic-synthetic-fixture-v1", license="项目生成的合成数据，仅用于软件验证；不是真实市场数据", synthetic=True, rows=rows)


@router.post("/datasets/demo", status_code=201)
def demo(request: Request):
    return publish_dataset(request, demo_payload())


@router.get("/data/ingestion-runs")
def ingestion_runs(request: Request):
    with db(request) as conn:
        ensure_schema(conn)
        return {"items": [{**dict(row), "details": json.loads(row["details"])} for row in conn.execute("SELECT * FROM data_ingestion_runs ORDER BY started_at DESC LIMIT 200")]}


@router.get("/datasets/{dataset_id}")
def dataset_detail(dataset_id: str, request: Request):
    from .data_withdrawals import impact_overlay,withdrawal_status
    result=get_dataset_manifest(request.app.state.var_dir,dataset_id,allow_withdrawn=True)
    overlay=impact_overlay(request.app.state.var_dir,result,[dataset_id])
    if not overlay['reassessment']['new_runs_allowed']:
        overlay.update(published_status=result['status'],status='REVOKED')
    return overlay if overlay['reassessment']['status']=='REASSESSMENT_REQUIRED' or result.get('quarantine_identity') else result


@router.get("/data/quality-reports/{dataset_id}")
def dataset_quality(dataset_id: str, request: Request):
    from .data_withdrawals import impact_overlay
    result=get_dataset_manifest(request.app.state.var_dir,dataset_id,allow_withdrawn=True)["quality_report"]
    from .data_withdrawals import withdrawal_status
    overlay=impact_overlay(request.app.state.var_dir,result,[dataset_id])
    return overlay if overlay['reassessment']['status']=='REASSESSMENT_REQUIRED' else result


@router.get("/datasets/{dataset_id}/rows")
def dataset_rows(dataset_id: str, request: Request, as_of: str | None = None, limit: int = Query(default=1000, ge=1, le=5000), offset: int = Query(default=0, ge=0), knowledge_mode: Literal["historical", "replay"] = "historical"):
    rows = load_rows(request.app.state.var_dir, dataset_id, as_of, knowledge_mode=knowledge_mode)
    if rows:
        from .research_access import record_event
        record_event(request.app.state.var_dir,'DATA_READ',dataset_id=dataset_id,start_date=rows[0]['date'],end_date=rows[-1]['date'],actor=request.state.actor,details={'path':'dataset_rows','as_of':as_of,'knowledge_mode':knowledge_mode})
    return {"items": rows[offset:offset+limit], "total": len(rows), "offset": offset, "limit": limit, "next_offset": offset + limit if offset + limit < len(rows) else None}


class AsOfQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    snapshot_id: str
    instrument_ids: list[str] = Field(default_factory=list, max_length=1000)
    fields: list[str] = Field(default_factory=list, max_length=30)
    decision_time: datetime
    knowledge_mode: Literal["historical", "replay"] = "historical"
    availability_policy_id: Literal["daily-close-v1"] = "daily-close-v1"

    @field_validator("decision_time")
    @classmethod
    def validate_timezone(cls, value):
        if value.tzinfo is None:
            raise ValueError("必须提供带时区决策时间")
        return value


@router.post("/data/as-of-query")
def as_of_query(body: AsOfQuery, request: Request):
    rows = load_rows(request.app.state.var_dir, body.snapshot_id, body.decision_time, knowledge_mode=body.knowledge_mode)
    if body.instrument_ids:
        rows = [row for row in rows if row["instrument_id"] in body.instrument_ids]
    fields = set(body.fields)
    allowed = set(DailyBar.model_fields) | {"instrument_id", "session_scope", "reference_version_id", "reference_available_at", "reference_ingested_at", "historical_name"}
    if not fields.issubset(allowed):
        failure("UNKNOWN_FIELDS", "包含未登记的数据字段")
    latest = max((row["available_at"] for row in rows), default=None)
    versions = [{"instrument_id": row["instrument_id"], "date": row["date"], "revision": row["revision"]} for row in rows]
    if fields:
        rows = [{key: value for key, value in row.items() if key in fields | {"instrument_id", "date", "revision", "available_at"}} for row in rows]
    if rows:
        from .research_access import record_event
        record_event(request.app.state.var_dir,'DATA_READ',dataset_id=body.snapshot_id,start_date=min(r['date'] for r in rows),end_date=max(r['date'] for r in rows),actor=request.state.actor,details={'path':'as_of_query','decision_time':body.decision_time.isoformat()})
    return {"items": rows, "actual_versions": versions, "latest_available_at": latest, "knowledge_mode": body.knowledge_mode, "availability_policy_id": body.availability_policy_id, "lineage_id": body.snapshot_id, "isolated_reasons": [], "limitations": ["历史可用性依据导入者声明；运行重放的接收时间未经外部证明"]}
