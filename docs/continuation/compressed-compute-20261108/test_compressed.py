import copy
import hashlib
import json
from pathlib import Path
import random
import sys
import types
import zlib

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compressed import load

p = load()
old_folder = Path(__file__).resolve().parents[1] / 'segmented-compute-20261108'
source = (old_folder / 'test_prototype.py').read_bytes()
assert hashlib.sha256(source).hexdigest() == 'a0309edb60e11cf00552e33b945f3773d0a6a206b3277baa74bf097488422dde'
prior = types.ModuleType('_segmented_tests_with_compressed_variant')
prior.__file__ = str(old_folder / 'test_prototype.py')
exec(compile(source, prior.__file__, 'exec'), prior.__dict__)
prior.p = p
# Reuse semantic assertions intact. Raw stored-block size is deliberately a
# different encoding property and is checked explicitly below instead.
for name, value in vars(prior).items():
    if name.startswith('test_') and name != 'test_chunk_and_scalar_boundaries':
        globals()[name] = value


def segment(role, raw):
    blocks = {}; keys = []
    for start in range(0, len(raw), p.BLOCK):
        part = raw[start:start + p.BLOCK]; key = p.block_id(role, part)
        blocks[key] = p.encode_block(part); keys.append(key)
    return {'role': role, 'bytes': len(raw), 'sha256': p.sha(raw), 'blocks': keys}, blocks


def test_exact_raw_boundary_compressed_storage_and_scalar_limit():
    raw = b'x' * p.BLOCK; key = p.block_id('rows', raw); wire = p.encode_block(raw)
    assert len(wire) < p.BLOCK and p.wire_header(wire) == p.BLOCK
    budget = p.Budget(); assert p.decode_block('rows', key, wire, p.BLOCK, budget) == raw
    assert budget.read_bytes == len(wire) + len(raw) and budget.references == 1
    with pytest.raises(p.Rejected, match='RAW_BLOCK_BUDGET'): p.encode_block(raw + b'x')
    assert p.bounded({'x': 'y' * p.SCALAR_BYTES})
    with pytest.raises(p.Rejected, match='SCALAR_BUDGET'): p.bounded({'x': 'y' * (p.SCALAR_BYTES + 1)})


def test_incompressible_full_block_is_explicitly_rejected():
    raw = random.Random(0).randbytes(p.BLOCK)  # deterministic self-authored bytes
    with pytest.raises(p.Rejected, match='PACKED_BLOCK_BUDGET'): p.encode_block(raw)


def test_stored_packet_guard_exact_boundary_and_one_byte_over():
    # This tests framing only; the deliberately invalid stream must still fail
    # decompression. Passing framing is never reported as accepting its content.
    wire = p.HEADER.pack(p.MAGIC, 1) + b'x' * (p.BLOCK - p.HEADER.size)
    assert len(wire) == p.BLOCK and p.wire_header(wire) == 1
    with pytest.raises(p.Rejected, match='PACKED_BLOCK_BUDGET'): p.wire_header(wire + b'x')
    with pytest.raises(p.Rejected): p.decode_block('rows', '0' * 64, wire, 1, p.Budget())


@pytest.mark.parametrize('mutation', ['changed', 'truncated', 'trailing', 'concatenated', 'magic', 'length', 'role', 'old_version'])
def test_corrupted_or_confused_compressed_blocks(mutation):
    raw = b'self-authored' * 1000; key = p.block_id('rows', raw); wire = p.encode_block(raw)
    role = 'rows'
    if mutation == 'changed': wire = wire[:-1] + bytes([wire[-1] ^ 1])
    elif mutation == 'truncated': wire = wire[:-1]
    elif mutation == 'trailing': wire += b'extra'
    elif mutation == 'concatenated': wire += zlib.compress(b'second-stream')
    elif mutation == 'magic': wire = b'OTHER123' + wire[8:]
    elif mutation == 'length': wire = p.HEADER.pack(p.MAGIC, len(raw) - 1) + wire[p.HEADER.size:]
    elif mutation == 'role': role = 'batches'
    else: key = p.sha(b'SYNTHETIC_SEGMENTED_COMPUTE_P0\0rows\0' + raw)
    with pytest.raises(p.Rejected): p.decode_block(role, key, wire, len(raw), p.Budget())


def test_bomb_caps_output_and_never_flushes(monkeypatch):
    packed = zlib.compress(b'x' * (8 * 1024 * 1024))
    wire = p.HEADER.pack(p.MAGIC, p.BLOCK) + packed
    real_factory = zlib.decompressobj; observed = []
    class Watched:
        def __init__(self): self.inner = real_factory()
        def decompress(self, value, maximum):
            assert maximum == p.BLOCK + 1
            raw = self.inner.decompress(value, maximum); observed.append(len(raw)); return raw
        def flush(self): pytest.fail('unbounded flush forbidden')
        def __getattr__(self, name): return getattr(self.inner, name)
    monkeypatch.setattr(zlib, 'decompressobj', Watched)
    with pytest.raises(p.Rejected, match='COMPRESSED_STREAM_BOUNDS'):
        p.decode_block('rows', '0' * 64, wire, p.BLOCK, p.Budget())
    assert observed == [p.BLOCK + 1]


def test_declared_bomb_and_budget_reject_before_zlib(monkeypatch):
    wire = p.encode_block(b'a' * 100)
    monkeypatch.setattr(zlib, 'decompressobj', lambda: pytest.fail('must preflight before decompression'))
    oversized = p.HEADER.pack(p.MAGIC, p.BLOCK + 1) + wire[p.HEADER.size:]
    with pytest.raises(p.Rejected, match='PACKED_HEADER'): p.decode_block('r', '0' * 64, oversized, p.BLOCK, p.Budget())
    budget = p.Budget(); budget.read_bytes = p.READ_BYTES - len(wire) - 99
    with pytest.raises(p.Rejected, match='READ_BUDGET'): p.decode_block('r', '0' * 64, wire, 100, budget)


@pytest.mark.parametrize('kind', ['nodes', 'depth', 'noncanonical', 'duplicate_keys', 'part_bytes'])
def test_decoded_structure_and_logical_bounds_survive_compression(kind):
    if kind == 'nodes': raw = p.canonical([None] * p.NODES)
    elif kind == 'depth': raw = ('[' * (p.DEPTH + 1) + '0' + ']' * (p.DEPTH + 1)).encode()
    elif kind == 'noncanonical': raw = b'{ "a":1}'
    elif kind == 'duplicate_keys': raw = b'{"a":1,"a":1}'
    else: raw = p.canonical(['x' * 100 for _ in range(21000)])
    desc, blocks = segment('rows', raw)
    with pytest.raises(p.Rejected): p.read_part('rows', desc, blocks, p.Budget())


def test_later_chunk_damage_cannot_publish_partial_state():
    coordinator = p.Coordinator(); frozen, rows = prior.fixture()
    frozen['model']['padding'] = ['self-authored-' + str(i) for i in range(12000)]
    from apps.api.core import digest
    frozen['model_sha256'] = digest(frozen['model'])
    candidate, expected, _ = prior.call(coordinator, frozen, rows, '2025-01-06')
    keys = candidate[0]['frozen']['blocks']; assert len(keys) > 2
    wire = candidate[1][keys[1]]; candidate[1][keys[1]] = wire[:-1]
    before = coordinator._state; decodes = p.codec_stats()['decompress_calls']
    with pytest.raises(p.Rejected): coordinator.execute(candidate, **expected)
    assert coordinator._state is before and p.codec_stats()['decompress_calls'] >= decodes + 2


def test_old_request_version_is_not_accepted():
    coordinator = p.Coordinator(); frozen, rows = prior.fixture()
    candidate, expected, _ = prior.call(coordinator, frozen, rows, '2025-01-06')
    candidate[0]['version'] = 'SYNTHETIC_SEGMENTED_COMPUTE_P0'
    with pytest.raises(p.Rejected, match='VERSION'): coordinator.execute(candidate, **expected)
    assert not coordinator.receipts


def test_duplicate_queries_do_not_increase_compressed_charge():
    from concurrent.futures import ThreadPoolExecutor
    coordinator = p.Coordinator(); frozen, rows = prior.fixture()
    candidate, expected, _ = prior.call(coordinator, frozen, rows, '2025-01-06')
    result, ref, facts = coordinator.execute(candidate, **expected)
    charge = sum(map(len, coordinator.blocks.values())) + sum(map(len, coordinator.receipts.values()))
    assert charge == facts['archive_bytes']
    with ThreadPoolExecutor(max_workers=2) as pool:
        repeats = list(pool.map(lambda _: coordinator.execute(candidate, **expected), range(2)))
    assert all(value[0] == result and value[1] == ref and value[2]['duplicate'] for value in repeats)
    assert charge == sum(map(len, coordinator.blocks.values())) + sum(map(len, coordinator.receipts.values()))


def test_transport_declared_sum_refused_before_decode(monkeypatch):
    coordinator = p.Coordinator(); frozen, rows = prior.fixture()
    candidate, expected, _ = prior.call(coordinator, frozen, rows, '2025-01-06')
    wire = p.encode_block(b'z' * p.BLOCK)
    candidate = (candidate[0], {str(i): wire for i in range(p.UNIQUE_BYTES // p.BLOCK + 1)})
    monkeypatch.setattr(zlib, 'decompressobj', lambda: pytest.fail('transport must be bounded before zlib'))
    with pytest.raises(p.Rejected, match='TRANSPORT_EXPANSION'): coordinator.execute(candidate, **expected)
    assert not coordinator.receipts
