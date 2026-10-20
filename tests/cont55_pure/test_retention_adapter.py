"""Tiny isolated catalogue tests; all synthetic fixtures retained, no app lifecycle."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from apps.api.retention_adapter import read_preview, router, _hash_asset, Unavailable
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

def fixture_base():
    configured=os.environ.get('CONT55_ADAPTER_FIXTURE_ROOT')
    base=Path(configured) if configured else Path('/workspace/cont55-lite-fixtures')
    if configured and base != Path('/workspace/cont55-runs/candidate-1/backend/adapter-fixtures'):
        raise ValueError('Final adapter fixture root differs from approved path')
    if any(p.is_symlink() for p in (base,*base.parents)):
        raise ValueError('Fixture root cannot cross symbolic links')
    base.mkdir(parents=True,exist_ok=True)
    return base

class AdapterTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.root=Path(tempfile.mkdtemp(prefix=self._testMethodName+'-',dir=fixture_base()))
        (self.root/'research_library').mkdir()
        self.content=b'synthetic source';self.sha=hashlib.sha256(self.content).hexdigest()
        (self.root/'research_library/source.txt').write_bytes(self.content)
        self.v=dict(id='v1',item_id='item1',sha256=self.sha,path='research_library/source.txt',license='CC-BY',license_verified=False,rights={'download':'ALLOW'})
        self.e=dict(id='e1',item_id='item1',version_id='v1',source_sha256=self.sha)
        with sqlite3.connect(self.root/'research_catalog.sqlite') as c:
            c.executescript('CREATE TABLE research_item(id TEXT PRIMARY KEY); CREATE TABLE research_version(id TEXT PRIMARY KEY,item_id TEXT,data TEXT); CREATE TABLE evidence(id TEXT PRIMARY KEY,item_id TEXT,version_id TEXT,data TEXT);')
            c.execute('INSERT INTO research_item VALUES(?)',('item1',));c.execute('INSERT INTO research_version VALUES(?,?,?)',('v1','item1',json.dumps(self.v)));c.execute('INSERT INTO evidence VALUES(?,?,?,?)',('e1','item1','v1',json.dumps(self.e)))
    def update(self,table,value):
        with sqlite3.connect(self.root/'research_catalog.sqlite') as c:c.execute(f'UPDATE {table} SET data=?',(json.dumps(value),))
    def read(self):return read_preview(self.root,'item1','v1')
    def test_actual_record_reference_and_unknown_license(self):
        r=self.read();self.assertEqual(r['referencing_objects'],['e1']);self.assertEqual(r['status'],'PROTECTED');self.assertEqual(r['completeness'],'INCOMPLETE');self.assertIn('UNKNOWN_LICENSE',r['unknowns']);self.assertIn('UNKNOWN_POLICY',r['unknowns']);self.assertNotIn('UNIQUE_EVIDENCE',r['reasons']);self.assertFalse(r['delete_authorized'])
    def test_bytewise_readonly_and_no_sidecars(self):
        def inventory():return {str(p.relative_to(self.root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in self.root.rglob('*') if p.is_file()}
        before=inventory();self.read();self.assertEqual(before,inventory())
    def test_source_tampering(self):
        (self.root/'research_library/source.txt').write_bytes(b'tampered');self.assertIn('SOURCE_DIGEST_MISMATCH',self.read()['adapter_unknowns'])
    def test_paths_symlinks_and_fifo(self):
        for path in ['../outside','/etc/passwd','research_library/../source.txt','research_library//source.txt']:
            with self.subTest(path=path):self.v['path']=path;self.update('research_version',self.v);self.assertIn('SOURCE_PATH_UNSAFE',self.read()['adapter_unknowns'])
        (self.root/'research_library/link').symlink_to(self.root/'research_library/source.txt');self.v['path']='research_library/link';self.update('research_version',self.v);self.assertIn('SOURCE_UNAVAILABLE_OR_UNSAFE',self.read()['adapter_unknowns'])
        os.mkfifo(self.root/'research_library/fifo');self.v['path']='research_library/fifo';self.update('research_version',self.v);self.assertIn('SOURCE_LIMIT_OR_TYPE',self.read()['adapter_unknowns'])
    def test_parent_symlink(self):
        (self.root/'research_library/alias').symlink_to(self.root/'research_library',target_is_directory=True);self.v['path']='research_library/alias/source.txt';self.update('research_version',self.v);self.assertIn('SOURCE_UNAVAILABLE_OR_UNSAFE',self.read()['adapter_unknowns'])
    def test_cross_item_target(self):
        self.assertEqual(read_preview(self.root,'other','v1')['status'],'INCOMPLETE')
    def test_cross_item_evidence(self):
        with sqlite3.connect(self.root/'research_catalog.sqlite') as c:c.execute("UPDATE evidence SET item_id='other'")
        self.e['item_id']='other';self.update('evidence',self.e);self.assertEqual(self.read()['status'],'INCOMPLETE')
    def test_payload_column_binding(self):
        self.e['version_id']='other';self.update('evidence',self.e);self.assertEqual(self.read()['status'],'INCOMPLETE')
    def test_evidence_digest_mismatch_protects(self):
        self.e['source_sha256']='0'*64;self.update('evidence',self.e);r=self.read();self.assertIn('EVIDENCE_SOURCE_DIGEST_MISMATCH',r['adapter_unknowns']);self.assertIn('REFERENCED',r['reasons'])
    def test_license_deny_and_unverified_allow(self):
        self.v['rights']['download']='DENY';self.update('research_version',self.v);self.assertIn('LICENSE_RESTRICTED',self.read()['reasons'])
        self.v.update(license_verified=True,rights={'download':'ALLOW'});self.update('research_version',self.v);self.assertIn('UNKNOWN_LICENSE',self.read()['unknowns'])
    def test_active_wal_rejected_without_open(self):
        (self.root/'research_catalog.sqlite-wal').write_bytes(b'pending');r=self.read();self.assertEqual(r['status'],'INCOMPLETE');self.assertEqual((self.root/'research_catalog.sqlite-wal').read_bytes(),b'pending')
    def test_catalog_symlink_rejected(self):
        other=self.root/'other';other.mkdir();(other/'research_catalog.sqlite').symlink_to(self.root/'research_catalog.sqlite');self.assertEqual(read_preview(other,'item1','v1')['status'],'INCOMPLETE')
    def test_missing_catalog_not_created(self):
        absent=self.root/'absent';self.assertEqual(read_preview(absent,'item1','v1')['status'],'INCOMPLETE');self.assertFalse(absent.exists())
    def test_row_limit(self):
        self.v['padding']='x'*(1024*1024);self.update('research_version',self.v);self.assertEqual(self.read()['status'],'INCOMPLETE')
    def test_missing_table(self):
        with sqlite3.connect(self.root/'research_catalog.sqlite') as c:c.execute('DROP TABLE evidence')
        self.assertEqual(self.read()['status'],'INCOMPLETE')
    def test_truncated_references(self):
        with sqlite3.connect(self.root/'research_catalog.sqlite') as c:
            for i in range(500):
                e={**self.e,'id':'e'+str(i+2)};c.execute('INSERT INTO evidence VALUES(?,?,?,?)',(e['id'],'item1','v1',json.dumps(e)))
        r=self.read();self.assertIn('TRUNCATED',r['unknowns']);self.assertLessEqual(len(r['referencing_objects']),499)
    def test_aggregate_budget_stops_early(self):
        with sqlite3.connect(self.root/'research_catalog.sqlite') as c:
            for i in range(8):
                e={**self.e,'id':'large'+str(i),'padding':'x'*700};c.execute('INSERT INTO evidence VALUES(?,?,?,?)',(e['id'],'item1','v1',json.dumps(e)))
        from apps.api import retention_adapter as adapter
        original=adapter._decode;count=[0]
        def counted(*args):
            count[0]+=1
            return original(*args)
        with patch.object(adapter,'MAX_TOTAL',2200),patch.object(adapter,'_decode',side_effect=counted):
            self.assertEqual(self.read()['status'],'INCOMPLETE')
        self.assertLess(count[0],10)
    def test_views_are_not_trusted_catalog_tables(self):
        with sqlite3.connect(self.root/'research_catalog.sqlite') as c:
            c.execute('DROP TABLE evidence');c.execute("CREATE VIEW evidence AS SELECT 'e1' id,'item1' item_id,'v1' version_id,randomblob(10000000) data")
        self.assertEqual(self.read()['status'],'INCOMPLETE')
    def test_changed_snapshot(self):
        original=os.stat
        def changed(path,*a,**k):
            value=original(path,*a,**k)
            if str(path).endswith('research_catalog.sqlite'):
                from types import SimpleNamespace
                return SimpleNamespace(st_dev=value.st_dev,st_ino=value.st_ino,st_size=value.st_size,st_mtime_ns=value.st_mtime_ns+1,st_ctime_ns=value.st_ctime_ns)
            return value
        with patch('apps.api.retention_adapter.os.stat',side_effect=changed):self.assertIn('CONCURRENT_CHANGE',self.read()['unknowns'])
    def test_minimal_http_read_guard_and_client_input_rejection(self):
        app=FastAPI();app.state.var_dir=self.root;app.include_router(router,prefix='/api/v1')
        @app.middleware('http')
        async def test_actor(request:Request,call_next):
            request.state.actor=request.headers.get('test-role');return await call_next(request)
        with TestClient(app) as client:
            url='/api/v1/research-items/item1/versions/v1/retention-preview'
            for role in ['owner','researcher','viewer']:self.assertEqual(client.get(url,headers={'test-role':role}).status_code,200)
            for role in ['library_worker','research_worker','evaluator','unknown']:self.assertEqual(client.get(url,headers={'test-role':role}).status_code,403)
            self.assertEqual(client.get(url).status_code,403)
            self.assertEqual(client.get(url+'?expected_sha256=fake',headers={'test-role':'viewer'}).status_code,422)
            self.assertEqual(client.request('GET',url,content='{}',headers={'test-role':'viewer'}).status_code,422)
            self.assertEqual(client.post(url,headers={'test-role':'owner'}).status_code,405)

if __name__=='__main__':unittest.main(verbosity=2)
