"""Bind an already completed frozen pytest collection log; never invoke pytest."""
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
from scripts.check_evidence import check_record, source_files

BASE = ROOT / 'docs/continuation/cont47'
LOG = BASE / 'evidence/candidate-2-resumed/round-4/final-collection.log'
sha = lambda value: hashlib.sha256(value).hexdigest()


def main():
    freeze = json.loads((BASE / 'planning/final-source-candidate2-resumed.json').read_text())
    assert source_files(ROOT) == freeze['files'], 'Collection binding requires unchanged frozen source'
    record_path = LOG.with_suffix('.json')
    record = json.loads(record_path.read_text())
    assert check_record(record_path, ROOT)['status'] == 'PASS'
    assert record['exit_code'] == 0 and record['source_sha256'] == freeze['source_sha256']
    assert '--collect-only' in record['command'] and 'tests' in record['command']
    assert not any(value.startswith(('-k', '--deselect', '--ignore')) for value in record['command'])
    text = LOG.read_text()
    nodeids = [line.strip() for line in text.splitlines() if line.startswith('tests/') and '::' in line]
    totals = re.findall(r'(?m)^(\d+) tests collected in ', text)
    assert len(totals) == 1 and len(nodeids) == int(totals[0]) == len(set(nodeids))
    independent = sum(n.startswith('tests/test_cont47_independent.py::') for n in nodeids)
    added = sum('cont47' in n.split('::')[0] or n.startswith('tests/test_ledger_lifecycle.py::') for n in nodeids)
    assert independent == 17, 'Changed scope requires explicit review, not silent count adjustment'
    encoded = ('\n'.join(nodeids) + '\n').encode()
    outputs = {
        BASE / 'review/candidate-2-resumed-collected-nodeids.txt': encoded,
        BASE / 'review/candidate-2-resumed-collection-binding.json': {
            'collection_log': str(LOG.relative_to(ROOT)), 'collection_log_sha256': sha(LOG.read_bytes()),
            'nodeids_sha256': sha(encoded), 'source_sha256': freeze['source_sha256'],
            'collection_record_sha256': sha(record_path.read_bytes()),
        },
        BASE / 'planning/candidate-2-resumed-expected-test-count.json': {
            'total': len(nodeids), 'independent_new': independent, 'all_cont47_new': added,
            'browser_scripts': 43, 'source': 'Completed frozen final-collection.log; collection is not test execution',
        },
    }
    assert not any(path.exists() for path in outputs), 'Never overwrite prior collection evidence'
    for path, value in outputs.items():
        raw = value if isinstance(value, bytes) else (json.dumps(value, indent=2) + '\n').encode()
        with path.open('xb') as stream:
            stream.write(raw)
    print(json.dumps({'status': 'COLLECTION_BOUND_NOT_TESTS_RUN', 'total': len(nodeids), 'independent_new': independent, 'all_cont47_new': added}))


if __name__ == '__main__':
    main()
