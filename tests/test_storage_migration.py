"""Recoverable backups are a prerequisite for explicit legacy adoption."""
import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
import pytest
from apps.api.core import database
from apps.api.platform import create_backup, restore_backup, verify_migration_backup


def test_backup_holds_both_domain_snapshots_until_asset_copy_finishes(app, tmp_path, monkeypatch):
    root=app.state.var_dir
    for name in ('business.sqlite','research_catalog.sqlite'):
        with database(root,name) as c:
            c.execute('CREATE TABLE backup_epoch(value INTEGER)')
            c.execute('INSERT INTO backup_epoch VALUES(1)')
    (root/'artifact_objects').mkdir(exist_ok=True)
    (root/'artifact_objects'/'immutable.txt').write_text('retained')
    from apps.api import platform
    original=platform.shutil.copytree
    copying=threading.Event();release=threading.Event();writer_started=threading.Event();writer_done=threading.Event()
    def held_copy(src,dest,*args,**kwargs):
        copying.set()
        assert release.wait(5)
        return original(src,dest,*args,**kwargs)
    monkeypatch.setattr(platform.shutil,'copytree',held_copy)
    def writer():
        writer_started.set()
        with database(root) as c:
            c.execute('UPDATE backup_epoch SET value=2')
            with database(root,'research_catalog.sqlite') as d:d.execute('UPDATE backup_epoch SET value=2')
        writer_done.set()
    with ThreadPoolExecutor(2) as pool:
        future=pool.submit(create_backup,root)
        assert copying.wait(5)
        change=pool.submit(writer)
        assert writer_started.wait(5)
        try:assert not writer_done.wait(.05)
        finally:release.set()
        manifest=future.result(timeout=5);change.result(timeout=5)
    restored=tmp_path/'restored'
    restore_backup(root/'backups'/manifest['id'],restored)
    for name in ('business.sqlite','research_catalog.sqlite'):
        with sqlite3.connect(restored/name) as c:assert c.execute('SELECT value FROM backup_epoch').fetchone()[0]==1
        with database(root,name) as c:assert c.execute('SELECT value FROM backup_epoch').fetchone()[0]==2


def test_migration_backup_receipt_requires_actual_restore_and_complete_identity(app,monkeypatch):
    from apps.api import platform
    root=app.state.var_dir;manifest=create_backup(root)
    observed=[];original=platform.restore_backup
    def restore(source,target):
        result=original(source,target);observed.append(target.exists());return result
    monkeypatch.setattr(platform,'restore_backup',restore)
    receipt=verify_migration_backup(root,manifest['id'])
    assert observed==[True] and receipt['isolated_restore']=='PASS'
    source=root/'backups'/manifest['id'];path=source/'manifest.json'
    data=json.loads(path.read_text());data['files']=[r for r in data['files'] if r['path']!='research_catalog.sqlite'];path.write_text(json.dumps(data))
    with pytest.raises(ValueError):verify_migration_backup(root,manifest['id'])
    assert observed==[True]


def test_migration_backup_rejects_corrupted_database_bytes(app):
    root=app.state.var_dir;manifest=create_backup(root)
    (root/'backups'/manifest['id']/'business.sqlite').write_bytes(b'broken')
    with pytest.raises(ValueError,match='摘要'):verify_migration_backup(root,manifest['id'])


def test_explicit_offline_cli_migrates_and_rolls_back_in_fresh_process(client,tmp_path):
    import os,subprocess,sys,uuid
    from pathlib import Path
    root=client.app.state.var_dir
    headers=lambda:{'Idempotency-Key':str(uuid.uuid4())}
    item=client.post('/api/v1/research-items/imports',headers=headers(),json={'title':'CLI legacy fixture','source_url':'https://example.org/cli-legacy','license':'CC-BY-4.0'}).json()
    version=client.post('/api/v1/research-items/'+item['id']+'/versions',headers=headers(),json={'version':'v1','content':'Only 7 samples.','license':'CC-BY-4.0'}).json()
    legacy={k:v for k,v in version.items() if k not in ('publication_ref','publication_status','artifact_encoding')}
    encoded=json.dumps(legacy,ensure_ascii=False)
    with database(root,'research_catalog.sqlite') as c:c.execute('UPDATE research_version SET data=? WHERE id=?',(encoded,version['id']))
    command=[sys.executable,'scripts/migrate-artifacts.py']
    def run(*args):return subprocess.run([*command,*args,'--var-dir',str(root)],cwd=Path(__file__).resolve().parents[1],text=True,capture_output=True,timeout=20)
    result=run('migrate');assert result.returncode==0,result.stdout+result.stderr
    outcome=json.loads(result.stdout);assert outcome['completed'] and not outcome['failed']
    migrated=outcome['completed'][0]
    with database(root,'research_catalog.sqlite') as c:
        stored=json.loads(c.execute('SELECT data FROM research_version WHERE id=?',(version['id'],)).fetchone()[0])
        assert stored['artifact_encoding']=='reference-v1' and 'content' not in stored
    reverted=run('rollback','--migration-id',migrated);assert reverted.returncode==0,reverted.stdout+reverted.stderr
    with database(root,'research_catalog.sqlite') as c:
        assert c.execute('SELECT data FROM research_version WHERE id=?',(version['id'],)).fetchone()[0]==encoded
    # A managed process record is an explicit block, even if stale: no guessing
    # that a live runtime can safely be migrated from an unrelated process.
    (root/'processes.json').write_text('{}')
    blocked=run('migrate');assert blocked.returncode!=0 and '请先' in blocked.stderr
