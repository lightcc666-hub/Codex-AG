"""Explicit managed synthetic handoff; no prototype installation or real data."""
import copy
import json
import sys

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from apps.api import shadow_prestate_inputs as archive, shadow_prestate_compute as prestate
from apps.api import shadow_segmented_result as segments, shadow_runtime as runtime
from apps.api import shadow_inputs as inputs, shadow_parent_chain as chain
from apps.api.core import database,digest
from apps.api.main import create_app
from apps.api.workbench_writer import RuntimeWriter
from tests.test_shadow_compute_wire import managed as base
from tests.test_shadow_runtime import prepare_shadow,daily
from tests.test_portfolio_research import ok,post
from tests import test_shadow_prestate_inputs as existing, test_shadow_publication_readback as publication
from tests import test_shadow_parent_handoff as original
from tests.test_shadow_parent_handoff import stored,fingerprint,rollback_damage,encoded_call

pytestmark=pytest.mark.skipif(sys.platform!='linux',reason='managed Linux synthetic only')


def direct_config(f):
    f['config'].update(compute_mode=prestate.MODE,compute_transport='JSON_V1',input_capture=archive.CONTRACT,
        result_storage=segments.CONTRACT,parent_handoff=archive.DIRECT_HANDOFF,
        input_lineage='OFF',packed_archive_check='OFF',result_archive_check='OFF')


@pytest.fixture
def managed(base):
    client,app,f=base;direct_config(f)
    f['strategy']=ok(client,'/shadow-strategies',f['config'])
    ok(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':f['data']['id']})
    return base


@pytest.fixture(scope='module')
def completed_case(tmp_path_factory):
    root=tmp_path_factory.mktemp('direct-handoff')/'runtime'
    with RuntimeWriter(root),pytest.MonkeyPatch.context() as patch:
        app=create_app(root)
        with TestClient(app) as client:
            client.headers['Authorization']='Bearer '+app.state.tokens['owner']
            f=prepare_shadow(client,app,patch);direct_config(f)
            f['strategy']=ok(client,'/shadow-strategies',f['config'])
            ok(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':f['data']['id']})
            for day in (62,63,64):assert daily(client,f,day).status_code==200
            yield client,app,f


def test_default_old_and_invalid_selection_permissions(managed,monkeypatch):
    client,app,f=managed
    assert runtime.StrategyInput.model_fields['parent_handoff'].default==archive.SERIALIZED_HANDOFF
    for config in ({},{'parent_handoff':archive.SERIALIZED_HANDOFF}):
        assert archive.handoff_mode({'content':{'config':config}})==archive.SERIALIZED_HANDOFF
    for value in (None,False,'unknown'):
        with pytest.raises(HTTPException,match='HANDOFF_MODE'):
            archive.handoff_mode({'content':{'config':{'parent_handoff':value}}})
        assert post(client,'/shadow-strategies',{**f['config'],'parent_handoff':value}).status_code==422
    for change in ({'input_capture':'NONE'},{'input_capture':'FROZEN_UNIQUE_PACKED_V1'},
                   {'compute_mode':'IN_PROCESS'},{'result_storage':'INLINE_V1'},{'input_lineage':'COMMITTED_PARENT_V1'}):
        assert post(client,'/shadow-strategies',{**f['config'],**change}).status_code==422
    for role in ('viewer','researcher','research_worker'):
        assert post(client,'/shadow-strategies',f['config'],app,role).status_code==403
    alternate=ok(client,'/shadow-accounts',{'name':'self authored old default','mode':'BACKFILL','initial_cash':'100000'})
    config={**f['config'],'account_id':alternate['id'],'name':'serialized control'};config.pop('parent_handoff')
    control=ok(client,'/shadow-strategies',config)
    assert control['content']['config']['parent_handoff']==archive.SERIALIZED_HANDOFF
    ok(client,'/shadow-observations',{'strategy_version':control['id'],'snapshot_id':f['data']['id']})
    monkeypatch.setattr(archive._DirectParentHandoff,'__init__',lambda *a:pytest.fail('default selected direct path'))
    assert daily(client,{**f,'strategy':control,'account':alternate},62).status_code==200
    # An existing account cannot silently switch its frozen audit semantics.
    changed=post(client,'/shadow-strategies',{**config,'parent_handoff':archive.DIRECT_HANDOFF})
    assert changed.status_code==409 and changed.json()['error']['code']=='SHADOW_INPUT_UNIQUE_NEW_ACCOUNT_REQUIRED'


def test_nonmanaged_and_nonbackfill_rejected(client,app,monkeypatch):
    f=prepare_shadow(client,app,monkeypatch);direct_config(f)
    reply=post(client,'/shadow-strategies',f['config'])
    assert reply.status_code==409 and reply.json()['error']['code']=='SHADOW_INPUT_MANAGED_BACKFILL_REQUIRED'
    cfg=copy.deepcopy(f['config'])
    for content in ({'config':cfg,'account_mode':'SYNTHETIC_SHADOW','synthetic':True},
                    {'config':cfg,'account_mode':'BACKFILL','synthetic':False}):
        with pytest.raises(HTTPException):archive.handoff_mode({'content':content})


def test_three_day_bytes_sources_and_mutation_guards(completed_case,monkeypatch):
    with stored(completed_case) as (c,s,rows):
        before=fingerprint(c);expected=encoded_call(archive.for_run(c,s,rows[-1]))
        direct=archive._DirectParentHandoff;created=[];init=direct.__init__
        def track(self,*a):init(self,*a);created.append(self)
        monkeypatch.setattr(direct,'__init__',track)
        assert encoded_call(archive.for_run(c,s,rows[-1]))==expected
        assert created and all(x.closed and not x.pending for x in created)
        assert fingerprint(c)==before
    original.test_source_admission_is_fresh_after_success_and_all_parent_hits(completed_case,monkeypatch)
    # Target the actual selected class, not a configurable/runtime injection.
    remember=archive._DirectParentHandoff.remember
    with stored(completed_case) as (c,s,rows):
        for fault in ('noop_write','schema'):
            with rollback_damage(c),monkeypatch.context() as patch:
                seen=[]
                def mutate(self,connection,*a):
                    remember(self,connection,*a)
                    if seen:return
                    seen.append(True)
                    if fault=='noop_write':connection.execute('UPDATE shadow_daily_runs SET fence=fence WHERE id=?',(rows[0]['id'],))
                    else:connection.execute('CREATE TABLE self_authored_direct_schema(x)')
                patch.setattr(archive._DirectParentHandoff,'remember',mutate)
                with pytest.raises(HTTPException,match='HANDOFF_CONTEXT'):archive.for_run(c,s,rows[-1])


@pytest.mark.parametrize('when',['after_capture','before_consume','after_consume','accepted_rows'])
def test_nested_object_mutation_rejected(completed_case,monkeypatch,when):
    with stored(completed_case) as (c,s,rows):
        before=fingerprint(c);seen=[];cls=archive._DirectParentHandoff
        if when=='after_capture':
            remember=cls.remember
            def mutate(self,connection,strategy,row,public,budget):
                remember(self,connection,strategy,row,public,budget)
                if not seen:seen.append(True);public['canonical_ledger'].append({'bad':'self authored'})
            monkeypatch.setattr(cls,'remember',mutate)
        elif when in ('before_consume','after_consume'):
            consume=cls._public
            def mutate(self,c,row,data,**kw):
                item=self.pending.get(row['id'])
                if when=='before_consume' and item is not None and not seen:
                    seen.append(True);item[1]['canonical_ledger'].append({'bad':'self authored'})
                public=consume(self,c,row,data,**kw)
                if when=='after_consume' and item is not None and not seen:
                    seen.append(True);public['canonical_ledger'].append({'bad':'self authored'})
                return public
            monkeypatch.setattr(cls,'_public',mutate)
        else:
            arguments=archive._arguments
            def mutate(*a,**kw):
                value=arguments(*a,**kw)
                if value['previous'] is not None and not seen:
                    seen.append(True);value['previous']['accepted_rows'].append({'bad':'self authored'})
                return value
            monkeypatch.setattr(archive,'_arguments',mutate)
        with pytest.raises(HTTPException) as caught:archive.for_run(c,s,rows[-1])
        assert caught.value.detail['code'].endswith({'after_capture':'FULL_PARENT','before_consume':'HANDOFF_SHA',
            'after_consume':'PARENT_IDENTITY','accepted_rows':'FULL_PARENT'}[when])
        assert seen and fingerprint(c)==before


@pytest.mark.parametrize('change',['unknown',archive.SERIALIZED_HANDOFF])
def test_persisted_selection_tamper_never_downgrades(managed,change):
    client,app,f=managed;reply=daily(client,f,62);assert reply.status_code==200
    with database(app.state.var_dir) as c:
        s=runtime.strategy(c,f['strategy']['id']);content=copy.deepcopy(s['content']);content['config']['parent_handoff']=change
        c.execute('DROP TRIGGER shadow_strategy_identity')
        c.execute('UPDATE shadow_strategies SET content=?,sha=? WHERE id=?',(json.dumps(content),digest(content),s['id']))
        c.execute("CREATE TRIGGER shadow_strategy_identity BEFORE UPDATE OF content,sha,account_id ON shadow_strategies BEGIN SELECT RAISE(ABORT,'shadow strategy immutable'); END")
    assert client.get('/api/v1/daily-runs/'+reply.json()['id']).status_code==409
    assert daily(client,f,63).status_code==409


def test_actual_large_worker_concurrency_reports_restart(managed,monkeypatch,tmp_path):
    existing.test_two_large_results_actual_worker_bytes_reports_restart(managed,monkeypatch,tmp_path)


def test_gap_duplicates_lost_response(managed,monkeypatch,tmp_path):
    existing.test_gap_duplicate_lost_response_and_shared_capacity(managed,monkeypatch,tmp_path)


@pytest.mark.parametrize('fault',['input_trailing','input_stream','ancestor','reference_budget'])
def test_api_bad_content_or_budget_stays_closed(managed,monkeypatch,fault):
    existing.test_reference_content_and_resource_fail_closed(managed,monkeypatch,fault)


def test_source_withdrawn_during_worker_blocks_publication(managed,monkeypatch,tmp_path):
    existing.test_actual_worker_faults_preserve_prior_and_unknown_running(managed,monkeypatch,'withdraw',tmp_path)


@pytest.mark.parametrize('operation',['advance','gap'])
@pytest.mark.parametrize('fault',['read_budget','deadline','missing_block','event','state'])
def test_atomic_precommit_guard(managed,monkeypatch,tmp_path,operation,fault):
    publication.test_terminal_readback_failure_rolls_back_publication(managed,monkeypatch,tmp_path,operation,fault)


def test_actual_process_exit_before_readback(managed,monkeypatch,tmp_path):
    publication.test_process_death_after_terminal_row_before_readback(managed,monkeypatch,tmp_path)
