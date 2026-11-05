import sys,copy
sys.path.insert(0,'/workspace/Codex-AG-action-pit')
import pytest
from fastapi import HTTPException
from tests.test_shadow_action_timeline import setup,revision
from tests.test_shadow_engine import step
from apps.api.shadow_action_timeline import select_timeline
from apps.api.shadow_action_readiness import version_sha256
from apps.api.shadow_engine import recover_missing_session

def test_post_record_cancel_blocked():
 f,rows=setup();revision(f,'2025-01-08T14:30:00+08:00',status='CANCELLED')
 a=step(f,rows,'2025-01-06');b=step(f,rows,'2025-01-07',a)
 with pytest.raises(HTTPException) as e:step(f,rows,'2025-01-08',b)
 assert e.value.detail['code']=='SHADOW_ACTION_REVISION_AFTER_ACCOUNTED_STAGE'

def test_receipt_cutoff_uses_max():
 f,_=setup();t=f['action_timeline'];t['declarations']['versions'][0]['received_at']='2025-01-07T14:59:00+08:00'
 a,s=select_timeline(t,f['action_version'],decision_at='2025-01-07T14:58:00+08:00')
 assert a['actions']==[]
 a,s=select_timeline(t,f['action_version'],decision_at='2025-01-07T14:59:00+08:00')
 assert a['actions'][0]['available_at']=='2025-01-07T14:59:00+08:00'

def test_missing_day_uses_economic_day_not_recovery_time():
 f,rows=setup();a=step(f,rows,'2025-01-06')
 b=recover_missing_session(f,a['accepted_rows'],a['accepted_batches'],session_date='2025-01-07',recovered_at='2025-01-10T15:30:00+08:00',previous=a)
 assert b['new_batch']['action_selection']['decision_at'].startswith('2025-01-07')
 assert b['effective_forward_days']==0

def test_malformed_validly_hashed_term_has_structured_rejection():
 f,_=setup();t=f['action_timeline'];r=t['declarations']['versions'][0]
 term=t['terms'].pop(r['terms_sha256']);term['cash_per_share']='-1'
 r['terms_sha256']=version_sha256(term);t['terms'][r['terms_sha256']]=term
 with pytest.raises(HTTPException) as e:select_timeline(t,f['action_version'],decision_at='2025-01-06T15:00:00+08:00')
 assert e.value.status_code==422

def test_post_record_reinstatement_after_cancellation_rejected():
 f,rows=setup();revision(f,'2025-01-07T14:30:00+08:00',status='CANCELLED');revision(f,'2025-01-08T14:30:00+08:00',status='ANNOUNCED')
 a=step(f,rows,'2025-01-06');b=step(f,rows,'2025-01-07',a)
 with pytest.raises(HTTPException) as e:step(f,rows,'2025-01-08',b)
 assert e.value.detail['code']=='SHADOW_ACTION_REVISION_AFTER_ACCOUNTED_STAGE'

def test_frozen_timeline_change_is_rejected_on_resume():
 f,rows=setup();a=step(f,rows,'2025-01-06');changed=copy.deepcopy(f)
 revision(changed,'2025-01-07T14:30:00+08:00')
 with pytest.raises(HTTPException) as e:step(changed,rows,'2025-01-07',a)
 assert e.value.detail['code']=='SHADOW_PROTOCOL_CHANGED'

def test_real_timeline_marker_not_accepted():
 f,_=setup();f['action_timeline']['synthetic']=False
 with pytest.raises(HTTPException) as e:select_timeline(f['action_timeline'],f['action_version'],decision_at='2025-01-06T15:00:00+08:00')
 assert e.value.detail['code']=='SHADOW_SYNTHETIC_ACTION_TIMELINE_REQUIRED'
