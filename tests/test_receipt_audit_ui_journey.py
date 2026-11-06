"""Actual managed API -> frontend result rendering, no browser/window."""
import json
import os
from pathlib import Path
import subprocess
from apps.api import data_continuity as paging
from test_managed_receipt_audit_api import managed


def test_managed_api_response_rendered_by_actual_chinese_component(managed, tmp_path):
    app, client, _, url, receipt = managed
    run_id = url.split('/')[-2]
    run = client.get(f'/api/v1/data/paged-runs/{run_id}').json()
    source = client.get(f'/api/v1/data/source-versions/{run["spec"]["source_version_id"]}').json()
    passed = client.get(url)
    assert passed.status_code == 200 and passed.json()['binding_checks_passed']
    (app.state.var_dir/'raw_inputs'/(receipt['raw_sha256']+'.bin')).write_bytes(b'corrupted synthetic journey')
    failed = client.get(url)
    assert failed.status_code == 200 and not failed.json()['binding_checks_passed']
    payload = tmp_path/'api-payload.json'
    payload.write_text(json.dumps({'run':run,'source':source,'passed':passed.json(),
                                 'failed':failed.json(),'path':url.removeprefix('/api/v1')},ensure_ascii=False))
    web = Path(__file__).resolve().parents[1]/'apps/web'
    response = subprocess.run(['node','--test','tests/receiptAudit.test.mjs'],cwd=web,
        env={**os.environ,'RECEIPT_AUDIT_FIXTURE':str(payload),'RECEIPT_AUDIT_HTML':str(tmp_path/'实际响应中文片段.html')},
        text=True,capture_output=True,timeout=45)
    (tmp_path/'node.log').write_text(response.stdout+response.stderr)
    assert response.returncode == 0, response.stdout+response.stderr
    assert 'actual managed API responses render' in response.stdout
