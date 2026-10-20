"""Run directly with python -B; stdlib only, no pytest/conftest/application import."""
import copy
import importlib.util
from pathlib import Path
import unittest

_SPEC = importlib.util.spec_from_file_location('change_impact_pure_under_test', Path(__file__).resolve().parents[1] / 'apps/api/change_impact_core.py')
core = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(core)


def sealed(value):
    result = copy.deepcopy(value)
    result.pop('sha256', None)
    result['sha256'] = core.canonical_digest(result)
    return result


def snapshot():
    return sealed({'type': 'MODEL', 'id': 'model-1', 'component_resolution_version': 3,
                   'components': {name: {'status': 'RESOLVED', 'value': 'fixed-' + name} for name in core.COMPONENTS},
                   'display': {'title': '旧标题'}})


def ref(value):
    return {key: value[key] for key in ('type', 'id', 'sha256')}


def node(kind, identifier, sha='a' * 64):
    return {'type': kind, 'id': identifier, 'sha256': sha, 'state': 'ACTIVE'}


def edge(source, target):
    return {'source': ref(source), 'target': ref(target), 'provenance':
            {'resolver': 'TEST_ONLY_AUTHORITATIVE_ADAPTER', 'source_ref': ref(target), 'relation': 'DEPENDS_ON'}}


def graph(before):
    root = {**ref(before), 'state': 'ACTIVE'}
    report = node('REPORT', 'report-1')
    independent = node('MODEL', 'independent-1')
    return [root, report, independent], [edge(root, report)], [ref(root)], {'version': 'test-scan-v1', 'complete': True, 'truncated': False}


class ChangeImpactTests(unittest.TestCase):
    def test_cosmetic_decision_and_mixed_calculation(self):
        before = snapshot(); after = copy.deepcopy(before)
        after['display']['title'] = '新标题'; after = sealed(after)
        change = core.classify_change(before, after)
        self.assertEqual(change['categories'], ['COSMETIC'])
        self.assertFalse(change['reset_observations'])
        after['components']['exit']['value'] = 'new-exit'
        self.assertEqual(core.classify_change(before, sealed(after))['categories'], ['COSMETIC', 'DECISION'])
        calculation = {'schema': core.CALCULATION_SCHEMA, 'algorithm_version': '1',
                       'implementation_sha256': 'a' * 64, 'evaluation_version': '1'}
        before['calculation'] = calculation; before = sealed(before)
        after['calculation'] = {**calculation, 'evaluation_version': '2'}; after = sealed(after)
        change = core.classify_change(before, after)
        self.assertEqual(change['categories'], ['CALCULATION', 'COSMETIC', 'DECISION', 'UNKNOWN'])
        self.assertTrue(change['blocked'])

    def test_three_unknown_paths_cannot_be_cosmetic(self):
        for field, value in [('features', None), ('model', {'status': 'UNKNOWN', 'value': 'renamed'}),
                             ('dependencies', {'status': 'RESOLVED', 'value': 'changed'})]:
            with self.subTest(field=field):
                before = snapshot(); after = copy.deepcopy(before)
                after['display']['title'] = '展示变更'; after['components'][field] = value
                change = core.classify_change(before, sealed(after))
                self.assertTrue(change['blocked'])
                self.assertIn('UNKNOWN', change['categories'])
                self.assertIn('COSMETIC', change['categories'])
        unknown = snapshot(); unknown['components']['features'] = None; unknown = sealed(unknown)
        self.assertNotIn('NO_CHANGE', core.classify_change(unknown, unknown)['categories'])

    def test_feature_snapshot_order_and_boolean_are_semantic(self):
        before = snapshot(); before['components']['features']['value'] = {'columns': ['a', 'b'], 'definitions': [True]}
        before = sealed(before); after = copy.deepcopy(before)
        after['components']['features']['value']['definitions'] = [1]
        self.assertIn('DECISION', core.classify_change(before, sealed(after))['categories'])
        after['components']['features']['value'] = {'columns': ['b', 'a'], 'definitions': [True]}
        self.assertIn('DECISION', core.classify_change(before, sealed(after))['categories'])

    def test_unknown_fields_versions_and_id(self):
        before = snapshot(); after = copy.deepcopy(before)
        after['display']['risk'] = 'COSMETIC'
        self.assertTrue(core.classify_change(before, sealed(after))['blocked'])
        empty_label = copy.deepcopy(before); empty_label['display']['notes'] = None
        self.assertTrue(core.classify_change(before, sealed(empty_label))['blocked'])
        for version in (None, 1, 2, True, '3'):
            after = copy.deepcopy(before); after['component_resolution_version'] = version
            self.assertTrue(core.classify_change(before, sealed(after))['blocked'])
        after = copy.deepcopy(before); after.pop('component_resolution_version')
        self.assertTrue(core.classify_change(before, sealed(after))['blocked'])
        after = copy.deepcopy(before); after['id'] = 'new-version'
        with self.assertRaisesRegex(core.ImpactError, 'CROSS_SUBJECT'):
            core.classify_change(before, sealed(after))
        after['type'] = 'PORTFOLIO'
        with self.assertRaisesRegex(core.ImpactError, 'SUBJECT_TYPE_CHANGED'):
            core.classify_change(before, sealed(after))

    def test_explicit_subject_binds_display_revision_and_optional_nulls(self):
        before = snapshot(); before['subject_id'] = 'logical-model'
        before['components']['model']['value'] = {'factors': ['momentum'], 'prediction_protocol': None, 'research_view_id': None}
        before = sealed(before)
        after = copy.deepcopy(before); after['id'] = 'new-storage-revision'
        after['display']['title'] = 'corrected label'; after = sealed(after)
        change = core.classify_change(before, after)
        self.assertEqual(change['categories'], ['COSMETIC'])
        self.assertFalse(change['blocked'])
        plan = core.build_revalidation_plan(change, core.impact_closure(*graph(before)))
        self.assertEqual(plan['requirements'], ['APPEND_DISPLAY_REVISION_PRESERVE_HISTORY'])
        self.assertFalse(plan['execution_authorized'])
        after['subject_id'] = 'unrelated'
        with self.assertRaisesRegex(core.ImpactError, 'CROSS_SUBJECT'):
            core.classify_change(before, sealed(after))
        after = copy.deepcopy(before); after['components']['model']['value'] = None
        self.assertTrue(core.classify_change(before, sealed(after))['blocked'])

    def test_registered_report_basis_has_real_fixed_input_contract(self):
        before = snapshot(); before['type'] = 'PERIOD_REPORT'
        before['components']['dependencies']['value'] = {'diagnostic': {'status': 'UNKNOWN'}, 'optional_benchmark': None}
        before['calculation'] = {'schema': 'REPORT_FEE_BASIS_V1', 'fee_basis': 'AFTER_COST',
            'ledger_sha256': 'a'*64, 'engine_sha256': 'b'*64, 'report_input_sha256': 'c'*64, 'other_policy_sha256': 'd'*64}
        before = sealed(before); after = copy.deepcopy(before)
        after['calculation']['fee_basis'] = 'BEFORE_FEES_DIAGNOSTIC'; after = sealed(after)
        result = core.classify_change(before, after)
        self.assertEqual(result['categories'], ['CALCULATION'])
        self.assertFalse(result['blocked'])
        changed_ledger = copy.deepcopy(after); changed_ledger['calculation']['ledger_sha256'] = 'e'*64
        self.assertTrue(core.classify_change(before, sealed(changed_ledger))['blocked'])
        unresolved = copy.deepcopy(after); unresolved['components']['dependencies']['status'] = 'UNKNOWN'
        self.assertTrue(core.classify_change(before, sealed(unresolved))['blocked'])
        self.assertIn('UNKNOWN', core.classify_change(before, sealed(unresolved))['categories'])

    def test_typed_graph_independent_nodes_cycles_and_order(self):
        data = graph(snapshot()); nodes, edges, roots, coverage = data
        # Same lexical ID in a different type is a separate object.
        independent = node('SHADOW', nodes[0]['id']); nodes.append(independent)
        edges.append(edge(nodes[1], nodes[0]))
        result = core.impact_closure(*data)
        self.assertFalse(result['blocked'])
        self.assertEqual(len(result['affected']), 2)
        self.assertIn(ref(independent), result['unaffected'])
        reordered = core.impact_closure(list(reversed(nodes)), list(reversed(edges)), roots, coverage)
        self.assertEqual(result, reordered)

    def test_missing_conflicting_provenance_and_truncated_graph(self):
        for mutation in ('missing', 'conflict', 'provenance', 'coverage', 'state'):
            with self.subTest(mutation=mutation):
                nodes, edges, roots, coverage = graph(snapshot())
                if mutation == 'missing': nodes.pop(1)
                if mutation == 'conflict': nodes.append({**nodes[0], 'sha256': 'b' * 64})
                if mutation == 'provenance': edges[0]['provenance']['source_ref'] = ref(nodes[0])
                if mutation == 'coverage': coverage['truncated'] = True
                if mutation == 'state': nodes[1]['state'] = 'WITHDRAWN'
                self.assertTrue(core.impact_closure(nodes, edges, roots, coverage)['blocked'])

    def test_plan_stable_detached_and_rehash_cannot_remove_requirements(self):
        before = snapshot(); after = copy.deepcopy(before)
        after['components']['exit']['value'] = 'new-exit'; after = sealed(after)
        originals = copy.deepcopy([before, after])
        change = core.classify_change(before, after)
        impact = core.impact_closure(*graph(before))
        plan = core.build_revalidation_plan(change, impact)
        self.assertEqual(plan, core.verify_plan(plan, change, impact))
        self.assertEqual(plan, core.build_revalidation_plan(change, impact))
        self.assertFalse(plan['execution_authorized']); self.assertFalse(plan['live_authorized'])
        self.assertFalse(plan['promotion_authorized'])
        self.assertEqual(originals, [before, after])
        changed = copy.deepcopy(plan); changed['requirements'] = []
        changed['objects'][0]['required_evidence'] = []
        with self.assertRaisesRegex(core.ImpactError, 'PLAN_BINDING'):
            core.verify_plan(sealed(changed), change, impact)
        changed = copy.deepcopy(plan); changed['live_authorized'] = 0
        with self.assertRaisesRegex(core.ImpactError, 'PLAN_BINDING'):
            core.verify_plan(sealed(changed), change, impact)
        change['after']['components']['exit']['value'] = 'mutated'
        self.assertEqual(after, originals[1])
        with self.assertRaises(core.ImpactError): core.build_revalidation_plan(change, impact)

    def test_unrelated_roots_rehashed_classification_and_snapshot_tamper(self):
        before = snapshot(); after = copy.deepcopy(before); after['display']['title'] = 'new'; after = sealed(after)
        change = core.classify_change(before, after)
        nodes, edges, roots, coverage = graph(before)
        unrelated = core.impact_closure(nodes, edges, [ref(nodes[2])], coverage)
        with self.assertRaisesRegex(core.ImpactError, 'CHANGE_ROOT_UNBOUND'):
            core.build_revalidation_plan(change, unrelated)
        extra_root = core.impact_closure(nodes, edges, roots + [ref(nodes[2])], coverage)
        with self.assertRaisesRegex(core.ImpactError, 'CHANGE_ROOT_UNBOUND'):
            core.build_revalidation_plan(change, extra_root)
        impact = core.impact_closure(nodes, edges, roots, coverage)
        change['categories'] = ['NO_CHANGE']; change['differences'] = []
        with self.assertRaisesRegex(core.ImpactError, 'DERIVATION_BINDING'):
            core.build_revalidation_plan(sealed(change), impact)
        before['display']['title'] = 'tampered'
        with self.assertRaisesRegex(core.ImpactError, 'SNAPSHOT_BINDING'):
            core.classify_change(before, after)

    def test_object_actions_are_scoped_and_cosmetic_stays_on_subject(self):
        before = snapshot(); after = copy.deepcopy(before)
        after['components']['exit']['value'] = 'new-exit'; after = sealed(after)
        nodes, edges, roots, coverage = graph(before)
        for kind in ('MODEL', 'COMPARISON', 'PERIOD_REPORT', 'SHADOW', 'PORTFOLIO', 'WALKFORWARD'):
            consumer = node(kind, 'consumer-' + kind)
            nodes.append(consumer); edges.append(edge(nodes[0], consumer))
        impact = core.impact_closure(nodes, edges, roots, coverage)
        plan = core.build_revalidation_plan(core.classify_change(before, after), impact)
        actions = {item['object']['id']: item['required_evidence'] for item in plan['objects']}
        self.assertNotIn('independent-1', actions)
        self.assertEqual(actions['report-1'], ['APPEND_CORRECTION_LINK', 'FIXED_INPUT_REPORT_RECOMPUTATION'])
        self.assertNotIn('FIVE_ARM_AND_STRESS', actions['consumer-MODEL'])
        self.assertIn('MODEL_RETRAIN', actions['consumer-MODEL'])
        self.assertIn('FIVE_ARM_AND_STRESS', actions['consumer-COMPARISON'])
        self.assertEqual(actions['consumer-SHADOW'], ['NEW_FORWARD_QUALIFICATION_NO_INHERITED_DAYS'])
        for item in plan['objects']:
            if item['object'] != ref(after): self.assertNotIn('NEW_IMMUTABLE_STRATEGY_VERSION', item['required_evidence'])
            self.assertFalse(item['authorized'])
        cosmetic = copy.deepcopy(before); cosmetic['display']['title'] = 'display-only'; cosmetic = sealed(cosmetic)
        plan = core.build_revalidation_plan(core.classify_change(before, cosmetic), impact)
        self.assertEqual(len(plan['objects']), 1)
        self.assertEqual(plan['objects'][0]['object'], ref(cosmetic))
        self.assertEqual(plan['objects'][0]['required_evidence'], ['APPEND_DISPLAY_REVISION_PRESERVE_HISTORY'])
        unknown = node('UNSUPPORTED_FAMILY', 'unknown')
        nodes.append(unknown); edges.append(edge(nodes[0], unknown))
        plan = core.build_revalidation_plan(core.classify_change(before, after), core.impact_closure(nodes, edges, roots, coverage))
        self.assertEqual(plan['status'], 'BLOCKED')
        self.assertEqual(plan['unsupported_objects'], [ref(unknown)])

    def test_no_change_and_invalid_json_and_limits(self):
        before = snapshot(); change = core.classify_change(before, before)
        self.assertEqual(core.build_revalidation_plan(change, core.impact_closure(*graph(before)))['status'], 'NO_CHANGE')
        for value in (float('nan'), float('inf'), {1: 'bad-key'}, object(), 1 << 129):
            with self.assertRaises(core.ImpactError): core.detached(value)
        cycle = []; cycle.append(cycle)
        with self.assertRaisesRegex(core.ImpactError, 'JSON_CYCLE'): core.detached(cycle)
        deep = 1
        for _ in range(core.MAX_DEPTH + 1): deep = [deep]
        with self.assertRaisesRegex(core.ImpactError, 'JSON_STRUCTURE_LIMIT'): core.detached(deep)
        with self.assertRaisesRegex(core.ImpactError, 'JSON_BYTE_LIMIT'): core.detached('x' * (core.MAX_BYTES + 1))
        nodes, edges, roots, coverage = graph(before)
        with self.assertRaisesRegex(core.ImpactError, 'GRAPH_LIMIT'):
            core.impact_closure(nodes * core.MAX_NODES, edges, roots, coverage)
        with self.assertRaisesRegex(core.ImpactError, 'GRAPH_LIMIT'):
            core.impact_closure(nodes, edges * (core.MAX_EDGES + 1), roots, coverage)
        with self.assertRaisesRegex(core.ImpactError, 'ROOTS_REQUIRED'):
            core.impact_closure(nodes, edges, [], coverage)


if __name__ == '__main__':
    unittest.main()
