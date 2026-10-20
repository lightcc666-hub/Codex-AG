"""Standalone stdlib tests: no application imports, fixtures, databases or backups."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('retention_preview', Path(__file__).resolve().parents[2] / 'apps/api/retention_preview.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def obj(identifier='cache1', **changes):
    return dict(id=identifier, version='v1', sha256=hashlib.sha256(identifier.encode()).hexdigest(),
                family='library', kind='cache', license='KNOWN', policy='REVIEW', unique=False,
                rebuildable=True, **changes) if not changes else {**obj(identifier), **changes}


def snapshot():
    return dict(schema=1, policy_version='retention-preview-v1', objects=[obj()], edges=[],
                scanned_families=['library'], truncated=False, stable=True)


def edge(a, b):
    return {**{side: row['id'] for side, row in [('consumer', a), ('dependency', b)]},
            **{side+'_'+key: row[key] for side, row in [('consumer', a), ('dependency', b)] for key in ['version', 'sha256']}}


def run(data, target='cache1'):
    raw=json.dumps(data, sort_keys=True).encode()
    return m.preview(raw,target,expected_sha256=hashlib.sha256(raw).hexdigest(),required_families=['library'])


class PreviewTests(unittest.TestCase):
    def test_review_is_not_authority(self):
        r=run(snapshot());self.assertEqual(r['status'],'REVIEW_ONLY');self.assertFalse(r['delete_authorized']);self.assertFalse(r['global_completeness'])
    def test_protected_cases(self):
        for field,value,reason in [('unique',True,'UNIQUE_EVIDENCE'),('kind','order','FINANCIAL_FACT'),('kind','fund','FINANCIAL_FACT'),('kind','evidence','NOT_REBUILDABLE_CACHE'),('rebuildable',False,'NOT_REBUILDABLE_CACHE'),('license','RESTRICTED','LICENSE_RESTRICTED'),('policy','RETAIN','RETENTION_POLICY')]:
            with self.subTest(field=field,value=value):
                d=snapshot();d['objects'][0][field]=value;r=run(d);self.assertEqual(r['status'],'PROTECTED');self.assertIn(reason,r['reasons'])
    def test_unknowns(self):
        for field,value,reason in [('license','UNKNOWN','UNKNOWN_LICENSE'),('policy','UNKNOWN','UNKNOWN_POLICY')]:
            d=snapshot();d['objects'][0][field]=value;self.assertIn(reason,run(d)['unknowns'])
    def test_protection_and_unknown_coexist(self):
        d=snapshot();d['objects'][0].update(unique=True,license='UNKNOWN');r=run(d)
        self.assertEqual(r['status'],'PROTECTED');self.assertEqual(r['completeness'],'INCOMPLETE');self.assertIn('UNIQUE_EVIDENCE',r['reasons'])
    def test_coverage(self):
        for field,value,reason in [('scanned_families',[],'UNSCANNED_FAMILIES'),('stable',False,'CONCURRENT_CHANGE'),('truncated',True,'TRUNCATED')]:
            d=snapshot();d[field]=value;self.assertIn(reason,run(d)['unknowns'])
    def test_transitive_reference(self):
        d=snapshot();a=obj('experiment',kind='experiment');b=obj('strategy',kind='strategy');d['objects'] += [a,b];d['edges']=[edge(a,d['objects'][0]),edge(b,a)]
        r=run(d);self.assertEqual(r['referencing_objects'],['experiment','strategy']);self.assertIn('REFERENCED',r['reasons'])
    def test_unrelated_reference_does_not_attach(self):
        d=snapshot();a=obj('a');b=obj('b');d['objects'] += [a,b];d['edges']=[edge(a,b)];self.assertEqual(run(d)['status'],'REVIEW_ONLY')
    def test_cross_object_hash_substitution(self):
        d=snapshot();a=obj('a');d['objects'].append(a);e=edge(a,d['objects'][0]);e['dependency_sha256']=a['sha256'];d['edges']=[e];r=run(d);self.assertIn('REFERENCE_BINDING_MISMATCH',r['unknowns']);self.assertIn('REFERENCED',r['reasons'])
    def test_wrong_version(self):
        d=snapshot();a=obj('a');d['objects'].append(a);e=edge(a,d['objects'][0]);e['consumer_version']='v2';d['edges']=[e];self.assertIn('REFERENCE_BINDING_MISMATCH',run(d)['unknowns'])
    def test_dangling_and_duplicate(self):
        d=snapshot();e=edge(obj('absent'),d['objects'][0]);d['edges']=[e,e];r=run(d);self.assertIn('DANGLING_REFERENCE',r['unknowns']);self.assertIn('DUPLICATE_EDGE',r['unknowns'])
    def test_cycles_terminate_and_protect(self):
        d=snapshot();a=obj('a');d['objects'].append(a);d['edges']=[edge(a,d['objects'][0]),edge(d['objects'][0],a)];self.assertEqual(run(d)['status'],'PROTECTED')
    def test_consumer_unknown_license(self):
        d=snapshot();a=obj('a',license='UNKNOWN');d['objects'].append(a);d['edges']=[edge(a,d['objects'][0])];self.assertIn('UNKNOWN_LICENSE',run(d)['unknowns'])
    def test_unknown_or_path_target(self):
        for target in ['absent','../cache1','/tmp/cache1','cache1/link','cache1\\link','cache1\x00']:
            self.assertEqual(run(snapshot(),target)['status'],'INCOMPLETE')
    def test_duplicate_objects(self):
        d=snapshot();d['objects']*=2;self.assertEqual(run(d)['status'],'INCOMPLETE')
    def test_reject_extra_path_authority_or_unknown_kind(self):
        for key,value in [('path','/tmp/data'),('delete_authorized',True),('kind','new-kind'),('unique',1),('sha256','bad'),('license',[]),('family','unscanned')]:
            d=snapshot();d['objects'][0][key]=value;self.assertEqual(run(d)['status'],'INCOMPLETE')
    def test_unknown_schema_policy(self):
        for key,value in [('schema',True),('schema',2),('policy_version','future'),('stable','true')]:
            d=snapshot();d[key]=value;self.assertEqual(run(d)['status'],'INCOMPLETE')
    def test_count_limits(self):
        d=snapshot();d['objects']=[obj('x'+str(i)) for i in range(501)];self.assertEqual(run(d)['unknowns'],['COUNT_LIMIT_OR_TYPE'])
        d=snapshot();d['edges']=[{}]*2001;self.assertEqual(run(d)['unknowns'],['COUNT_LIMIT_OR_TYPE'])
    def test_maximum_objects_and_edges(self):
        d=snapshot();d['objects'] += [obj('x'+str(i)) for i in range(499)]
        d['edges']=[edge(d['objects'][i],d['objects'][j]) for i in range(1,5) for j in range(500)]
        r=run(d);self.assertIn('input_sha256',r);self.assertLess(len(json.dumps(r).encode()),m.MAX_OUTPUT)
    def test_bad_bytes_and_duplicate_json_keys(self):
        for raw in [b'{}',b'{"schema":1,"schema":1}',b'NaN',b'\xff',b'['*2000,b'x'*(m.MAX_INPUT+1)]:
            r=m.preview(raw,'cache1',expected_sha256=hashlib.sha256(raw).hexdigest(),required_families=['library']);self.assertEqual(r['status'],'INCOMPLETE')
    def test_external_digest_rejects_tampering(self):
        raw=json.dumps(snapshot()).encode();r=m.preview(raw+b' ','cache1',expected_sha256=hashlib.sha256(raw).hexdigest(),required_families=['library']);self.assertEqual(r['unknowns'],['SNAPSHOT_INTEGRITY'])
    def test_scope_validation(self):
        raw=json.dumps(snapshot()).encode()
        for scope in [[],['library','library'],['../'],['other'],None]:
            self.assertEqual(m.preview(raw,'cache1',expected_sha256=hashlib.sha256(raw).hexdigest(),required_families=scope)['status'],'INCOMPLETE')
    def test_refresh_detects_report_or_source_change(self):
        d=snapshot();raw=json.dumps(d,sort_keys=True).encode();r=run(d)
        def current(report,data):return m.is_current(report,data,expected_sha256=hashlib.sha256(data).hexdigest(),required_families=['library'])
        self.assertTrue(current(r,raw));bad=copy.deepcopy(r);bad['delete_authorized']=True;self.assertFalse(current(bad,raw))
        d['objects'][0]['version']='v2';self.assertFalse(current(r,json.dumps(d).encode()));self.assertFalse(current({},raw))
    def test_no_filesystem_network_or_process_calls(self):
        with patch('builtins.open', side_effect=AssertionError('filesystem I/O')), patch('socket.socket', side_effect=AssertionError('network')), patch('subprocess.Popen', side_effect=AssertionError('process')):
            self.assertEqual(run(snapshot())['status'], 'REVIEW_ONLY')
    def test_all_endpoint_bindings(self):
        for side in ['consumer', 'dependency']:
            for field in ['sha256', 'version']:
                d=snapshot();a=obj('a');d['objects'].append(a);e=edge(a,d['objects'][0]);e[side+'_'+field]='wrong';d['edges']=[e]
                self.assertIn('REFERENCE_BINDING_MISMATCH',run(d)['unknowns'])
    def test_non_bytes(self):
        self.assertEqual(m.preview('text','cache1',expected_sha256='0'*64,required_families=['library'])['status'],'INCOMPLETE')
    def test_outgoing_reference_is_not_incoming(self):
        d=snapshot();a=obj('a');d['objects'].append(a);d['edges']=[edge(d['objects'][0],a)]
        self.assertEqual(run(d)['status'],'REVIEW_ONLY')
    def test_missing_consumer_keeps_known_protection(self):
        d=snapshot();d['edges']=[edge(obj('missing'),d['objects'][0])];r=run(d)
        self.assertEqual(r['status'],'PROTECTED');self.assertIn('REFERENCED',r['reasons']);self.assertEqual(r['completeness'],'INCOMPLETE')
    def test_self_consistent_client_digest_is_not_authentication(self):
        d=snapshot();d['objects'][0]['sha256']='f'*64
        # This boundary is intentional: only a future trusted adapter can reject a
        # self-consistent lie about real bytes. The pure core never grants authority.
        r=run(d);self.assertEqual(r['status'],'REVIEW_ONLY');self.assertFalse(r['delete_authorized'])
    def test_no_input_mutation_and_determinism(self):
        d=snapshot();before=copy.deepcopy(d);a=run(d);b=run(d);self.assertEqual(a,b);self.assertEqual(d,before)

if __name__=='__main__':unittest.main(verbosity=2)
