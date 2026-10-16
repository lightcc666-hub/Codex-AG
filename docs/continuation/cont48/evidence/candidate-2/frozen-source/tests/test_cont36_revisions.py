"""Author tests for append-only declarations, durable CAS and artifact identity."""
import json
import sqlite3
import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from apps.api import research_failure_revisions as r, research_failures as f
from apps.api.core import digest, database


@pytest.fixture
def store():
    c = sqlite3.connect(':memory:'); c.row_factory = sqlite3.Row
    f.apply_schema(c); r.apply_schema(c)
    c.execute('CREATE TABLE research_batches(id TEXT PRIMARY KEY,experiment_id TEXT,manifest TEXT,manifest_hash TEXT)')
    manifest = dict.fromkeys(r.MANIFEST_FIELDS, False)
    manifest.update(baseline_manifest={'fixed': 'baseline'}, baseline_manifest_hash=digest({'fixed': 'baseline'}),
                    baseline_experiment_id='experiment', baseline_config={'strategy':'cash'},
                    candidates=[{'holding_days':3}], engine_identity={'batch':'fixed'}, budgets={'max_candidates':2})
    c.execute('INSERT INTO research_batches VALUES(?,?,?,?)', ('batch','experiment',json.dumps(manifest),digest(manifest)))
    base = {'id':'failure','batch_id':'batch','family':'cash','job_error':'Original failure',
            'authority':'UNVERIFIED','budget_snapshot':{'actual_attempts':None,'reserved_attempts':2}}
    c.execute('INSERT INTO research_failure_records VALUES(?,?,?,?,?)', ('failure','batch','cash',json.dumps(base),digest(base)))
    c.commit()
    yield c, base, manifest
    c.close()


def body(base, manifest, **updates):
    value = {'expected_head_sha256':digest(base),'attribution':'Operator disagrees with classification',
             'applicability':'Limited to fixed local batch','reason':'Preserve original error and evidence',
             'disposition':'DISPUTED','evidence_refs':[{'batch_id':'batch','manifest_sha256':digest(manifest)}],
             'confirmation':r.CONFIRMATION}
    value.update(updates)
    return r.RevisionInput(**value)


def append(store, key='first', **updates):
    c, base, manifest = store
    c.execute('BEGIN IMMEDIATE')
    try:
        result = r.append_revision(c, 'failure', body(base,manifest,**updates), key, 'owner')
        c.commit()
        return result
    except Exception:
        c.rollback();raise


def test_original_unknown_and_machine_authority_remain_exactly_unchanged(store):
    c, base, manifest = store
    first = append(store)
    assert first['authority']=='OPERATOR_DECLARATION' and first['sequence']==1
    second = append(store,'second',expected_head_sha256=first['sha256'],disposition='ANNOTATED')
    view = r.view(c,'failure')
    assert view['head_sha256']==second['sha256'] and view['base_sha256']==digest(base)
    assert [item['disposition'] for item in view['items']]==['DISPUTED','ANNOTATED']
    assert json.loads(c.execute('SELECT payload FROM research_failure_records').fetchone()[0])==base
    assert r.family_reviews(c,[base])['disputed'] is False
    assert r.family_reviews(c,[])=={'views':{},'heads':{},'disputed':False}


def test_durable_retry_returns_first_entity_after_head_has_advanced(store):
    first=append(store)
    append(store,'second',expected_head_sha256=first['sha256'],disposition='ANNOTATED')
    assert append(store)==first
    with pytest.raises(HTTPException) as error:append(store,reason='Changed reason same durable key')
    assert error.value.detail['code']=='IDEMPOTENCY_CONFLICT'
    assert len(r.view(store[0],'failure')['items'])==2


def test_stale_head_does_not_append_and_dispute_is_visible(store):
    first=append(store)
    with pytest.raises(HTTPException) as error:append(store,'another')
    assert error.value.detail['code']=='RESEARCH_FAILURE_REVISION_HEAD_CONFLICT'
    reviews=r.family_reviews(store[0],[store[1]])
    assert reviews['disputed'] is True and reviews['heads']=={'failure':first['sha256']}
    assert len(reviews['views']['failure']['items'])==1


@pytest.mark.parametrize('updates',[{'attribution':'   '},{'reason':' x '},{'applicability':'\n\t  '},
                                  {'confirmation':'APPROVE_RETRY'},{'disposition':'VERIFIED'},
                                  {'evidence_refs':[]}])
def test_reject_ambiguous_or_unbounded_input(store,updates):
    with pytest.raises(ValidationError):body(store[1],store[2],**updates)


def test_missing_tampered_and_duplicate_evidence_rejected(store):
    c,base,manifest=store
    for ref in ({'batch_id':'missing','manifest_sha256':digest(manifest)},
                {'batch_id':'batch','manifest_sha256':'0'*64}):
        with pytest.raises(HTTPException) as error:append(store,evidence_refs=[ref])
        assert error.value.detail['code']=='RESEARCH_FAILURE_REVISION_EVIDENCE'
    ref={'batch_id':'batch','manifest_sha256':digest(manifest)}
    with pytest.raises(ValidationError):body(base,manifest,evidence_refs=[ref,ref])
    manifest.pop('budgets')
    c.execute('UPDATE research_batches SET manifest=?,manifest_hash=?',(json.dumps(manifest),digest(manifest)));c.commit()
    with pytest.raises(HTTPException):append(store,evidence_refs=[{'batch_id':'batch','manifest_sha256':digest(manifest)}])
    assert r.view(c,'failure')['items']==[]


@pytest.mark.parametrize('field,value',[('id','moved'),('sequence',2),('previous_sha256','0'*64),
                                      ('request_key','moved'),('request_sha256','0'*64),('failure_id','hidden')])
def test_index_corruption_rejected_even_on_same_key_replay(store,field,value):
    c=store[0];append(store)
    trigger=r._objects()[r.TABLE+'_update']
    c.execute('DROP TRIGGER '+r.TABLE+'_update')
    c.execute('UPDATE research_failure_revisions SET '+field+'=?',(value,))
    c.execute(trigger);c.commit()
    with pytest.raises(HTTPException) as error:append(store)
    assert error.value.detail['code']=='RESEARCH_FAILURE_REVISION_INTEGRITY'


def test_rehashed_payload_cannot_change_indexed_actor_request(store):
    c=store[0];first=append(store)
    payload={k:v for k,v in first.items() if k!='sha256'}
    payload['request']['actor']='other-owner'
    c.execute('DROP TRIGGER '+r.TABLE+'_update')
    c.execute('UPDATE research_failure_revisions SET payload=?,sha256=?',(json.dumps(payload),digest(payload)))
    c.execute(r._objects()[r.TABLE+'_update']);c.commit()
    with pytest.raises(HTTPException):r.view(c,'failure')


def test_history_update_delete_and_extra_trigger_rejected(store):
    c=store[0];append(store)
    for sql in ('DELETE FROM research_failure_revisions','UPDATE research_failure_revisions SET sequence=3'):
        with pytest.raises(sqlite3.IntegrityError):c.execute(sql)
    c.execute('CREATE TRIGGER injected AFTER INSERT ON research_failure_revisions BEGIN SELECT 1; END')
    with pytest.raises(HTTPException):r.validate_schema(c)


def test_partial_schema_and_legacy_total_loss_fail_closed(tmp_path):
    with database(tmp_path) as c:c.execute('CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT NOT NULL)')
    r.init_db(tmp_path)
    with database(tmp_path) as c:
        c.execute('DROP TRIGGER '+r.TABLE+'_delete')
        with pytest.raises(HTTPException):r.apply_schema(c)
        c.execute('DROP TABLE '+r.TABLE)
    with pytest.raises(HTTPException):r.init_db(tmp_path)
    with database(tmp_path) as c:
        with pytest.raises(HTTPException):r.apply_schema(c)
        assert not c.execute('SELECT name FROM sqlite_master WHERE name=?',(r.TABLE,)).fetchone()


def test_no_partial_append_when_caller_rolls_back(store):
    c,base,manifest=store
    c.execute('BEGIN IMMEDIATE')
    r.append_revision(c,'failure',body(base,manifest),'rollback','owner')
    c.rollback()
    assert r.view(c,'failure')['items']==[]
