"""P060 bounded planning primitives; hashes bind content, never grant authority.

Adapters must resolve snapshots and graph provenance from authoritative storage.
This module performs no IO, imports no application modules, and executes no plan.
"""
from __future__ import annotations
import hashlib
import json
import math
import re
from collections import deque

RULE_VERSION = 'p060-field-rules-v2'
GRAPH_VERSION = 'p060-typed-closure-v1'
PLAN_VERSION = 'p060-revalidation-plan-v1'
MAX_BYTES = 1024 * 1024
MAX_DEPTH = 48
MAX_ITEMS = 20000
MAX_NODES = 128
MAX_EDGES = 512
COMPONENTS = ('data', 'features', 'model', 'portfolio', 'exit', 'risk', 'cost', 'frequency', 'code', 'dependencies')
DISPLAY_FIELDS = frozenset(('title', 'subtitle', 'description', 'axis_label', 'legend_label', 'notes'))
CALCULATION_FIELDS = frozenset(('algorithm_version', 'implementation_sha256', 'evaluation_version'))
# A version declaration is classifiable, but not proof that an arbitrary algorithm
# change is understood. Such changes remain blocked pending real repair evidence.
CALCULATION_SCHEMA = 'DECLARED_EVALUATION_REVISION_V1'
SHA = re.compile(r'^[0-9a-f]{64}$')


class ImpactError(ValueError):
    """Deterministic invalid-input or bounded-resource rejection."""


def detached(value):
    """Validate before encoding, including cycles/depth and non-JSON scalars."""
    ancestors = set()
    count = 0
    size = 0
    def visit(item, depth):
        nonlocal count, size
        count += 1
        if count > MAX_ITEMS or depth > MAX_DEPTH:
            raise ImpactError('JSON_STRUCTURE_LIMIT')
        if type(item) is str:
            size += len(item.encode('utf-8'))
        elif item is None or type(item) is bool:
            size += 5
        elif type(item) is int:
            if item.bit_length() > 128: raise ImpactError('INTEGER_LIMIT')
            size += 40
        elif type(item) is float:
            # JSON permits finite numeric scalars only.
            if not math.isfinite(item): raise ImpactError('NONFINITE')
            size += 32
        elif type(item) in (dict, list):
            identity = id(item)
            if identity in ancestors: raise ImpactError('JSON_CYCLE')
            ancestors.add(identity)
            if type(item) is dict:
                for key, child in item.items():
                    if type(key) is not str: raise ImpactError('JSON_KEY')
                    visit(key, depth + 1)
                    visit(child, depth + 1)
            else:
                for child in item: visit(child, depth + 1)
            ancestors.remove(identity)
        else:
            raise ImpactError('JSON_TYPE')
        if size > MAX_BYTES: raise ImpactError('JSON_BYTE_LIMIT')
    visit(value, 0)
    raw = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)
    if len(raw.encode('utf-8')) > MAX_BYTES: raise ImpactError('JSON_BYTE_LIMIT')
    return json.loads(raw)


def canonical_digest(value):
    clean = detached(value)
    return hashlib.sha256(json.dumps(clean, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')).hexdigest()


def _same(left, right):
    # Python equates True and 1; the canonical JSON contract must not.
    return canonical_digest(left) == canonical_digest(right)


def _seal(value):
    return detached({**value, 'sha256': canonical_digest(value)})


def _ref(value):
    if not isinstance(value, dict): raise ImpactError('TYPED_REFERENCE')
    ref = {key: value.get(key) for key in ('type', 'id', 'sha256')}
    if any(type(ref[key]) is not str or not 1 <= len(ref[key]) <= 180 for key in ('type', 'id')):
        raise ImpactError('TYPED_REFERENCE')
    if type(ref['sha256']) is not str or not SHA.fullmatch(ref['sha256']): raise ImpactError('REFERENCE_SHA256')
    return ref


def _key(ref):
    return ref['type'], ref['id'], ref['sha256']


def _snapshot(value):
    value = detached(value)
    _ref(value)
    content = {key: item for key, item in value.items() if key != 'sha256'}
    if canonical_digest(content) != value['sha256']: raise ImpactError('SNAPSHOT_BINDING')
    if type(value.get('components')) is not dict: raise ImpactError('COMPONENTS_REQUIRED')
    return value


def _unknown(value):
    if value is None: return False
    if isinstance(value, dict):
        if value.get('status') == 'UNKNOWN': return True
        return any(_unknown(item) for item in value.values())
    if isinstance(value, list): return any(_unknown(item) for item in value)
    return False


def _report_calculation_pair(before, after):
    old, new = before.get('calculation'), after.get('calculation')
    keys = {'schema', 'fee_basis', 'ledger_sha256', 'engine_sha256', 'report_input_sha256', 'other_policy_sha256'}
    if before['type'] not in ('REPORT', 'PERIOD_REPORT') or after['type'] != before['type']:
        return False
    for value in (old, new):
        if type(value) is not dict or set(value) != keys or value['schema'] != 'REPORT_FEE_BASIS_V1': return False
        if value['fee_basis'] not in ('AFTER_COST', 'BEFORE_FEES_DIAGNOSTIC'): return False
        if any(type(value[key]) is not str or not SHA.fullmatch(value[key]) for key in keys - {'schema', 'fee_basis'}): return False
    return (_same(before['components'], after['components'])
            and all(old[key] == new[key] for key in keys - {'fee_basis'}))


def classify_change(before, after):
    """Classify actual server-resolved differences, ignoring no unknown inputs.

    id is the actual revision identifier. Explicit equal subject_id values
    establish the same logical subject across different revision ids; without
    that binding, cross-id comparisons are rejected."""
    before, after = _snapshot(before), _snapshot(after)
    if before['type'] != after['type']: raise ImpactError('SUBJECT_TYPE_CHANGED')
    categories, reasons, differences = set(), set(), []
    def mark(path, old, new, category, reason=None):
        categories.add(category)
        differences.append({'path': path, 'before': old, 'after': new, 'classification': category})
        if reason: reasons.add(reason)
    if 'subject_id' in before or 'subject_id' in after:
        old_subject, new_subject = before.get('subject_id'), after.get('subject_id')
        if (type(old_subject) is not str or type(new_subject) is not str
                or not old_subject.strip() or len(old_subject) > 180 or old_subject != new_subject):
            raise ImpactError('CROSS_SUBJECT')
    elif before['id'] != after['id']:
        raise ImpactError('CROSS_SUBJECT')
    if before['id'] != after['id']:
        differences.append({'path': 'id', 'before': before['id'], 'after': after['id'], 'classification': 'IDENTITY_ONLY'})
    if before.get('component_resolution_version') != 3 or after.get('component_resolution_version') != 3 or type(before.get('component_resolution_version')) is not int or type(after.get('component_resolution_version')) is not int:
        categories.add('UNKNOWN'); reasons.add('UNSUPPORTED_COMPONENT_RESOLUTION')
    for name in COMPONENTS:
        old, new = before['components'].get(name), after['components'].get(name)
        def unresolved(component):
            return (type(component) is not dict or set(component) != {'status', 'value'}
                    or component.get('status') != 'RESOLVED' or component.get('value') is None)
        if unresolved(old) or unresolved(new):
            categories.add('UNKNOWN'); reasons.add('UNRESOLVED_COMPONENT:' + name)
        if not _same(old, new):
            category = 'UNKNOWN' if name in ('code', 'dependencies') else 'DECISION'
            mark('components.' + name, old, new, category,
                 'UNSUPPORTED_IMPLEMENTATION_CHANGE:' + name if category == 'UNKNOWN' else None)
    for name in sorted((set(before['components']) | set(after['components'])) - set(COMPONENTS)):
        categories.add('UNKNOWN'); reasons.add('UNREGISTERED_COMPONENT:' + name)
        if not _same(before['components'].get(name), after['components'].get(name)):
            mark('components.' + name, before['components'].get(name), after['components'].get(name), 'UNKNOWN')
    old_display, new_display = before.get('display', {}), after.get('display', {})
    if type(old_display) is not dict or type(new_display) is not dict: raise ImpactError('DISPLAY_SHAPE')
    for field in sorted(set(old_display) | set(new_display)):
        old, new = old_display.get(field), new_display.get(field)
        allowed = (field in DISPLAY_FIELDS
                   and (field not in old_display or type(old) is str)
                   and (field not in new_display or type(new) is str))
        if not allowed:
            categories.add('UNKNOWN'); reasons.add('UNREGISTERED_DISPLAY_FIELD:' + field)
        if not _same(old, new): mark('display.' + field, old, new, 'COSMETIC' if allowed else 'UNKNOWN')
    old_calc, new_calc = before.get('calculation'), after.get('calculation')
    if not _same(old_calc, new_calc):
        def registered(value):
            return (type(value) is dict and set(value) == CALCULATION_FIELDS | {'schema'}
                    and value['schema'] == CALCULATION_SCHEMA
                    and all(type(value[key]) is str and 0 < len(value[key]) <= 180 for key in CALCULATION_FIELDS)
                    and bool(SHA.fullmatch(value['implementation_sha256'])))
        if _report_calculation_pair(before, after):
            mark('calculation', old_calc, new_calc, 'CALCULATION')
        elif registered(old_calc) and registered(new_calc):
            mark('calculation', old_calc, new_calc, 'CALCULATION')
            categories.add('UNKNOWN'); reasons.add('CALCULATION_SEMANTICS_UNVERIFIED')
        else:
            mark('calculation', old_calc, new_calc, 'UNKNOWN', 'UNREGISTERED_CALCULATION')
    elif old_calc is not None and not _report_calculation_pair(before, after):
        # Unchanged unsupported declarations still cannot establish known semantics.
        categories.add('UNKNOWN'); reasons.add('CALCULATION_SEMANTICS_UNVERIFIED')
    known = {'type', 'id', 'sha256', 'components', 'display', 'calculation', 'component_resolution_version', 'subject_id'}
    for field in sorted((set(before) | set(after)) - known):
        categories.add('UNKNOWN'); reasons.add('UNREGISTERED_SUBJECT_FIELD:' + field)
        if not _same(before.get(field), after.get(field)): mark(field, before.get(field), after.get(field), 'UNKNOWN')
    if not categories: categories.add('NO_CHANGE')
    return _seal({'rule_version': RULE_VERSION, 'before': before, 'after': after,
                  'categories': sorted(categories), 'differences': sorted(differences, key=lambda item: item['path']),
                  'blocked': 'UNKNOWN' in categories, 'blockers': sorted(reasons),
                  'preserve_old_observations': True, 'reset_observations': False})


def impact_closure(nodes, edges, roots, coverage):
    """Edges run dependency source -> consuming target, with consumer provenance."""
    nodes, edges, roots, coverage = detached([nodes, edges, roots, coverage])
    if not all(type(items) is list for items in (nodes, edges, roots)): raise ImpactError('GRAPH_SHAPE')
    if len(nodes) > MAX_NODES or len(edges) > MAX_EDGES or len(roots) > MAX_NODES: raise ImpactError('GRAPH_LIMIT')
    if not roots: raise ImpactError('ROOTS_REQUIRED')
    if type(coverage) is not dict or set(coverage) != {'version', 'complete', 'truncated'}:
        raise ImpactError('COVERAGE_SHAPE')
    if type(coverage['version']) is not str or not coverage['version'] or type(coverage['complete']) is not bool or type(coverage['truncated']) is not bool:
        raise ImpactError('COVERAGE_SHAPE')
    blockers = set()
    if not coverage['complete'] or coverage['truncated']: blockers.add('INCOMPLETE_COVERAGE')
    by_ref, by_id = {}, {}
    for node in nodes:
        ref = _ref(node); key = _key(ref); identity = key[:2]
        if set(node) - {'type', 'id', 'sha256', 'state'}: blockers.add('UNKNOWN_NODE_FIELDS')
        if node.get('state', 'UNKNOWN') != 'ACTIVE': blockers.add('NODE_INELIGIBLE:' + canonical_digest(ref))
        if identity in by_id and by_id[identity] != key: blockers.add('CONFLICTING_TYPED_ID')
        if key in by_ref and not _same(by_ref[key], node): blockers.add('CONFLICTING_NODE')
        by_id[identity] = key; by_ref[key] = node
    adjacency = {key: set() for key in by_ref}
    clean_edges = []
    for edge in edges:
        if type(edge) is not dict or set(edge) != {'source', 'target', 'provenance'}: raise ImpactError('EDGE_SHAPE')
        source, target = _ref(edge['source']), _ref(edge['target'])
        provenance = edge['provenance']
        if (type(provenance) is not dict or set(provenance) != {'resolver', 'source_ref', 'relation'}
                or type(provenance['resolver']) is not str or not provenance['resolver']
                or provenance['relation'] != 'DEPENDS_ON' or _ref(provenance['source_ref']) != target):
            blockers.add('EDGE_PROVENANCE_UNBOUND')
        if _key(source) not in by_ref or _key(target) not in by_ref: blockers.add('MISSING_EDGE_NODE')
        else: adjacency[_key(source)].add(_key(target))
        clean_edges.append(edge)
    root_refs = [_ref(root) for root in roots]
    for root in root_refs:
        if _key(root) not in by_ref: blockers.add('MISSING_ROOT')
    visited = set(); pending = deque(sorted({_key(root) for root in root_refs}))
    while pending:
        key = pending.popleft()
        if key in visited: continue
        visited.add(key)
        pending.extend(sorted(adjacency.get(key, set()) - visited))
    # Preserve disconnected nodes and edges in the scan identity: later additions
    # cannot retain an old plan digest merely because they were not reached.
    graph = {'nodes': sorted(nodes, key=lambda item: (_key(_ref(item)), canonical_digest(item))),
             'edges': sorted(clean_edges, key=canonical_digest),
             'roots': sorted(root_refs, key=_key), 'coverage': coverage}
    return _seal({'graph_version': GRAPH_VERSION, 'graph': graph,
                  'affected': sorted([_ref(by_ref[key]) for key in visited if key in by_ref], key=_key),
                  'unaffected': sorted([_ref(node) for key, node in by_ref.items() if key not in visited], key=_key),
                  'blocked': bool(blockers), 'blockers': sorted(blockers)})


def _verified_inputs(change, impact):
    change, impact = detached([change, impact])
    try:
        expected_change = classify_change(change['before'], change['after'])
        graph = impact['graph']
        expected_impact = impact_closure(graph['nodes'], graph['edges'], graph['roots'], graph['coverage'])
    except (KeyError, TypeError) as error: raise ImpactError('DERIVATION_INPUT') from error
    if not _same(change, expected_change) or not _same(impact, expected_impact): raise ImpactError('DERIVATION_BINDING')
    if {_key(_ref(root)) for root in graph['roots']} != {_key(_ref(change['before']))}:
        raise ImpactError('CHANGE_ROOT_UNBOUND')
    return change, impact


# Explicit supported consumer actions. These are requested evidence, not jobs.
OBJECT_EVIDENCE = {
    'PREDICTION': {'DECISION': ('PREDICTION_REPLAY',), 'CALCULATION': ('PREDICTION_REPLAY',)},
    'LOCAL_BINDING': {'DECISION': ('NEW_SOURCE_BINDING_REQUIRES_SEPARATE_LOCAL_SIM_ADMISSION',), 'CALCULATION': ('VERIFY_HISTORICAL_BINDING_REFERENCES',)},
    'RULE_BASELINE': {'DECISION': ('RULE_BASELINE_REPLAY', 'OFFLINE_RECONSTRUCTION'), 'CALCULATION': ('FIXED_INPUT_NUMERIC_COMPARISON', 'RULE_BASELINE_REPLAY')},
    'MODEL': {'DECISION': ('MODEL_RETRAIN', 'PREDICTION_REPLAY', 'OFFLINE_RECONSTRUCTION'),
              'CALCULATION': ('FIXED_INPUT_NUMERIC_COMPARISON', 'PREDICTION_REPLAY')},
    'COMPARISON': {'DECISION': ('FIVE_ARM_AND_STRESS', 'OFFLINE_RECONSTRUCTION'),
                   'CALCULATION': ('FIXED_INPUT_NUMERIC_COMPARISON', 'FIVE_ARM_AND_STRESS', 'OFFLINE_RECONSTRUCTION')},
    'REPORT': {'DECISION': ('FIXED_INPUT_REPORT_RECOMPUTATION', 'APPEND_CORRECTION_LINK'),
               'CALCULATION': ('FIXED_INPUT_REPORT_RECOMPUTATION', 'APPEND_CORRECTION_LINK')},
    'PERIOD_REPORT': {'DECISION': ('FIXED_INPUT_REPORT_RECOMPUTATION', 'APPEND_CORRECTION_LINK'),
                      'CALCULATION': ('FIXED_INPUT_REPORT_RECOMPUTATION', 'APPEND_CORRECTION_LINK')},
    'SHADOW': {'DECISION': ('NEW_FORWARD_QUALIFICATION_NO_INHERITED_DAYS',),
               'CALCULATION': ('RECONCILE_HISTORICAL_REFERENCES_PRESERVE_OBSERVATIONS',)},
    'PORTFOLIO': {'DECISION': ('TARGET_AND_LEDGER_REPLAY', 'OFFLINE_RECONSTRUCTION'),
                  'CALCULATION': ('FIXED_INPUT_NUMERIC_COMPARISON', 'TARGET_AND_LEDGER_REPLAY')},
    'WALKFORWARD': {'DECISION': ('WALKFORWARD_REEVALUATION', 'OFFLINE_RECONSTRUCTION'),
                    'CALCULATION': ('FIXED_INPUT_NUMERIC_COMPARISON', 'WALKFORWARD_REEVALUATION')},
}

# Resolver-specific types preserve provenance without granting new execution rights.
for _kind in ('PORTFOLIO_REPORT', 'COMPARISON_REPORT', 'WALKFORWARD_REPORT', 'SHADOW_REPORT'):
    OBJECT_EVIDENCE[_kind] = OBJECT_EVIDENCE['REPORT']
OBJECT_EVIDENCE['SHADOW_STRATEGY'] = OBJECT_EVIDENCE['SHADOW']
for _kind in ('REPORT_BINDING', 'LOCAL_APPLICATION'):
    OBJECT_EVIDENCE[_kind] = {'DECISION': ('VERIFY_HISTORICAL_BINDING_REFERENCES',), 'CALCULATION': ('VERIFY_HISTORICAL_BINDING_REFERENCES',)}
OBJECT_EVIDENCE['DAILY_RUN'] = {'DECISION': ('RECONCILE_HISTORICAL_REFERENCES_PRESERVE_OBSERVATIONS',), 'CALCULATION': ('RECONCILE_HISTORICAL_REFERENCES_PRESERVE_OBSERVATIONS',)}


def build_revalidation_plan(change, impact):
    change, impact = _verified_inputs(change, impact)
    categories = set(change['categories'])
    requirements, blockers = set(), set()
    if change['blocked']:
        requirements.add('RESOLVE_UNKNOWN_CHANGE_SEMANTICS')
        blockers.update(change['blockers'])
    if impact['blocked']:
        requirements.add('COMPLETE_AUTHORITATIVE_DEPENDENCY_SCAN')
        blockers.update(impact['blockers'])
    after = _ref(change['after'])
    # Display revisions do not require changing every downstream report. Keep
    # all discovered references in the plan, but request only the subject action.
    targets = {_key(after): after}
    if categories - {'COSMETIC', 'NO_CHANGE'}:
        targets.update({_key(ref): ref for ref in impact['affected'] if ref != _ref(change['before'])})
    actions, unsupported = [], []
    if categories != {'NO_CHANGE'}:
        for key in sorted(targets):
            target = targets[key]
            if target['type'] not in OBJECT_EVIDENCE:
                unsupported.append(target)
                blockers.add('UNSUPPORTED_OBJECT_TYPE:' + target['type'])
                requirements.add('RESOLVE_OBJECT_TYPE')
                continue
            requested = set()
            for category in ('DECISION', 'CALCULATION'):
                if category in categories: requested.update(OBJECT_EVIDENCE[target['type']][category])
            if target == after:
                if 'COSMETIC' in categories: requested.add('APPEND_DISPLAY_REVISION_PRESERVE_HISTORY')
                if 'DECISION' in categories: requested.add('NEW_IMMUTABLE_STRATEGY_VERSION')
            requirements.update(requested)
            if requested:
                actions.append({'object': target, 'scope': 'RESEARCH_ONLY',
                                'action': 'REQUEST_REVALIDATION_EVIDENCE' if categories != {'COSMETIC'} else 'REQUEST_DISPLAY_REVISION',
                                'required_evidence': sorted(requested), 'authorized': False})
    return _seal({'plan_version': PLAN_VERSION, 'rule_version': RULE_VERSION, 'graph_version': GRAPH_VERSION,
                  'change_sha256': change['sha256'], 'impact_sha256': impact['sha256'],
                  'before': _ref(change['before']), 'after': after,
                  'requirements': sorted(requirements), 'objects': actions,
                  'affected_references': impact['affected'], 'unsupported_objects': unsupported,
                  'blockers': sorted(blockers),
                  'status': 'BLOCKED' if blockers else 'EVIDENCE_REQUIRED' if requirements else 'NO_CHANGE',
                  'execution_authorized': False, 'live_authorized': False, 'promotion_authorized': False,
                  'preserve_old_observations': True, 'new_forward_days_observed': 0})


def verify_plan(plan, change, impact):
    """Re-derive from supplied snapshots and graph, rejecting weakened requirements.

    The caller must resolve authoritative snapshots/edges and compare current
    heads externally; self-consistent local hashes are not an authority proof."""
    if not _same(detached(plan), build_revalidation_plan(change, impact)): raise ImpactError('PLAN_BINDING')
    return detached(plan)
