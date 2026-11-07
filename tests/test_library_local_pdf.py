"""Self-authored PDF fixtures, local API and actual bounded parser only."""
import base64
import hashlib
import json
from pathlib import Path
import pytest

from tests.test_library import item, post
from tests.test_document_jobs import pdf_bytes, upload_pdf, claim, complete, handlers
from apps.api import document_jobs as docs

RIGHTS = dict(save_metadata='ALLOW', download='ALLOW', local_parse='ALLOW',
              translate='DENY', third_party='DENY', redistribute='DENY')


def declaration(**changes):
    return dict(dict(version='self-authored-pdf-v1', content='', content_type='application/pdf',
                license='Self-authored fixture; local use only', rights=RIGHTS,
                rights_evidence='Self-authored PDF only; storage and local research, no translation or redistribution.'), **changes)


def pdf_version(client):
    metadata=item(client,title='Self-authored synthetic PDF, not a third-party paper',
                  external_id=None, source_url='https://example.com/self-authored-pdf',license='UNKNOWN')
    response=post(client,f"/research-items/{metadata['id']}/versions",declaration())
    assert response.status_code==201,response.text
    return metadata,response.json()


def test_pdf_only_user_can_declare_permission_without_fabricating_text(client):
    metadata,version=pdf_version(client)
    assert version['content']=='' and not version['sha256'] and not version.get('path')
    assert version['segments']==[] and version['parse_status']=='NOT_STARTED'
    assert not version['license_verified'] and not version['source_identity_verified']


def test_text_scoped_declaration_must_not_authorize_a_different_pdf(client):
    metadata=item(client,license='UNKNOWN')
    version=post(client,f"/research-items/{metadata['id']}/versions",dict(
        version='abstract-v1',content='Self-authored abstract only.',license='Local abstract permission',
        rights=RIGHTS,rights_evidence='User allows this abstract only.')).json()
    response=upload_pdf(client,version['id'],pdf_bytes('Different self-authored full text.'))
    assert response.status_code==409,response.text
    assert response.json()['error']['code']=='PDF_SCOPE_REQUIRED'


def test_pdf_declaration_and_original_are_immutable_and_idempotent(client):
    metadata,version=pdf_version(client)
    endpoint=f"/research-items/{metadata['id']}/versions"
    again=post(client,endpoint,declaration());assert again.json()['id']==version['id'] and again.json()['duplicate']
    for change in [dict(rights_evidence='Other scope'),dict(content_type='text/plain',content='Not the PDF')]:
        response=post(client,endpoint,declaration(**change));assert response.status_code==409,response.text
    content=pdf_bytes('Self-authored PDF. No investment claim.')
    first=upload_pdf(client,version['id'],content);assert first.status_code==201,first.text
    assert first.json()['sha256']==hashlib.sha256(content).hexdigest()
    assert first.json()['license_snapshot']['verification']=='USER_ASSERTION_UNVERIFIED'
    assert first.json()['rights_basis']==declaration()['rights_evidence']
    assert first.json()['source_record_id'] and first.json()['source_record_sha256']
    assert upload_pdf(client,version['id'],content).json()['id']==first.json()['id']
    other=pdf_bytes('Other self-authored PDF.')
    refused=upload_pdf(client,version['id'],other);assert refused.status_code==409 and refused.json()['error']['code']=='IMMUTABLE_VERSION'
    assert not list(Path(client.app.state.var_dir).rglob(hashlib.sha256(other).hexdigest()+'.pdf'))


@pytest.mark.parametrize('change', [dict(content_type='text/plain'),dict(content='Fake PDF text'),
    dict(rights={**RIGHTS,'local_parse':'DENY'}),dict(rights={**RIGHTS,'translate':'ALLOW'}),dict(rights_evidence='  '),dict(license='UNKNOWN')])
def test_invalid_declarations_do_not_create_versions(client,change):
    metadata=item(client,external_id=None,source_url='https://example.com/pdf-invalid',license='UNKNOWN')
    response=post(client,f"/research-items/{metadata['id']}/versions",declaration(**change))
    assert response.status_code in (409,422),response.text
    assert client.get('/api/v1/research-items/'+metadata['id']).json()['versions']==[]


def test_save_only_cannot_even_run_readability_parser(client,monkeypatch):
    from tests.test_document_jobs import source
    version=source(client,rights={**RIGHTS,'local_parse':'DENY'})
    def forbidden(*args,**kwargs):pytest.fail('Readability parser ran without parsing permission')
    monkeypatch.setattr('apps.api.connectors.validate_pdf_file',forbidden)
    response=upload_pdf(client,version['id'],pdf_bytes())
    assert response.status_code==409 and response.json()['error']['code']=='BLOCKED_RIGHTS'
    assert not list(Path(client.app.state.var_dir).rglob('*.pdf'))


@pytest.mark.parametrize('case,code', [('empty','INVALID_PDF_MAGIC'),('damaged','PDF_NOT_READABLE'),('oversize','ASSET_SIZE'),('encrypted','PDF_NOT_READABLE'),('too_many_pages','PDF_NOT_READABLE')])
def test_invalid_pdf_has_clear_error_and_no_saved_original(client,case,code):
    _,version=pdf_version(client)
    content={'empty':lambda:b'', 'damaged':lambda:b'%PDF-1.7\nself-authored invalid structure\n%%EOF',
             'oversize':lambda:b'%PDF-'+b'x'*(docs.MAX_PDF_BYTES-9)+b'%%EOF',
             'encrypted':lambda:pdf_bytes(encrypted=True),'too_many_pages':lambda:pdf_bytes(text='',pages=101)}[case]()
    if case=='empty':content=b'Not a PDF'
    response=upload_pdf(client,version['id'],content)
    assert response.status_code==422 and response.json()['error']['code']==code,response.text
    assert not list(Path(client.app.state.var_dir).rglob('*.pdf'))
    assert not client.get('/api/v1/jobs').json()['items']


def test_blank_pdf_stays_needs_ocr_cannot_produce_evidence(client):
    metadata,version=pdf_version(client)
    asset=upload_pdf(client,version['id'],pdf_bytes(text='')).json()
    assert asset['verification']['text_status']=='NEEDS_OCR'
    queued=post(client,'/document-jobs/parse',dict(version_id=version['id'],asset_id=asset['id']));assert queued.status_code==202
    job=claim(client);result=docs.execute_parse(job['payload'],client.app.state.var_dir);complete(client,job,result)
    assert result['segments']==[] and result['status']=='NEEDS_OCR' and result['empty_pages']==[1]
    response=post(client,f"/research-items/{metadata['id']}/evidence",dict(version_id=version['id'],parse_id=result['id'],anchor='page:1:paragraph:1',quote='Invented content',claim='Must reject'))
    assert response.status_code==422,response.text


def test_same_version_concurrent_different_pdfs_cannot_mix(client):
    from concurrent.futures import ThreadPoolExecutor
    _,version=pdf_version(client)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses=list(pool.map(lambda text:upload_pdf(client,version['id'],pdf_bytes(text)),['First self-authored test.','Second self-authored test.']))
    assert sorted(r.status_code for r in responses)==[201,409]
    assert len(client.get(f"/api/v1/research-versions/{version['id']}/assets").json()['items'])==1


def test_existing_placeholder_with_pdf_cannot_be_filled_or_relicensed(client):
    metadata=item(client)
    placeholder=client.get('/api/v1/research-items/'+metadata['id']).json()['versions'][0]
    assert upload_pdf(client,placeholder['id'],pdf_bytes()).status_code==201
    response=post(client,f"/research-items/{metadata['id']}/versions",dict(version=placeholder['version'],content='Different source',license='SELF-AUTHORED'))
    assert response.status_code==409 and response.json()['error']['code']=='IMMUTABLE_VERSION'


def test_existing_text_with_pdf_keeps_exact_duplicate_compatibility(client):
    metadata=item(client)
    body=dict(version='text-and-pdf',content='Self-authored test original.',license='SELF-AUTHORED')
    path=f"/research-items/{metadata['id']}/versions"
    version=post(client,path,body).json()
    assert upload_pdf(client,version['id'],pdf_bytes(body['content'])).status_code==201
    same=post(client,path,body);assert same.status_code==201 and same.json()['duplicate'] and same.json()['id']==version['id']
    changed=post(client,path,{**body,'content':'Must not replace original.'})
    assert changed.status_code==409 and changed.json()['error']['code']=='IMMUTABLE_VERSION'


def test_pdf_hash_tamper_and_cross_version_cannot_become_evidence(client):
    metadata,version=pdf_version(client)
    content=pdf_bytes('Self-authored exact original.')
    asset=upload_pdf(client,version['id'],content).json()
    other=post(client,f"/research-items/{metadata['id']}/versions",declaration(version='second-pdf')).json()
    mismatch=post(client,'/document-jobs/parse',dict(version_id=other['id'],asset_id=asset['id']))
    assert mismatch.status_code==422 and mismatch.json()['error']['code']=='ASSET_VERSION_MISMATCH'
    assert post(client,'/document-jobs/parse',dict(version_id=version['id'],asset_id=asset['id'])).status_code==202
    job=claim(client);result=docs.execute_parse(job['payload'],client.app.state.var_dir);complete(client,job,result)
    # Only the newly created synthetic test asset is damaged here.
    Path(client.app.state.var_dir,asset['path']).write_bytes(b'changed self-authored test bytes')
    response=post(client,f"/research-items/{metadata['id']}/evidence",dict(version_id=version['id'],parse_id=result['id'],anchor=result['segments'][0]['anchor'],quote=result['segments'][0]['original'],claim='Must fail integrity'))
    assert response.status_code==409 and response.json()['error']['code']=='ASSET_INTEGRITY'


import selectors
import subprocess
import time
ROOT=Path(__file__).resolve().parents[1]

def test_actual_pdf_ui_to_parser_evidence_and_human_review(client, app, tmp_path):
    process = subprocess.Popen(['node', 'tests/libraryLocalPdfBridge.mjs'], cwd=ROOT/'apps/web',
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    content=pdf_bytes('Self-authored test only. Costs need evidence; no profit claim.')
    (tmp_path/'self-authored.pdf').write_bytes(content)
    initial = {'token': app.state.tokens['researcher'], 'html': str(tmp_path/'local-pdf-review.html'), 'pdf_base64': base64.b64encode(content).decode(), 'pdf_sha256': hashlib.sha256(content).hexdigest()}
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
            if message.get('operation')=='execute_document_worker':
                job=claim(client);result=docs.execute_parse(job['payload'],app.state.var_dir);complete(client,job,result)
                process.stdin.write(json.dumps({'seq':message['seq'],'status':200,'body':result})+'\n');process.stdin.flush();continue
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
    # The visual chooser is a convenience; advanced IDs remain independently checked.
    detail=client.get('/api/v1/research-items/'+summary['item_id']).json()
    review=next(r for r in detail['reviews'] if r['scoring']['scores']['relevance']==2)
    body={key:review[key] for key in ('decision','notes','scores','score_evidence','score_missing_reasons','gates')}
    body.update(evidence=['missing-or-foreign-evidence'],expected_version=detail['review_version'])
    refused=post(client,f"/research-items/{summary['item_id']}/reviews",body)
    assert refused.status_code==422 and refused.json()['error']['code']=='INVALID_EVIDENCE'
    foreign=item(client,title='Self-authored separate evidence fixture',external_id=None,
                 source_url='https://example.com/self-authored-separate-evidence',license='SELF-AUTHORED')
    foreign_version=post(client,f"/research-items/{foreign['id']}/versions",dict(
        version='test-v1',content='Self-authored foreign-item evidence only.',license='SELF-AUTHORED')).json()
    foreign_evidence=post(client,f"/research-items/{foreign['id']}/evidence",dict(
        version_id=foreign_version['id'],anchor=foreign_version['segments'][0]['anchor'],
        quote=foreign_version['content'],claim='This belongs to a different test item.')).json()
    assert foreign_evidence['item_id']==foreign['id']
    body['evidence']=[foreign_evidence['id']]
    cross_item=post(client,f"/research-items/{summary['item_id']}/reviews",body)
    assert cross_item.status_code==422 and cross_item.json()['error']['code']=='INVALID_EVIDENCE'
    unchanged=client.get('/api/v1/research-items/'+summary['item_id']).json()
    assert len(unchanged['reviews'])==2 and unchanged['review_version']==detail['review_version']
