"""Bounded Parquet decoder. Child imports Arrow only after Linux hard limits.

This is resource containment, not an OS network sandbox. The child receives no
credentials or application imports and does not implement network access.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

MAX_INPUT = 5 * 1024 * 1024
MAX_OUTPUT = 32 * 1024 * 1024
MAX_FOOTER = 1024 * 1024
ALLOWED = frozenset('symbol date open high low close volume amount available_at event_time ingested_at revision trade_status limit_up_price limit_down_price price_type currency volume_unit company_action amount_unit price_unit'.split())
MONEY = frozenset('open high low close amount limit_up_price limit_down_price'.split())


def decode_parquet(content: bytes) -> list[dict]:
    from fastapi import HTTPException

    def reject(code, status=422):
        raise HTTPException(status, {'code': code, 'message': 'Parquet 原件未通过受限解码；原件保留，未发布快照'})

    if sys.platform != 'linux':
        reject('PARQUET_PROTECTION_UNAVAILABLE', 503)
    if not isinstance(content, bytes) or not 12 <= len(content) <= MAX_INPUT:
        reject('PARQUET_INPUT_LIMIT')
    # No user-supplied paths, switches, modules or scripts enter the command.
    env = {'PATH': os.defpath, 'OPENBLAS_NUM_THREADS': '1', 'OMP_NUM_THREADS': '1',
           'MKL_NUM_THREADS': '1', 'NUMEXPR_NUM_THREADS': '1', 'ARROW_NUM_THREADS': '1'}
    with tempfile.TemporaryFile() as output:
        try:
            result = subprocess.run([sys.executable, '-I', str(Path(__file__).resolve()), '--decode'],
                                    input=content, stdout=output, stderr=subprocess.DEVNULL,
                                    env=env, timeout=15, check=False)
        except subprocess.TimeoutExpired:
            reject('PARQUET_TIMEOUT')
        except OSError:
            reject('PARQUET_PROTECTION_UNAVAILABLE', 503)
        if result.returncode != 0:
            reject('PARQUET_RESOURCE_OR_FORMAT_REJECTED')
        size = output.tell()
        if not 0 < size <= MAX_OUTPUT:
            reject('PARQUET_OUTPUT_LIMIT')
        output.seek(0)
        try:
            rows = [json.loads(line) for line in output]
        except (ValueError, UnicodeError):
            reject('PARQUET_OUTPUT_INVALID')
        if not 1 <= len(rows) <= 100000:
            reject('PARQUET_ROW_LIMIT')
        return rows


def _decode_child():
    import resource
    # Set hard limits before importing any native decoder.
    resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
    resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_OUTPUT, MAX_OUTPUT))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    from datetime import date, datetime
    from decimal import Decimal
    import pyarrow as pa
    import pyarrow.parquet as pq

    pa.set_cpu_count(1)
    pa.set_io_thread_count(1)
    # Legacy Python extension restoration must never invoke pickle.
    pa.PyExtensionType.set_auto_load(False)
    try:
        pa.unregister_extension_type('arrow.py_extension_type')
    except pa.ArrowKeyError:
        pass
    raw = sys.stdin.buffer.read(MAX_INPUT + 1)
    if not 12 <= len(raw) <= MAX_INPUT or raw[:4] != b'PAR1' or raw[-4:] != b'PAR1':
        raise ValueError('header')
    footer = int.from_bytes(raw[-8:-4], 'little')
    if not 0 < footer <= min(MAX_FOOTER, len(raw) - 12):
        raise ValueError('footer')
    parquet = pq.ParquetFile(pa.BufferReader(raw), thrift_string_size_limit=MAX_FOOTER,
                             thrift_container_size_limit=100000)
    schema = parquet.schema_arrow
    if not 1 <= len(schema) <= 32 or len(set(schema.names)) != len(schema) or set(schema.names) - ALLOWED:
        raise ValueError('columns')
    if not 1 <= parquet.metadata.num_rows <= 100000 or not 1 <= parquet.num_row_groups <= 128:
        raise ValueError('shape')
    for field in schema:
        kind = field.type
        if (isinstance(kind, pa.BaseExtensionType)
            or any(key.startswith(b'ARROW:extension:') for key in (field.metadata or {}))):
            raise ValueError('extension')
        supported = (pa.types.is_string(kind) or pa.types.is_large_string(kind)
                     or pa.types.is_int64(kind) or pa.types.is_decimal128(kind)
                     or pa.types.is_date(kind) or pa.types.is_timestamp(kind) or pa.types.is_null(kind))
        if not supported:
            raise ValueError('unsupported scalar')
        if field.name in MONEY and not (pa.types.is_string(kind) or pa.types.is_large_string(kind)
                or pa.types.is_int64(kind) or pa.types.is_decimal128(kind) or pa.types.is_null(kind)):
            raise ValueError('money precision')
        if pa.types.is_timestamp(kind) and not kind.tz:
            raise ValueError('timezone required')
    total = 0
    count = 0
    for batch in parquet.iter_batches(batch_size=1024, use_threads=False):
        for row in batch.to_pylist():
            count += 1
            if count > 100000:
                raise ValueError('rows')
            for key, value in row.items():
                if isinstance(value, Decimal):
                    if not value.is_finite():
                        raise ValueError('finite decimal')
                    value = str(value)
                elif isinstance(value, datetime):
                    if value.tzinfo is None or value.utcoffset() is None:
                        raise ValueError('timezone required')
                    value = value.isoformat()
                elif isinstance(value, date):
                    value = value.isoformat()
                if isinstance(value, str) and len(value.encode('utf-8')) > 4096:
                    raise ValueError('string limit')
                row[key] = value
            encoded = (json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(',', ':')) + '\n').encode('utf-8')
            total += len(encoded)
            if total > MAX_OUTPUT:
                raise ValueError('output limit')
            sys.stdout.buffer.write(encoded)
    if count != parquet.metadata.num_rows:
        raise ValueError('row count')
    sys.stdout.buffer.flush()


if __name__ == '__main__':
    if sys.platform != 'linux' or sys.argv[1:] != ['--decode']:
        sys.exit(2)
    try:
        _decode_child()
    except Exception:
        sys.exit(3)
