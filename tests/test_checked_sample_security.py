"""Only isolated synthetic files, role tokens and bounded request generators."""
import base64
import json
import pytest
from apps.api.core import database
from test_checked_sample_import import payload
from test_portfolio_research import post


def test_raw_storage_directory_symlink_is_rejected(client,app,tmp_path):
    outside=tmp_path/'outside-synthetic';outside.mkdir()
    folder=app.state.var_dir/'raw_inputs';assert not folder.exists()
    folder.symlink_to(outside,target_is_directory=True)
    result=post(client,'/data/checked-sample-imports',payload())
    assert result.status_code==409,result.text
    assert not list(outside.iterdir())


def test_oversized_declaration_is_rejected_before_publishing(client,app):
    body=payload();body['declaration']['valid_until']='2099-01-01T00:00:00.'+'0'*70000+'Z'
    result=post(client,'/data/checked-sample-imports',body)
    assert result.status_code in (413,422),result.text
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT count(*) FROM reference_versions').fetchone()[0]==0
        assert c.execute('SELECT count(*) FROM normalization_runs').fetchone()[0]==0


@pytest.mark.parametrize('field,size',[('sample_base64',5*1024*1024+1),('reference_base64',4*1024*1024+1),('license_evidence_base64',1024*1024+1)])
def test_each_decoded_file_cap_is_enforced(client,app,field,size):
    body=payload();body[field]=base64.b64encode(b'x'*size).decode()
    r=post(client,'/data/checked-sample-imports',body)
    assert r.status_code in (413,422)
    with database(app.state.var_dir) as c:assert c.execute('SELECT count(*) FROM normalization_runs').fetchone()[0]==0


def test_raw_original_read_is_bounded(client,app,monkeypatch):
    from apps.api import raw_inputs
    from fastapi import HTTPException
    r=post(client,'/data/checked-sample-imports',payload());assert r.status_code==201
    meta=raw_inputs.read_record(app.state.var_dir,'raw_files',r.json()['raw_file_id'])
    p=app.state.var_dir/'raw_inputs'/(meta['raw_sha256']+'.bin');p.write_bytes(b'x'*(raw_inputs.MAX_BYTES+1))
    # A corrupted file must not trigger the old unbounded read_bytes path.
    monkeypatch.setattr(type(p),'read_bytes',lambda _:pytest.fail('unbounded original read'))
    with pytest.raises(HTTPException):raw_inputs.raw_content(app.state.var_dir,meta['id'])


def test_chunked_total_limit_stops_reading_oversized_request(app):
    import asyncio
    import httpx
    async def check():
        sent=[]
        async def chunks():
            for i in range(20):
                sent.append(i);yield b' '*1024*1024
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://testserver') as c:
            r=await c.post('/api/v1/data/checked-sample-imports',content=chunks(),headers={
                'Authorization':'Bearer '+app.state.tokens['owner'],'Idempotency-Key':'bounded-stream','Content-Type':'application/json'})
        assert r.status_code==413
        assert len(sent)==11
    asyncio.run(check())

def test_symlink_directory_after_import_blocks_runtime(client,app,tmp_path):
    from apps.api.shadow_admission import admit_snapshot
    from fastapi import HTTPException
    r=post(client,'/data/checked-sample-imports',payload());assert r.status_code==201
    folder=app.state.var_dir/'raw_inputs';moved=tmp_path/'moved-originals';folder.rename(moved);folder.symlink_to(moved,target_is_directory=True)
    with pytest.raises(HTTPException) as e:admit_snapshot(app.state.var_dir,r.json()['dataset_id'])
    assert e.value.status_code==409
