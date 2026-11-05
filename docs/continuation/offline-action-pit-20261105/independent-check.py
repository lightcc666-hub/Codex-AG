import unittest, importlib.util, copy, json, pathlib, ast
P=pathlib.Path('/workspace/Codex-AG-action-pit/apps/api/shadow_action_readiness.py')
s=importlib.util.spec_from_file_location('reviewed',P);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
H='b'*64

def bundle():
 return {'schema_version':'shadow-action-declarations-v1','source_id':'synthetic','source_event_id':'event','symbols':['SH600000'],'versions':[{'action_id':'dividend','revision':1,'previous_sha256':None,'symbol':'SH600000','source_id':'synthetic','source_event_id':'event','effective_date':'2026-10-01','available_at':'2026-10-22T15:00:00+08:00','received_at':'2026-10-22T17:00:00+08:00','status':'ANNOUNCED','terms_sha256':H,'raw_sha256':H,'availability_evidence_sha256':H,'receipt_sha256':H}]}
def append(b,**kw):
 r=copy.deepcopy(b['versions'][-1]);r.update(revision=r['revision']+1,previous_sha256=m.version_sha256(r),available_at='2026-10-23T15:00:00+08:00',received_at='2026-10-23T17:00:00+08:00');r.update(kw);b['versions'].append(r)
class Review(unittest.TestCase):
 def result(self,b,t='2026-10-22T18:00:00+08:00'):
  r=m.select_action_versions(b,decision_at=t);self.assertFalse(r['live_permission']);self.assertEqual(r['real_shadow_start'],'BLOCKED');self.assertEqual(r['effective_day_increment'],0);self.assertEqual(r['source_authority'],'UNVERIFIED_DECLARATION');return r
 def test_receipt_not_effective_or_publication_date_controls_selection(self):
  b=bundle();r=self.result(b,'2026-10-22T16:00:00+08:00');self.assertTrue(r['contract_checks_passed']);self.assertEqual(r['selected_versions'],[]);self.assertEqual(self.result(b)['selected_versions'][0]['revision'],1)
 def test_correction_preserves_historical_selection(self):
  b=bundle();old=self.result(b);append(b,terms_sha256='c'*64);after=self.result(b);self.assertEqual(after['selection_sha256'],old['selection_sha256']);self.assertEqual(after['selected_versions'],old['selected_versions']);self.assertNotEqual(after['input_sha256'],old['input_sha256']);self.assertEqual(self.result(b,'2026-10-24T00:00:00+08:00')['selected_versions'][0]['revision'],2)
 def test_cancellation_retained_as_tombstone(self):
  b=bundle();append(b,status='CANCELLED');r=self.result(b,'2026-10-24T00:00:00+08:00');self.assertEqual(r['selected_versions'][0]['status'],'CANCELLED')
 def test_untrusted_chain_attacks(self):
  for mutate in [lambda b:b['versions'].append(copy.deepcopy(b['versions'][0])),lambda b:b['versions'][0].update(revision=2),lambda b:b['versions'][0].update(previous_sha256=H),lambda b:b['versions'][0].update(revision=True),lambda b:b['versions'][0].update(received_at='2026-10-22T14:00:00+08:00'),lambda b:b.update(live_permission=True)]:
   b=bundle();mutate(b);r=self.result(b);self.assertFalse(r['contract_checks_passed']);self.assertEqual(r['selected_versions'],[]);self.assertIsNone(r['selection_sha256'])
 def test_out_of_order_and_duplicate_receipts(self):
  for ts in ['2026-10-22T17:00:00+08:00','2026-10-22T16:00:00+08:00']:
   b=bundle();append(b,available_at='2026-10-22T15:00:00+08:00',received_at=ts);self.assertFalse(self.result(b)['contract_checks_passed'])
 def test_timezones_and_boundary(self):
  b=bundle();self.assertEqual(self.result(b,'2026-10-22T09:00:00+00:00'),self.result(b,'2026-10-22T17:00:00+08:00'));self.assertTrue(self.result(b,'2026-10-22T17:00:00+08:00')['selected_versions'])
 def test_malformed_inputs_fail_closed(self):
  for b in [None,[],{},float('nan'),object()]:self.assertFalse(self.result(b)['contract_checks_passed'])
  for value in [None,0,'2026-10-22T16:00:00','garbage']:self.assertFalse(self.result(bundle(),value)['contract_checks_passed'])
 def test_purity_and_empty_coverage(self):
  b=bundle();before=copy.deepcopy(b);r=self.result(b);r['selected_versions'][0]['revision']=99;self.assertEqual(b,before)
  b['versions']=[];r=self.result(b);self.assertTrue(r['contract_checks_passed']);self.assertEqual(r['action_coverage'],'UNVERIFIED')
 def test_imports_are_standard_library_only(self):
  imports=set()
  for n in ast.walk(ast.parse(P.read_text())):
   if isinstance(n,ast.Import):imports.update(x.name.split('.')[0] for x in n.names)
   if isinstance(n,ast.ImportFrom):imports.add(n.module.split('.')[0])
  self.assertLessEqual(imports,{'__future__','hashlib','json','re','datetime','zoneinfo'})
if __name__=='__main__':unittest.main(verbosity=2)
