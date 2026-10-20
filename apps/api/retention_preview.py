"""Bounded pure retention advice. No I/O, deletion capability, or global safety claim.

The caller must supply an independently trusted snapshot digest and coverage scope.
A digest supplied by the same untrusted client is NOT authenticity verification.
Future adapters must verify actual records/bytes and consistent snapshot provenance.
"""
import hashlib
import json
import re

MAX_INPUT = 1024 * 1024
MAX_OUTPUT = 256 * 1024
ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}\Z')
SHA = re.compile(r'[0-9a-f]{64}\Z')
KINDS = {'cache', 'evidence', 'experiment', 'strategy', 'order', 'fund', 'report'}


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate key')
        result[key] = value
    return result


def _identifier(value):
    return isinstance(value, str) and ID.fullmatch(value) is not None


def preview(raw, target_id, *, expected_sha256, required_families):
    """Evaluate one selected object in a bounded, trusted, normalized snapshot.

    Edges are consumer -> dependency, bound to BOTH endpoint versions and hashes.
    COMPLETE means only the explicitly declared scope, never global completeness.
    Malformed/untrusted inputs produce bounded INCOMPLETE reports, not exceptions.
    """
    base = {'status': 'INCOMPLETE', 'completeness': 'INCOMPLETE',
            'reasons': [], 'unknowns': [], 'delete_authorized': False,
            'scope': 'DECLARED_ONLY', 'global_completeness': False}
    def reject(reason):
        return {**base, 'unknowns': [reason]}
    if type(raw) is not bytes or len(raw) > MAX_INPUT:
        return reject('INPUT_LIMIT_OR_TYPE')
    fingerprint = hashlib.sha256(raw).hexdigest()
    if not isinstance(expected_sha256, str) or not SHA.fullmatch(expected_sha256) or fingerprint != expected_sha256:
        return reject('SNAPSHOT_INTEGRITY')
    if not _identifier(target_id):
        return reject('INVALID_TARGET')
    if (type(required_families) not in (tuple, list) or not 1 <= len(required_families) <= 32
            or not all(_identifier(x) for x in required_families)
            or len(set(required_families)) != len(required_families)):
        return reject('INVALID_TRUSTED_SCOPE')
    try:
        data = json.loads(raw, object_pairs_hook=_pairs,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        if type(data) is not dict or set(data) != {'schema', 'policy_version', 'objects', 'edges', 'scanned_families', 'truncated', 'stable'}:
            return reject('INVALID_SCHEMA')
        if type(data['schema']) is not int or data['schema'] != 1 or data['policy_version'] != 'retention-preview-v1':
            return reject('UNKNOWN_POLICY_OR_SCHEMA')
        objects, edges, scanned = data['objects'], data['edges'], data['scanned_families']
        if type(objects) is not list or type(edges) is not list or len(objects) > 500 or len(edges) > 2000:
            return reject('COUNT_LIMIT_OR_TYPE')
        if (type(scanned) is not list or len(scanned) > 32 or not all(_identifier(x) for x in scanned)
                or len(scanned) != len(set(scanned)) or not set(scanned) <= set(required_families)
                or type(data['stable']) is not bool or type(data['truncated']) is not bool):
            return reject('INVALID_COVERAGE')
        index = {}
        for obj in objects:
            if type(obj) is not dict or set(obj) != {'id', 'version', 'sha256', 'family', 'kind', 'license', 'policy', 'unique', 'rebuildable'}:
                return reject('INVALID_OBJECT')
            if (not all(_identifier(obj[x]) for x in ('id', 'version', 'family'))
                    or not isinstance(obj['sha256'], str) or not SHA.fullmatch(obj['sha256'])
                    or obj['kind'] not in KINDS or obj['family'] not in required_families
                    or obj['license'] not in {'KNOWN', 'RESTRICTED', 'UNKNOWN'}
                    or obj['policy'] not in {'RETAIN', 'REVIEW', 'UNKNOWN'}
                    or type(obj['unique']) is not bool or type(obj['rebuildable']) is not bool
                    or obj['id'] in index):
                return reject('INVALID_OBJECT')
            index[obj['id']] = obj
        if target_id not in index:
            return reject('UNREGISTERED_TARGET')
        unknown = set()
        if set(scanned) != set(required_families): unknown.add('UNSCANNED_FAMILIES')
        if not data['stable']: unknown.add('CONCURRENT_CHANGE')
        if data['truncated']: unknown.add('TRUNCATED')
        incoming = {key: set() for key in index}
        seen = set()
        dangling_dependencies = set()
        for edge in edges:
            if type(edge) is not dict or set(edge) != {'consumer', 'dependency', 'consumer_version', 'dependency_version', 'consumer_sha256', 'dependency_sha256'}:
                return reject('INVALID_EDGE')
            if not all(isinstance(v, str) for v in edge.values()): return reject('INVALID_EDGE')
            pair = (edge['consumer'], edge['dependency'])
            if pair in seen: unknown.add('DUPLICATE_EDGE')
            seen.add(pair)
            if any(key not in index for key in pair):
                unknown.add('DANGLING_REFERENCE')
                if pair[1] in index:
                    dangling_dependencies.add(pair[1])
                continue
            # Preserve known dependency protection even when endpoint integrity fails.
            incoming[pair[1]].add(pair[0])
            for side in ('consumer', 'dependency'):
                obj = index[edge[side]]
                if edge[side + '_version'] != obj['version'] or edge[side + '_sha256'] != obj['sha256']:
                    unknown.add('REFERENCE_BINDING_MISMATCH')
        reachable, pending = set(), [target_id]
        while pending:
            current = pending.pop()
            for consumer in incoming[current]:
                if consumer not in reachable:
                    reachable.add(consumer)
                    pending.append(consumer)
        reasons = set()
        if reachable or dangling_dependencies & (reachable | {target_id}):
            reasons.add('REFERENCED')
        for key in reachable | {target_id}:
            obj = index[key]
            if obj['license'] == 'UNKNOWN': unknown.add('UNKNOWN_LICENSE')
            if obj['policy'] == 'UNKNOWN': unknown.add('UNKNOWN_POLICY')
        obj = index[target_id]
        if obj['unique']: reasons.add('UNIQUE_EVIDENCE')
        if obj['kind'] in {'order', 'fund'}: reasons.add('FINANCIAL_FACT')
        if obj['license'] == 'RESTRICTED': reasons.add('LICENSE_RESTRICTED')
        if obj['policy'] == 'RETAIN': reasons.add('RETENTION_POLICY')
        if obj['kind'] != 'cache' or not obj['rebuildable']: reasons.add('NOT_REBUILDABLE_CACHE')
        result = {**base, 'status': 'PROTECTED' if reasons else ('INCOMPLETE' if unknown else 'REVIEW_ONLY'),
                  'completeness': 'INCOMPLETE' if unknown else 'COMPLETE',
                  'reasons': sorted(reasons), 'unknowns': sorted(unknown),
                  'target': {k: obj[k] for k in ('id', 'version', 'sha256')},
                  'policy_version': data['policy_version'], 'input_sha256': fingerprint,
                  'required_families': sorted(required_families), 'scanned_families': sorted(scanned),
                  'referencing_objects': sorted(reachable), 'truncated': data['truncated']}
        if len(json.dumps(result).encode()) > MAX_OUTPUT: return reject('OUTPUT_LIMIT')
        return result
    except (ValueError, TypeError, KeyError, RecursionError, UnicodeError):
        return reject('INVALID_INPUT')


def is_current(report, raw, *, expected_sha256, required_families):
    """Recompute rather than trusting a cached/tampered report's fingerprint alone."""
    if type(report) is not dict or type(report.get('target')) is not dict:
        return False
    current = preview(raw, report['target'].get('id'), expected_sha256=expected_sha256,
                      required_families=required_families)
    return 'input_sha256' in current and report == current
