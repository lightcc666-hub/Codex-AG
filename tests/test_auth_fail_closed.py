"""No product app, credential generation, DB or listening socket."""
import httpx
import asyncio
import pytest
from fastapi import FastAPI,Request
from apps.api.security import SecurityMiddleware,validate_tokens,ROLES

@pytest.mark.parametrize('change',[{'owner':''},{'owner':' '},{'owner':None},{'owner':[]},{'owner':'中文'},{'owner':'TEST_viewer'}])
def test_invalid_role_maps_rejected(change):
    with pytest.raises(RuntimeError):validate_tokens({**{r:'TEST_'+r for r in ROLES},**change})

def test_missing_unknown_and_non_mapping_rejected():
    for values in ({'owner':'TEST'},[],None,{**{r:'TEST_'+r for r in ROLES},'unknown':'TEST_other'}):
        with pytest.raises(RuntimeError):validate_tokens(values)
    validate_tokens({r:'TEST_'+r for r in ROLES})

def test_bad_configuration_never_authenticates_anonymous():
    app=FastAPI();app.state.tokens={'owner':''};app.add_middleware(SecurityMiddleware)
    @app.get('/api/v1/settings')
    def endpoint(request:Request):return {'actor':request.state.actor}
    async def probe():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://testserver') as client:
            for headers in ({},{'Authorization':'Bearer '},{'Authorization':'Bearer   '},{'X-Role':'owner'}):
                assert (await client.get('/api/v1/settings',headers=headers)).status_code==401
            app.state.tokens={'owner':'TEST_OWNER','viewer':'TEST_VIEWER'}
            response=await client.get('/api/v1/settings',headers={'Authorization':'Bearer TEST_VIEWER','X-Role':'owner'})
            assert response.status_code==200 and response.json()['actor']=='viewer'
            assert (await client.post('/api/v1/shadow-accounts',headers={'Authorization':'Bearer TEST_VIEWER'})).status_code==403
    asyncio.run(probe())


def test_bad_loaded_config_is_not_rewritten(monkeypatch):
    from apps.api import security,workbench_writer
    import json
    writes=[]
    class SyntheticPath:
        def __truediv__(self,key):return self
        def exists(self):return True
        def read_text(self):return json.dumps({**{r:'TEST_'+r for r in ROLES},'owner':''})
        def write_text(self,*args,**kwargs):writes.append(True)
    monkeypatch.setattr(security,'Path',lambda _:SyntheticPath())
    monkeypatch.setattr(workbench_writer,'require_owner',lambda _:None)
    monkeypatch.delenv('ASHARE_OWNER_TOKEN',raising=False)
    monkeypatch.delenv('ASHARE_WORKER_TOKEN',raising=False)
    with pytest.raises(RuntimeError):security.tokens_for('unused-synthetic-path')
    assert writes==[]
