"""Synthetic Parquet golden/rejection cases; no real-provider qualification."""
from datetime import date, datetime, timezone
from decimal import Decimal
import io
import sys

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi import HTTPException

from apps.api.raw_parquet import decode_parquet
from apps.api.raw_normalization import normalize_bytes, Units
from apps.api.raw_inputs import RawUpload

pytestmark = pytest.mark.skipif(sys.platform != 'linux', reason='Linux hard-limit decoder')


def encoded(table, **kwargs):
    stream = io.BytesIO()
    pq.write_table(table, stream, **kwargs)
    return stream.getvalue()


def golden():
    return pa.table({'symbol': ['SH.600000'], 'date': [date(2026, 10, 12)],
                     'open': [Decimal('10.125000')], 'high': [Decimal('11.000000')],
                     'low': [Decimal('10.000000')], 'close': [Decimal('10.500000')],
                     'volume': pa.array([100], type=pa.int64()), 'amount': [Decimal('1050.000000')],
                     'available_at': [datetime(2026, 10, 12, 8, tzinfo=timezone.utc)]})


def test_parquet_exact_decimal_and_iso_normalization():
    raw = encoded(golden())
    assert decode_parquet(raw)[0]['open'] == '10.125000'
    units = Units(volume='shares', amount='CNY', price='CNY_PER_SHARE')
    rows = normalize_bytes(raw, 'parquet', units, '2026-10-13T00:00:00+00:00')
    assert Decimal(rows[0]['amount_cny']) == Decimal('1050')
    assert Decimal(rows[0]['open']) == Decimal('10.125')
    assert rows[0]['date'] == '2026-10-12'
    assert rows[0]['volume'] == 100


@pytest.mark.parametrize('table', [
    pa.table({'open': [10.5]}),
    pa.table({'unknown': ['x']}),
    pa.table({'open': [[1, 2]]}),
    pa.table({'symbol': [b'bytes']}),
    pa.table({'symbol': ['x' * 4097]}),
    pa.table({'available_at': [datetime(2026, 10, 12)]}),
    pa.table({'symbol': []}),
    pa.Table.from_arrays([pa.array(['a']), pa.array(['b'])], names=['symbol', 'symbol']),
])
def test_parquet_rejects_unsafe_or_ambiguous_schema(table):
    with pytest.raises(HTTPException) as error:
        decode_parquet(encoded(table))
    assert error.value.status_code == 422


def test_parquet_rejects_footer_bomb_and_input_limit():
    for raw in (b'PAR1' + b'x' * 12 + (1048577).to_bytes(4, 'little') + b'PAR1',
                b'x' * (5 * 1024 * 1024 + 1)):
        with pytest.raises(HTTPException):
            decode_parquet(raw)


def test_parquet_rejects_many_rowgroups():
    with pytest.raises(HTTPException):
        decode_parquet(encoded(pa.table({'symbol': ['SH.600000'] * 129}), row_group_size=1))


def test_parquet_rejects_compressed_output_expansion():
    # Small compressed original, >32MiB decoded strings; no partial result returned.
    raw = encoded(pa.table({'symbol': ['x' * 4096] * 9000}), compression='zstd')
    assert len(raw) < 5 * 1024 * 1024
    with pytest.raises(HTTPException):
        decode_parquet(raw)


def test_parquet_unsupported_platform_fails_closed(monkeypatch):
    monkeypatch.setattr(sys, 'platform', 'win32')
    with pytest.raises(HTTPException) as error:
        decode_parquet(b'PAR1xxxxPAR1')
    assert error.value.status_code == 503


def test_parquet_timeout_is_explicit(monkeypatch):
    import subprocess
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired('fixed-child', 15)
    monkeypatch.setattr(subprocess, 'run', timeout)
    with pytest.raises(HTTPException) as error:
        decode_parquet(b'PAR1xxxxPAR1')
    assert error.value.detail['code'] == 'PARQUET_TIMEOUT'


def test_upload_accepts_parquet_declaration():
    assert RawUpload(file_name='daily.parquet', format='parquet', content_base64='UEFSMQ==',
                     source='synthetic', license='test', synthetic=True).format == 'parquet'
