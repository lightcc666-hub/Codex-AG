"""Explicit, reversible encoding of the existing SH/SZ mainboard symbol scope.

This is a syntax adapter, not an instrument registry or provider authorization.
Do not replace retained raw symbols or recompute historical evidence identities.
"""
from __future__ import annotations

import re

FORMATS = ('DOTTED_V1', 'COMPACT_V1')
PATTERNS = {
    'DOTTED_V1': re.compile(r'(SH)\.(600|601|603|605)([0-9]{3})|(SZ)\.(000|001|002|003)([0-9]{3})'),
    'COMPACT_V1': re.compile(r'(SH)(600|601|603|605)([0-9]{3})|(SZ)(000|001|002|003)([0-9]{3})'),
}


def _format(value):
    if type(value) is not str or value not in FORMATS:
        raise ValueError('UNKNOWN_SYMBOL_FORMAT')
    return value


def convert_symbol(symbol, *, source_format, target_format):
    """Convert only the declared format, preserving exchange and six ASCII digits.

    No auto-detection, trimming, case-folding, exchange inference or suffix aliases.
    Permanent instrument IDs (ins_...) require the reference registry instead.
    """
    source_format, target_format = _format(source_format), _format(target_format)
    if type(symbol) is not str:
        raise ValueError('SYMBOL_STRING_REQUIRED')
    match = PATTERNS[source_format].fullmatch(symbol)
    if match is None:
        raise ValueError('SYMBOL_FORMAT_OR_SCOPE_MISMATCH')
    groups = match.groups()
    exchange, prefix, suffix = groups[:3] if groups[0] else groups[3:]
    separator = '.' if target_format == 'DOTTED_V1' else ''
    return exchange + separator + prefix + suffix


def convert_universe(symbols, *, source_format, target_format):
    """Convert a unique, ordered universe atomically; duplicate entries reject.

    Mixed formats are invalid rather than silently merged as aliases. No partial
    output or input mutation occurs if any entry is ambiguous or outside scope.
    """
    _format(source_format); _format(target_format)
    if type(symbols) is not list or not 1 <= len(symbols) <= 1000:
        raise ValueError('SYMBOL_UNIVERSE_INVALID')
    converted = [convert_symbol(s, source_format=source_format, target_format=target_format) for s in symbols]
    if len(set(converted)) != len(converted):
        raise ValueError('DUPLICATE_SYMBOL_IDENTITY')
    return converted
