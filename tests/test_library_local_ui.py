"""User-authored local text only: screen -> catalogue -> evidence -> human review."""
import json
from pathlib import Path
import selectors
import subprocess
import time
import pytest
from tests.test_library import item, post

ROOT = Path(__file__).resolve().parents[1]


def test_local_declared_text_to_evidence_and_human_review(client, app, tmp_path):
    process = subprocess.Popen(['node', 'tests/libraryLocalBridge.mjs'], cwd=ROOT/'apps/web',
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    initial = {'token': app.state.tokens['researcher'], 'html': str(tmp_path/'local-review.html')}
    process.stdin.write(json.dumps(initial)+'\n'); process.stdin.flush()
    selector = selectors.DefaultSelector(); selector.register(process.stdout, selectors.EVENT_READ)
    summary = None; deadline = time.monotonic()+60; paths=[]
    try:
        while time.monotonic() < deadline:
            if not selector.select(timeout=1):
                if process.poll() is not None: break
                continue
            line = process.stdout.readline()
            if not line: break
            message = json.loads(line)
            if message.get('done'): summary=message; break
            paths.append((message['method'],message['url']))
            response = client.request(message['method'],message['url'],content=message.get('body'),headers=message['headers'])
            process.stdin.write(json.dumps({'seq':message['seq'],'status':response.status_code,'body':response.json()})+'\n');process.stdin.flush()
        process.wait(timeout=10)
    finally:
        selector.close()
        if process.poll() is None: process.kill();process.wait(timeout=10)
        stderr=process.stderr.read();(tmp_path/'component.stderr').write_text(stderr)
        (tmp_path/'api-paths.json').write_text(json.dumps(paths,ensure_ascii=False,indent=2)+'\n')
    assert process.returncode==0 and summary,stderr
    (tmp_path/'journey.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    assert not any('/downloads' in path or '/translations' in path or '/runs' in path for _,path in paths)
    assert not client.get('/api/v1/shadow-runs').json()['items']


@pytest.mark.parametrize('basis', ['', '   \n\t'])
def test_local_permission_override_requires_substantive_basis(client,basis):
    source=item(client,title='Self-authored permission validation fixture')
    response=post(client,f"/research-items/{source['id']}/versions",{'version':'local-v1','content':'Self-authored test text.',
        'license':'Self-authored custom local permission','rights':{'download':'ALLOW'},'rights_evidence':basis})
    assert response.status_code!=201 and response.json()['error']['code']=='RIGHTS_EVIDENCE_REQUIRED'
    assert not client.get('/api/v1/research-items/'+source['id']).json()['versions'][0].get('sha256')


def test_local_save_only_placeholder_and_immutable_version_boundaries(client):
    source=item(client,title='Self-authored synthetic placeholder, not a real paper',
        external_id='arxiv:9912.99999v1',source_url='https://arxiv.org/abs/9912.99999v1',license='UNKNOWN')
    placeholder=client.get('/api/v1/research-items/'+source['id']).json()['versions'][0]
    path=f"/research-items/{source['id']}/versions"
    body={'version':'v1','content':'Only self-authored synthetic content.','license':'Self-authored custom local permission'}
    assert post(client,path,body).json()['error']['code']=='BLOCKED_RIGHTS'
    body.update(rights={'save_metadata':'ALLOW','download':'ALLOW','local_parse':'DENY','translate':'DENY','third_party':'DENY','redistribute':'DENY'},rights_evidence='Self-authored fixture; local storage only; abstract, not full paper.')
    saved=post(client,path,body);assert saved.status_code==201,saved.text
    version=saved.json();assert version['id']==placeholder['id'] and version['segments']==[] and version['parse_status']=='BLOCKED_RIGHTS'
    assert not version['license_verified'] and not version['source_identity_verified']
    invalid=post(client,f"/research-items/{source['id']}/evidence",{'version_id':version['id'],'anchor':'paragraph:1','quote':body['content'],'claim':'Cannot infer parse permission'})
    assert invalid.status_code!=201 and invalid.json()['error']['code']=='INVALID_EVIDENCE'
    conflict=post(client,path,{**body,'content':'Changed bytes must not overwrite.'});assert conflict.status_code==409 and conflict.json()['error']['code']=='IMMUTABLE_VERSION'
    new=post(client,path,{**body,'version':'v2','rights':{**body['rights'],'local_parse':'ALLOW'}});assert new.status_code==201,new.text
    parsed=new.json();assert parsed['segments']
    translated=post(client,f"/research-versions/{parsed['id']}/translations",{'segments':[{'anchor':parsed['segments'][0]['anchor'],'original':body['content'],'translation':'This must not be translated by this test.'}]})
    assert translated.status_code==409 and translated.json()['error']['code']=='BLOCKED_RIGHTS'
    final=client.get('/api/v1/research-items/'+source['id']).json()
    assert final['rights']['download']=='UNKNOWN' and final['versions'][0]['sha256']==version['sha256']
    assert not client.get('/api/v1/jobs').json()['items']
