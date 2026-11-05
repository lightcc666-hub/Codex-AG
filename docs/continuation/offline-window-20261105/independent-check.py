import unittest,importlib.util,pathlib,copy,hashlib,datetime as dt
P=pathlib.Path('/workspace/Codex-AG-action-pit/apps/api/shadow_window_readiness.py');s=importlib.util.spec_from_file_location('m',P);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
H=lambda x:hashlib.sha256(str(x).encode()).hexdigest()
START=dt.date(2026,1,1)
def day(n):return (START+dt.timedelta(days=n)).isoformat()
def t(n,h=16):return day(n)+f'T{h:02}:00:00+08:00'
def fixture(n=61,invalid=()):
 p={'id':'p','strategy_version':H('strategy'),'frozen_at':'2025-12-31T16:00:00+08:00','start_date':day(0),'target_valid_days':60,'exchanges':['SH'],'initial_state_sha256':H('initial')}
 cal={'version_sha256':H('calendar'),'coverage_start':day(0),'coverage_end':day(n-1),'sessions':[{'exchange':'SH','date':day(i),'is_open':True,'available_at':'2025-12-31T15:00:00+08:00'} for i in range(n)]}
 records=[];state=H('initial');gap=False
 for i in range(n):
  r={'record_id':f'r{i}','protocol_id':'p','strategy_version':p['strategy_version'],'business_date':day(i),'mode':'FORWARD_CANDIDATE','synthetic':True,'status':'FINALIZED','data_status':'PASS','reconciliation':'PASS','received_at':t(i,15),'recorded_at':t(i,15),'decision_at':t(i),'finalized_at':t(i,17),'receipt_sha256':H(f'receipt{i}'),'opening_state_sha256':state,'closing_state_sha256':H(f'state{i}'),'recovery_evidence_sha256':H(f'recovery{i}') if gap else None}
  if i in invalid:r['data_status']='MISSING'
  else:state=r['closing_state_sha256']
  gap=i in invalid;records.append(r)
 return {'schema_version':'shadow-window-declarations-v1','protocol':p,'calendar':cal,'records':records}
class Review(unittest.TestCase):
 def runwindow(self,b,n=60):
  r=m.assess_observation_window(b,as_of=t(n,18));self.assertFalse(r['live_permission']);self.assertFalse(r['promotion_authorized']);self.assertEqual(r['effective_real_observation_days'],0);self.assertEqual(r['effective_day_increment'],0);return r
 def test_sixty_valid_days_after_sixty_first_attempt(self):
  b=fixture(61,invalid=(20,));r=self.runwindow(b);self.assertEqual(r['hypothetical_qualifying_days'],60);self.assertTrue(r['hypothetical_target_reached']);self.assertEqual(r['hypothetical_target_reached_on'],day(60))
 def test_exact_duplicate_does_not_increment(self):
  b=fixture();b['records'].append(copy.deepcopy(b['records'][0]));self.assertEqual(self.runwindow(b)['hypothetical_qualifying_days'],61)
 def test_conflict_drops_day_without_advancing_anchor(self):
  b=fixture(3,invalid=(1,));b['records'][1]['data_status']='PASS';conflict=copy.deepcopy(b['records'][1]);conflict['record_id']='conflict';conflict['closing_state_sha256']=H('bad');b['records'].append(conflict);r=self.runwindow(b,2);self.assertEqual(r['hypothetical_qualifying_days'],2);self.assertIn('CONFLICTING_DAY_RECORDS',r['daily_assessments'][1]['reasons'])
 def test_missing_recovery_and_state_anchor_rejected(self):
  for field,value in [('recovery_evidence_sha256',None),('opening_state_sha256',H('wrong'))]:
   b=fixture(3,invalid=(1,));b['records'][2][field]=value;self.assertEqual(self.runwindow(b,2)['hypothetical_qualifying_days'],1)
 def test_missing_calendar_fails_closed(self):
  b=fixture();b['calendar']['sessions'].pop(4);r=self.runwindow(b);self.assertFalse(r['contract_checks_passed']);self.assertEqual(r['hypothetical_qualifying_days'],0)
 def test_backfill_excluded_and_needs_recovery(self):
  b=fixture(3,invalid=(1,));b['records'][1]['data_status']='PASS';b['records'][1]['mode']='BACKFILL';r=self.runwindow(b,2);self.assertEqual(r['hypothetical_qualifying_days'],2);self.assertIn('BACKFILL_OR_NON_FORWARD',r['daily_assessments'][1]['reasons'])
 def test_future_record_cannot_change_historical_count(self):
  b=fixture(1);before=self.runwindow(b,0);future=copy.deepcopy(b['records'][0]);future.update(record_id='future',recorded_at=t(1,15),received_at=t(1,15),closing_state_sha256=H('future'));b['records'].append(future);after=self.runwindow(b,0);self.assertEqual(after['hypothetical_qualifying_days'],before['hypothetical_qualifying_days'])
 def test_future_closed_calendar_cannot_mask_gap(self):
  b=fixture(3,invalid=(1,));b['calendar']['sessions'][1].update(is_open=False,available_at=t(3));b['records'].pop(1);b['records'][1]['recovery_evidence_sha256']=None;r=self.runwindow(b,2)
  self.assertTrue(not r['contract_checks_passed'] or any('CALENDAR' in reason for d in r['daily_assessments'] for reason in d['reasons']))
 def test_future_finalization_not_counted(self):
  b=fixture(1);b['records'][0]['finalized_at']=t(1);self.assertEqual(self.runwindow(b,0)['hypothetical_qualifying_days'],0)
 def test_asof_utc_equivalence(self):
  b=fixture(1);self.assertEqual(m.assess_observation_window(b,as_of=t(0,18)),m.assess_observation_window(b,as_of=day(0)+'T10:00:00+00:00'))
if __name__=='__main__':unittest.main(verbosity=2)
