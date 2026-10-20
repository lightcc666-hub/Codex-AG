"""Independent real-JUnit class resolution tests for requirement evidence identity."""
from pathlib import Path
import subprocess
import sys
import tempfile
from cont55_retained_temp import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET

from scripts.check_evidence import junit_node_id


class JUnitClassIdentityTests(unittest.TestCase):
    def test_actual_pytest_junit_keeps_unittest_and_plain_class_qualifiers(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'tests').mkdir()
            module = root / 'tests/test_probe.py'
            module.write_text('''import unittest
import pytest
class TestPlain:
    @pytest.mark.parametrize("value", [1, 2])
    def test_parameter(self, value):
        assert value > 0
class ProbeTests(unittest.TestCase):
    def test_case(self):
        self.assertEqual(2 + 3, 5)
def test_function():
    assert True
''')
            report = root / 'report.xml'
            result = subprocess.run([sys.executable, '-m', 'pytest', '-q', str(module),
                                     '--junitxml=' + str(report)], cwd=root,
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            cases = ET.parse(report).getroot().iter('testcase')
            nodeids = {junit_node_id(case.attrib['classname'], case.attrib['name'], root)
                       for case in cases}
            self.assertEqual(nodeids, {
                'tests/test_probe.py::TestPlain::test_parameter[1]',
                'tests/test_probe.py::TestPlain::test_parameter[2]',
                'tests/test_probe.py::ProbeTests::test_case',
                'tests/test_probe.py::test_function',
            })

    def test_prefixed_and_unprefixed_real_project_class_map_to_same_file(self):
        root = Path(__file__).resolve().parents[1]
        expected = 'tests/test_cont17_release_independent.py::ReleaseOwnershipTests::test_existing_user_runtime_is_never_started_or_stopped'
        for prefix in ('tests.', ''):
            result = junit_node_id(prefix + 'test_cont17_release_independent.ReleaseOwnershipTests',
                                  'test_existing_user_runtime_is_never_started_or_stopped', root)
            self.assertEqual(result, expected)

    def test_nonexistent_module_never_produces_passing_test_identity(self):
        root = Path(__file__).resolve().parents[1]
        with self.assertRaises(ValueError):
            junit_node_id('tests.nonexistent_module.FakeTests', 'test_fake', root)

    def test_path_traversal_classname_rejected(self):
        root = Path(__file__).resolve().parents[1]
        for classname in ('../tests.test_cont17_release_independent.ReleaseOwnershipTests',
                          '/tmp/foreign.TestFake', 'tests..test_cont17_release_independent'):
            with self.subTest(classname=classname), self.assertRaises(ValueError):
                junit_node_id(classname, 'test_fake', root)


def test_index_accepts_class_pass_but_rejects_failed_skipped_and_unrun(indexed_fixture):
    import copy
    import hashlib
    import json
    from apps.api.evidence_index import inspect_index, publish_index, sha
    from scripts.check_evidence import source_files, input_version
    root, entry = indexed_fixture
    module = root / 'tests/test_class_evidence.py'
    module.parent.mkdir(exist_ok=True)
    module.write_text('class TestReview:\n    def test_pass(self): pass\n    def test_fail(self): assert False\n    def test_skip(self): pass\n    def test_never_run(self): pass\n')
    run_path = root / 'docs/runs/result.json'
    run = json.loads(run_path.read_text())
    run['files'] = source_files(root)
    run['source_sha256'] = hashlib.sha256(json.dumps(run['files'], sort_keys=True).encode()).hexdigest()
    run['data_version'] = input_version(run['files'], run['data_inputs'])
    run_path.write_text(json.dumps(run))
    entry.update(code_version=run['source_sha256'], data_version=run['data_version'])
    entry['run_record']['sha256'] = sha(run_path)
    artifact = root / 'docs/runs/class-results.xml'
    artifact.write_text('<testsuite><testcase classname="tests.test_class_evidence.TestReview" name="test_pass"/><testcase classname="tests.test_class_evidence.TestReview" name="test_fail"><failure/></testcase><testcase classname="tests.test_class_evidence.TestReview" name="test_skip"><skipped/></testcase></testsuite>')
    entry['artifacts'].append({'path': 'docs/runs/class-results.xml', 'sha256': sha(artifact)})
    prefix = 'tests/test_class_evidence.py::TestReview::'
    entry['case_ids'] = [prefix + 'test_pass']
    publish_index(root, [entry])
    report = inspect_index(root)
    assert report['status'] == 'PASS', report
    for name in ('test_fail', 'test_skip', 'test_never_run'):
        candidate = copy.deepcopy(entry)
        candidate['case_ids'] = [prefix + name]
        publish_index(root, [candidate])
        report = inspect_index(root)
        assert report['status'] == 'FAIL'
        assert 'CASE_NOT_PASSED' in {issue['code'] for issue in report['issues']}


# Fixture records above are synthetic validation inputs, not real reviewer endorsements.
from tests.test_evidence_index_independent import indexed_fixture
