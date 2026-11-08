"""Hash-pinned, private compressed variant of the isolated P0 experiment.

No production registration or mutation of the old module. Logical limits and
the coordinator are reused unchanged; only block storage/reading and transport
preflight are adapted. Test-provided expected identities are NOT authentication.
"""
import hashlib
import json
from pathlib import Path
import struct
import threading
import time
import types
import zlib

BASE_SHA256 = '82e58523078347d383f99002e63fd0f7034c2110751d27b0b606276b5629472d'
VERSION = 'SYNTHETIC_SEGMENTED_ZLIB_P1'
HEADER = struct.Struct('>8sI')
MAGIC = b'AGSCZ1\0\0'


def load():
    path = Path(__file__).resolve().parents[1] / 'segmented-compute-20261108/prototype.py'
    source = path.read_bytes()
    if hashlib.sha256(source).hexdigest() != BASE_SHA256:
        raise ValueError('PINNED_PROTOTYPE_CHANGED')
    p = types.ModuleType('_isolated_segmented_zlib_p1')
    p.__file__ = str(path)
    # Compile the SAME bytes that were hashed; no second loader read.
    exec(compile(source, str(path), 'exec'), p.__dict__)
    p.VERSION = VERSION
    p.BASE_SHA256 = BASE_SHA256
    p.HEADER = HEADER; p.MAGIC = MAGIC; p.zlib = zlib
    stats_lock = threading.Lock()
    stats = {'compress_calls': 0, 'compression_seconds': 0.0, 'compressed_raw_bytes': 0,
             'compressed_wire_bytes': 0, 'decompress_calls': 0, 'decompression_seconds': 0.0,
             'decoded_bytes': 0, 'decoded_wire_bytes': 0, 'decode_failures': 0,
             'max_decoded_block': 0, 'max_wire_block': 0}

    def record(**values):
        with stats_lock:
            for key, value in values.items():
                stats[key] = max(stats[key], value) if key.startswith('max_') else stats[key] + value

    def codec_stats():
        with stats_lock:
            return dict(stats)

    def header(wire, expected=None):
        p.require(type(wire) is bytes and HEADER.size < len(wire) <= p.BLOCK, 'PACKED_BLOCK_BUDGET')
        magic, size = HEADER.unpack(wire[:HEADER.size])
        p.require(magic == MAGIC and 0 < size <= p.BLOCK, 'PACKED_HEADER')
        if expected is not None:
            p.require(type(expected) is int and size == expected, 'PACKED_LENGTH')
        return size

    def encode_block(raw):
        p.require(type(raw) is bytes and 0 < len(raw) <= p.BLOCK, 'RAW_BLOCK_BUDGET')
        started = time.perf_counter()
        wire = HEADER.pack(MAGIC, len(raw)) + zlib.compress(raw, level=6)
        record(compress_calls=1, compression_seconds=time.perf_counter() - started,
               compressed_raw_bytes=len(raw), compressed_wire_bytes=len(wire))
        # Explicitly no raw fallback: incompressible full blocks may be refused.
        header(wire, len(raw))
        record(max_wire_block=len(wire))
        return wire

    def decode_block(role, key, wire, expected, budget):
        header(wire, expected)
        # Reserve BOTH compressed input and declared output before touching zlib.
        # The descriptor, not just the packet header, supplies expected length.
        budget.consume(len(wire) + expected, reference=True)
        started = time.perf_counter()
        try:
            decoder = zlib.decompressobj()
            raw = decoder.decompress(wire[HEADER.size:], expected + 1)
            p.require(len(raw) == expected and decoder.eof and not decoder.unused_data and
                      not decoder.unconsumed_tail, 'COMPRESSED_STREAM_BOUNDS')
            p.require(p.block_id(role, raw) == key, 'BLOCK_DIGEST')
        except (zlib.error, p.Rejected) as exc:
            record(decode_failures=1)
            if isinstance(exc, zlib.error):
                raise p.Rejected('COMPRESSED_STREAM') from exc
            raise
        finally:
            record(decompress_calls=1, decompression_seconds=time.perf_counter() - started,
                   decoded_wire_bytes=len(wire))
        budget.check_time()
        record(decoded_bytes=len(raw), max_decoded_block=len(raw))
        return raw

    def write_part(role, value, staged):
        raw = p.bounded(value)
        keys = []
        for offset in range(0, len(raw), p.BLOCK):
            block = raw[offset:offset + p.BLOCK]; key = p.block_id(role, block)
            wire = encode_block(block)
            p.require(key not in staged or staged[key] == wire, 'BLOCK_CONFLICT')
            staged[key] = wire; keys.append(key)
        return {'role': role, 'bytes': len(raw), 'sha256': p.sha(raw), 'blocks': keys}

    def read_part(role, descriptor, blocks, budget):
        p.require(type(descriptor) is dict and set(descriptor) == {'role', 'bytes', 'sha256', 'blocks'}, 'PART_SCHEMA')
        p.require(descriptor['role'] == role, 'ROLE')
        size = descriptor['bytes']; keys = descriptor['blocks']
        p.require(type(size) is int and 0 < size <= p.UNIQUE_BYTES and type(keys) is list and
                  len(keys) == (size + p.BLOCK - 1) // p.BLOCK, 'PART_BUDGET')
        pieces = []
        for i, key in enumerate(keys):
            p.require(type(key) is str and len(key) == 64 and key in blocks, 'MISSING_BLOCK')
            expected = p.BLOCK if i < len(keys) - 1 else size - i * p.BLOCK
            pieces.append(decode_block(role, key, blocks[key], expected, budget))
        raw = b''.join(pieces)
        p.require(p.sha(raw) == descriptor['sha256'], 'PART_DIGEST')
        try:
            value = json.loads(raw)
            p.require(p.bounded(value) == raw, 'NONCANONICAL')
        except (UnicodeError, ValueError, RecursionError) as exc:
            if isinstance(exc, p.Rejected):
                raise
            raise p.Rejected('JSON') from exc
        budget.check_time()
        return value

    old_coordinator = p.Coordinator

    class Coordinator(old_coordinator):
        def execute(self, candidate, **kwargs):
            request, incoming = candidate
            # Freeze and preflight the same transport snapshot passed downstream.
            request = json.loads(p.bounded(request, p.META_BYTES))
            p.require(type(incoming) is dict and len(incoming) <= p.MAX_BLOCKS, 'TRANSPORT')
            incoming = dict(incoming)
            p.require(sum(header(wire) for wire in incoming.values()) <= p.UNIQUE_BYTES, 'TRANSPORT_EXPANSION')
            return super().execute((request, incoming), **kwargs)

    p.Coordinator = Coordinator
    p.write_part = write_part; p.read_part = read_part
    p.encode_block = encode_block; p.decode_block = decode_block; p.wire_header = header
    p.codec_stats = codec_stats
    return p
