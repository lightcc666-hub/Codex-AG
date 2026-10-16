"""Supplemental original-journey evidence, NOT the final regression suite.

Prepared only. Root must schedule after the active full suite, independently review,
and supervise with tmp <=256 MiB/workspace <=2 MiB and 512 MiB mount reserves.
Run with pytest explicitly, a fresh basetemp and PYTHONDONTWRITEBYTECODE=1.
No deletion, source changes, fake WAITING state or business-result injection.
The third-page timeout is at a real product seam followed by kill/new process;
it is not a real supplier HTTP timeout or network-provider qualification.
"""
from pathlib import Path
import base64
import csv
import hashlib
import io
import json
import os
import subprocess
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
import pytest
from fastapi.testclient import TestClient
from apps.api import data_continuity as paging
from apps.api.core import digest
from apps.api.data import load_rows
from test_cont50_data_continuity import setup_source, plan_run, accept_all, page_body, post, ok


@pytest.fixture(autouse=True, scope='session')
def frozen_identity():
    frozen = json.loads((ROOT / 'docs/continuation/cont50/planning/final-source-candidate2.json').read_text())
    assert frozen['source_sha256'] == '4248105afc544a5206436634089ee594e9f03a906189c6d06d0191a1e4eefa29'
    assert frozen['source_files'] == 458
    freeze_path = ROOT / 'docs/continuation/cont50/planning/final-source-candidate2.json'
    frozen_bytes_sha = 'b443c76325243850bc4ad188ceb1b75c4a20a1d8b6ac16107547b6fec4ca28bb'
    assert hashlib.sha256(freeze_path.read_bytes()).hexdigest() == frozen_bytes_sha
    def check():
        assert hashlib.sha256(freeze_path.read_bytes()).hexdigest() == frozen_bytes_sha, 'freeze changed'
        for group in ('files', 'metadata_files', 'harness_files'):
            for name, expected in frozen[group].items():
                path = ROOT / name
                assert path.is_file() and not path.is_symlink(), name
                assert hashlib.sha256(path.read_bytes()).hexdigest() == expected, name
        scope = ('apps/api', 'apps/web/src', 'apps/web/tests', 'services', 'packages', 'tests', 'scripts')
        extensions = {'.py', '.ts', '.tsx', '.css', '.cjs', '.mjs', '.json'}
        current = {}
        for base in scope:
            tree = ROOT / base
            assert tree.is_dir() and not tree.is_symlink(), base
            for directory, subdirs, names in os.walk(tree, followlinks=False):
                subdirs[:] = [name for name in subdirs if name != '__pycache__']
                for name in subdirs:
                    assert not (Path(directory) / name).is_symlink(), str(Path(directory) / name)
                for name in names:
                    path = Path(directory) / name
                    if path.suffix in extensions:
                        assert path.is_file() and not path.is_symlink(), str(path)
                        current[str(path.relative_to(ROOT))] = hashlib.sha256(path.read_bytes()).hexdigest()
        assert current == frozen['files'], 'source additions/deletions/content drift'
        assert len(current) == frozen['source_files'] and hashlib.sha256(json.dumps(current, sort_keys=True).encode()).hexdigest() == frozen['source_sha256']
        # Use the already hash-checked final coordinator's exact package inventory.
        # Loading it does not invoke main or run any command.
        import importlib.util
        harness = ROOT / 'docs/continuation/cont50/evidence/final-runner-candidate2.py'
        assert str(harness.relative_to(ROOT)) in frozen['harness_files']
        spec = importlib.util.spec_from_file_location('cont50_frozen_inventory', harness)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        assert module.package_input_map(ROOT) == frozen['package_input_files'], 'non-generated package additions/deletions/content drift'
    check()
    yield
    check()


@pytest.fixture
def app(tmp_path):
    from apps.api.main import create_app
    value = create_app(tmp_path)
    from apps.api.core import database
    with database(tmp_path) as connection:
        paging.validate_schema(connection)
    return value


@pytest.fixture
def client(app):
    with TestClient(app) as value:
        value.headers['Authorization'] = 'Bearer ' + app.state.tokens['owner']
        yield value


def test_same_golden_csv_parquet_original_and_normalized_identity(client, app):
    from test_cont50_parquet import golden, encoded
    from apps.api.raw_normalization import normalize_bytes, Units
    from apps.api.raw_inputs import normalized_rows_hash
    parquet = encoded(golden())
    row = {'symbol': 'SH.600000', 'date': '2026-10-12', 'open': '10.125000', 'high': '11.000000', 'low': '10.000000', 'close': '10.500000', 'volume': '100', 'amount': '1050.000000', 'available_at': '2026-10-12T08:00:00+00:00'}
    stream = io.StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=list(row))
    writer.writeheader(); writer.writerow(row)
    csv_bytes = stream.getvalue().encode()
    units = Units(volume='shares', amount='CNY', price='CNY_PER_SHARE')
    received = '2026-10-13T00:00:00+00:00'
    a = normalize_bytes(csv_bytes, 'csv', units, received)
    b = normalize_bytes(parquet, 'parquet', units, received)
    assert normalized_rows_hash(a) == normalized_rows_hash(b)
    assert a[0]['volume'] == 100 and a[0]['amount_cny'] == '1050.000000'
    from apps.api.raw_inputs import raw_content
    ids = []
    for format, content in [('csv', csv_bytes), ('parquet', parquet)]:
        value = ok(post(client, '/data/raw-files', {'file_name': 'same-golden.' + format, 'format': format, 'source': 'same-owned-golden', 'license': 'owned synthetic', 'synthetic': True, 'content_base64': base64.b64encode(content).decode()}))
        metadata, retained = raw_content(app.state.var_dir, value['id'])
        assert retained == content and metadata['raw_sha256'] == digest(content)
        ids.append(value['id'])
    assert ids[0] != ids[1]


PAGE_CHILD = r'''
import json,os,sys,time
from types import SimpleNamespace
from apps.api import data_continuity as p
item=json.load(sys.stdin)
r=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(var_dir=item['var'])),state=SimpleNamespace(actor='owner'))
def fault(stage):
 if stage==item.get('stage'):
  print('FAULT_REACHED',flush=True)
  time.sleep(60)
p._fault=fault
if item['action']=='publish': result=p.publish_run(item['run'],r)
else:
 run=p.get_run(item['var'],item['run'])
 assert run['next_sequence']==item['sequence']
 result=p.accept_page(item['run'],item['sequence'],p.PageInput.model_validate(item['body']),r)
print(json.dumps(result),flush=True)
'''


def child(item, crash=False):
    process = subprocess.Popen([sys.executable, '-c', PAGE_CHILD], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
    try:
        if not crash:
            out, err = process.communicate(json.dumps(item), timeout=30)
            assert process.returncode == 0, out + err
            return json.loads(out.strip().splitlines()[-1])
        process.stdin.write(json.dumps(item)); process.stdin.close()
        import select
        assert select.select([process.stdout], [], [], 20)[0], 'child never reached actual fault point'
        assert process.stdout.readline().strip() == 'FAULT_REACHED'
        # Bounded timeout at the real domain seam, followed by process termination.
        try:
            process.wait(timeout=0.25)
            pytest.fail('fault did not keep the process waiting')
        except subprocess.TimeoutExpired:
            process.kill(); process.wait(timeout=5)
        assert process.returncode != 0
    finally:
        if process.poll() is None:
            process.kill(); process.wait(timeout=5)
        for stream in (process.stdout, process.stderr):
            if stream: stream.close()


def test_two_confirmed_pages_third_seam_timeout_new_process_continues(client, app):
    source, rows = setup_source(client)
    run, contents, _ = plan_run(client, source, [[row] for row in rows])
    receipts = [ok(post(client, f'/data/paged-runs/{run["id"]}/pages/{i}', page_body(contents[i], i))) for i in (0, 1)]
    item = {'var': str(app.state.var_dir), 'action': 'page', 'run': run['id'], 'sequence': 2, 'body': page_body(contents[2], 2)}
    child({**item, 'stage': 'before_page_commit'}, crash=True)
    interrupted = paging.get_run(app.state.var_dir, run['id'])
    assert interrupted['next_sequence'] == 2 and interrupted['confirmed_cursor'] == 'c2'
    assert paging.receipt(app.state.var_dir, run['id'], 2, optional=True) is None
    third = child(item)
    assert third['sequence'] == 2
    for i, receipt in enumerate(receipts):
        assert paging.receipt(app.state.var_dir, run['id'], i) == {k: v for k, v in receipt.items() if k != 'duplicate'}
    published = ok(post(client, '/data/paged-runs/' + run['id'] + '/publish'))
    actual = load_rows(app.state.var_dir, published['dataset_id'], include_revisions=True)
    assert len(actual) == 3 and len({(row['symbol'], row['date'], row['revision']) for row in actual}) == 3
    assert paging.get_run(app.state.var_dir, run['id'])['accepted_rows'] == 3


def test_before_publication_commit_crash_never_exposes_partial_snapshot(client, app):
    source, rows = setup_source(client)
    run, contents, _ = plan_run(client, source, [rows]); accept_all(client, run, contents)
    child({'var': str(app.state.var_dir), 'action': 'publish', 'run': run['id'], 'stage': 'before_publication_commit'}, crash=True)
    state = paging.get_run(app.state.var_dir, run['id'])
    assert state['status'] == 'READY_TO_PUBLISH' and state['publication_intent'] is None
    from apps.api.core import database
    with database(app.state.var_dir) as connection:
        assert connection.execute('SELECT COUNT(*) FROM datasets').fetchone()[0] == 0
    assert paging.read(app.state.var_dir, 'page_publication_receipts', run['id'], optional=True) is None
    restored = child({'var': str(app.state.var_dir), 'action': 'publish', 'run': run['id']})
    assert len(load_rows(app.state.var_dir, restored['dataset_id'])) == 3


def test_extend_contiguous_parent_stale_and_same_request(client, app):
    source, rows = setup_source(client)
    first, contents, _ = plan_run(client, source, [[rows[0]]]); accept_all(client, first, contents)
    initial = ok(post(client, '/data/paged-runs/' + first['id'] + '/publish'))
    # 2025-01-02 -> Jan03 is the next calendar boundary; rows[2] is Jan06.
    gap_contents = [json.dumps([rows[2]], sort_keys=True).encode()]
    gap = {'source_version_id': source['id'], 'name': 'gap', 'scope_id': 'one-symbol', 'run_kind': 'EXTEND', 'parent_dataset_id': initial['dataset_id'], 'start_date': rows[2]['date'], 'end_date': rows[2]['date'], 'pages': [{'sequence': 0, 'input_cursor': 'c0', 'next_cursor': None, 'raw_sha256': digest(gap_contents[0]), 'declared_rows': 1, 'format': 'json', 'is_last': True}]}
    rejected = post(client, '/data/paged-runs', gap)
    assert rejected.status_code == 409 and rejected.json()['error']['code'] == 'PAGE_RANGE_CONFLICT'
    extension, content, spec = plan_run(client, source, [[rows[1]]], run_kind='EXTEND', parent_dataset_id=initial['dataset_id'])
    accept_all(client, extension, content)
    extended = ok(post(client, '/data/paged-runs/' + extension['id'] + '/publish'))
    repeated = ok(post(client, '/data/paged-runs/' + extension['id'] + '/publish'))
    assert repeated['dataset_id'] == extended['dataset_id'] and repeated['duplicate']
    assert extended['coverage'] == {'start_date': rows[0]['date'], 'end_date': rows[1]['date']}
    assert len(load_rows(app.state.var_dir, extended['dataset_id'])) == 2
    stale = post(client, '/data/paged-runs', spec)
    assert stale.status_code == 409


def test_source_expiry_and_new_version_never_resumes_old_run(client, app, monkeypatch):
    source, rows = setup_source(client)
    # Register a new independently identified source version with a near test-clock expiry.
    spec = {k: v for k, v in source['spec'].items() if k not in {'reference_sha256', 'converter_version'}}
    spec.update(source_id='expiry-journey', version='1', expires_at='2030-01-02T00:00:00Z')
    stamp = ['2030-01-01T00:00:00+00:00']
    monkeypatch.setattr(paging, 'now', lambda: stamp[0])
    expiring = ok(post(client, '/data/source-versions', spec))
    run, contents, body = plan_run(client, expiring, [[rows[0]], [rows[1]]])
    first = ok(post(client, '/data/paged-runs/' + run['id'] + '/pages/0', page_body(contents[0], 0)))
    stamp[0] = '2030-01-02T00:00:00+00:00'
    for path, value in [('/data/paged-runs', {**body, 'name': 'expired-new-run'}), ('/data/paged-runs/' + run['id'] + '/pages/1', page_body(contents[1], 1)), ('/data/paged-runs/' + run['id'] + '/publish', {})]:
        result = post(client, path, value)
        assert result.status_code == 409 and result.json()['error']['code'] == 'SOURCE_UNAVAILABLE'
    replayed = ok(post(client, '/data/paged-runs/' + run['id'] + '/pages/0', page_body(contents[0], 0)))
    assert replayed['id'] == first['id']
    newer = ok(post(client, '/data/source-versions', {**spec, 'version': '2', 'expires_at': '2031-01-01T00:00:00Z'}))
    assert newer['id'] != expiring['id']
    blocked = post(client, '/data/paged-runs/' + run['id'] + '/pages/1', page_body(contents[1], 1))
    assert blocked.status_code == 409 and blocked.json()['error']['code'] == 'SOURCE_UNAVAILABLE'


def test_existing_experiment_report_hash_unchanged_after_correction(client, app):
    from test_cont50_data_replay import prepare, publish_pages
    original = prepare(client, app, research=True)
    evidence = original['bundle']['evidence']
    experiment = original['bundle']['research']['identifier']
    before = client.get('/api/v1/experiments/' + experiment + '/report')
    assert before.status_code == 200
    before_report = before.json()
    old_rows = load_rows(app.state.var_dir, evidence['snapshot']['metadata']['id'], include_revisions=True)
    raw = json.loads(base64.b64decode(evidence['raw_files'][0]['content_base64']))
    changed = {**raw[0], 'revision': 2, 'available_at': '2025-01-03T15:06:00+08:00', 'close': '10.01'}
    run, publication = publish_pages(client, evidence['source']['id'], [changed], parent=evidence['snapshot']['metadata']['id'])
    assert publication['dataset_id'] != evidence['snapshot']['metadata']['id']
    after = client.get('/api/v1/experiments/' + experiment + '/report')
    assert after.status_code == 200 and after.json() == before_report
    assert after.json()['result_hash'] == before_report['result_hash']
    assert load_rows(app.state.var_dir, evidence['snapshot']['metadata']['id'], include_revisions=True) == old_rows
    assert len(load_rows(app.state.var_dir, publication['dataset_id'], include_revisions=True)) == len(old_rows) + 1
