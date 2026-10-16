import copy,uuid,json
from pathlib import Path
import pytest
from apps.api.data import load_rows
from apps.api.core import database
from tests.test_models import post

def exclusion(symbols=None,start='2025-01-02',end='2025-01-02',fields=None):
    return {'symbols':symbols or ['SH.600000'],'start_date':start,'end_date':end,'fields':fields or ['close'],'reason_code':'MANUAL_REVIEW','reason':'synthetic quality review'}
def draft(client,parent,ranges=None):
    response=post(client,'/data/quarantine-drafts',{'parent_dataset_id':parent['id'],'expected_parent_sha256':parent['sha256'],'excluded_ranges':ranges or [exclusion()]})
    assert response.status_code==201,response.text
    return response.json()
def validated(client,value):
    r=post(client,f"/data/quarantine-drafts/{value['id']}/validate",{'expected_revision':value['revision']});assert r.status_code==200,r.text
    return r.json()
def published(client,value):
    value=validated(client,value);assert value['status']=='PASS_WITH_EXCLUSIONS',value
    r=post(client,f"/data/snapshots/{value['id']}/publish",{'expected_revision':value['revision'],'validation_hash':value['validation_hash']});assert r.status_code==201,r.text
    return r.json()
def test_mask_preserves_bytes_axes_and_audit_rows(client,app):
    parent=post(client,'/datasets/demo',{}).json();original=(Path(app.state.var_dir)/parent['path']).read_bytes()
    child=published(client,draft(client,parent,[exclusion(),exclusion(fields=['volume'])]))
    assert child['row_count']==240 and child['eligible_row_count']==239 and child['excluded_row_count']==1
    assert len(child['session_dates'])==80 and len(child['excluded_ranges'])==2
    assert child['quarantine_summary']['newly_excluded_row_count']==1
    assert (Path(app.state.var_dir)/child['path']).read_bytes()==original==(Path(app.state.var_dir)/parent['path']).read_bytes()
    assert len(load_rows(app.state.var_dir,child['id']))==239
    assert len(load_rows(app.state.var_dir,child['id'],include_excluded=True))==240
    later=published(client,draft(client,child,[exclusion(start='2025-01-03',end='2025-01-03')]))
    assert later['eligible_row_count']==238 and later['ancestor_dataset_ids']==[child['id'],parent['id']]
    assert later['session_dates']==child['session_dates']
def test_invalid_all_rows_duplicate_and_stale_preview(client):
    parent=post(client,'/datasets/demo',{}).json()
    bad=validated(client,draft(client,parent,[exclusion(['NOT.REAL'])]));assert bad['status']=='BLOCKED'
    allrows=validated(client,draft(client,parent,[exclusion(parent['symbols'],parent['start_date'],parent['end_date'])]));assert allrows['status']=='BLOCKED'
    duplicate=post(client,'/data/quarantine-drafts',{'parent_dataset_id':parent['id'],'expected_parent_sha256':parent['sha256'],'excluded_ranges':[exclusion(),exclusion()]});assert duplicate.status_code==422
    good=validated(client,draft(client,parent));body={'parent_dataset_id':parent['id'],'expected_parent_sha256':parent['sha256'],'excluded_ranges':[exclusion(start='2025-01-03',end='2025-01-03')],'expected_revision':1}
    r=client.put('/api/v1/data/quarantine-drafts/'+good['id'],json=body,headers={'Idempotency-Key':str(uuid.uuid4())});assert r.status_code==200,r.text
    r=post(client,f"/data/snapshots/{good['id']}/publish",{'expected_revision':1,'validation_hash':good['validation_hash']});assert r.status_code==409
def test_publish_rechecks_corrupted_source(client,app):
    parent=post(client,'/datasets/demo',{}).json();value=validated(client,draft(client,parent))
    (Path(app.state.var_dir)/parent['path']).write_bytes(b'corrupt synthetic fixture')
    response=post(client,f"/data/snapshots/{value['id']}/publish",{'expected_revision':1,'validation_hash':value['validation_hash']});assert response.status_code==409

def test_restore_keeps_history_and_cas_and_ancestor_gate(client,app):
    parent=post(client,'/datasets/demo',{}).json();child=published(client,draft(client,parent))
    withdrawal=post(client,f"/data/snapshots/{parent['id']}/withdraw",{'reason':'review','expected_sha256':parent['sha256']}).json()
    with pytest.raises(Exception) as exc:load_rows(app.state.var_dir,child['id'])
    assert exc.value.status_code==409
    body={'reason':'verified byte identity; operator restores use','expected_sha256':parent['sha256'],'expected_event_id':withdrawal['id']}
    restoration=post(client,f"/data/snapshots/{parent['id']}/restore",body);assert restoration.status_code==201,restoration.text
    assert len(load_rows(app.state.var_dir,child['id']))==239
    detail=client.get('/api/v1/datasets/'+child['id']).json();assert detail['reassessment']['status']=='REASSESSMENT_REQUIRED' and detail['reassessment']['new_runs_allowed']
    assert post(client,f"/data/snapshots/{parent['id']}/restore",body).json()['duplicate']
    assert post(client,f"/data/snapshots/{parent['id']}/withdraw",{'reason':'review','expected_sha256':parent['sha256']}).status_code==409
    again=post(client,f"/data/snapshots/{parent['id']}/withdraw",{'reason':'new review','expected_sha256':parent['sha256'],'expected_event_id':restoration.json()['id']});assert again.status_code==201,again.text
    assert post(client,f"/data/snapshots/{parent['id']}/restore",body).status_code==409

def test_raw_parent_chain_and_restored_backup_remain_verified(client,app,tmp_path):
    from tests.test_raw_inputs import prepared
    from apps.api.platform import restore_backup
    from apps.api.data import get_dataset_manifest
    original,raw,spec=prepared(client,'/api/v1')
    norm=post(client,'/data/normalization-runs',spec);assert norm.status_code==201,norm.text
    parent=client.get('/api/v1/datasets/'+norm.json()['dataset_id']).json()
    child=published(client,draft(client,parent))
    assert len(load_rows(app.state.var_dir,child['id']))==239
    backup=post(client,'/backups',{});assert backup.status_code==201,backup.text
    restored=tmp_path/'restored'
    restore_backup(Path(app.state.var_dir)/'backups'/backup.json()['id'],restored)
    assert get_dataset_manifest(restored,child['id'])['normalization_lineage']==parent['normalization_lineage']
    assert len(load_rows(restored,child['id']))==239
    rawpath=Path(app.state.var_dir)/'raw_inputs'/(raw['raw_sha256']+'.bin');rawpath.write_bytes(b'corrupt original synthetic')
    with pytest.raises(Exception) as exc:load_rows(app.state.var_dir,child['id'])
    assert exc.value.status_code==409

def test_parent_impact_includes_descendant_experiment_and_model(client,app):
    parent=post(client,'/datasets/demo',{}).json();child=published(client,draft(client,parent))
    experiment=post(client,'/experiments',{'name':'child immutable research','dataset_id':child['id']});assert experiment.status_code==201,experiment.text
    model=post(client,'/model-experiments',{'name':'child immutable model','dataset_id':child['id']});assert model.status_code==201,model.text
    withdrawal=post(client,f"/data/snapshots/{parent['id']}/withdraw",{'reason':'ancestor quality','expected_sha256':parent['sha256']});assert withdrawal.status_code==201,withdrawal.text
    impact=withdrawal.json()['impact_at_withdrawal']
    assert child['id'] in impact['affected_dataset_ids']
    assert experiment.json()['id'] in impact['experiment_ids']
    assert model.json()['id'] in impact['model_ids']

def test_ancestry_validation_uses_one_scoped_visit_per_version(client,app,monkeypatch):
    from apps.api import data_quarantine as quarantine
    from apps.api.data import get_dataset_manifest
    parent=post(client,'/datasets/demo',{}).json()
    dates=sorted({r['date'] for r in load_rows(app.state.var_dir,parent['id'])})
    for day in dates[:8]:parent=published(client,draft(client,parent,[exclusion(start=day,end=day)]))
    calls=[];original=quarantine._verify_derivation
    def counted(var,metadata):
        calls.append(metadata['id']);return original(var,metadata)
    monkeypatch.setattr(quarantine,'_verify_derivation',counted)
    get_dataset_manifest(app.state.var_dir,parent['id'])
    assert len(calls)==8 and len(set(calls))==8
    calls.clear()
    get_dataset_manifest(app.state.var_dir,parent['id'])
    assert len(calls)==8 # Cache never survives an outer verification; later corruption must be rechecked.
