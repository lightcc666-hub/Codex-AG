"""Source schema, cache error and migration integration; synthetic local inputs."""
import sqlite3
from types import SimpleNamespace
import pytest
from apps.api import library, library_index_health as health
from apps.api.main import create_app
from scripts.application_releases import _migration


class CacheFailure:
    def __init__(self, message):
        self.message = message
    def execute(self, sql, args=()):
        if sql.startswith('SELECT 1 FROM sqlite_master'):
            return SimpleNamespace(fetchone=lambda: None)
        raise sqlite3.OperationalError(self.message)


@pytest.mark.parametrize('message', ['database or disk is full', 'database is locked', 'database disk image is malformed', 'no such module: unrelated'])
def test_cache_write_storage_failure_is_not_silently_accepted(monkeypatch, message):
    monkeypatch.setattr(library, '_get', lambda *args: {'title':'Synthetic bibliography'})
    with pytest.raises(sqlite3.OperationalError, match=message):
        library._refresh_index(CacheFailure(message), 'item')


def test_absent_optional_cache_retains_literal_search(monkeypatch):
    monkeypatch.setattr(library, '_get', lambda *args: {'title':'合成中文书目'})
    assert library._refresh_index(CacheFailure('no such table: research_search'), 'item') is None


@pytest.mark.parametrize('prior', [0, 1])
def test_registered_catalog_migration_preserves_missing_constraint(tmp_path, prior):
    create_app(tmp_path)
    with sqlite3.connect(tmp_path/library.CATALOG) as c:
        c.execute('DROP TABLE library_index_recovery_receipts')
        c.execute('DROP INDEX library_import_decision_once')
        c.execute(f'PRAGMA user_version={prior}')
        before=list(c.execute('SELECT * FROM research_item'))
    package={'manifest':{'migrations':[{'registered_id':'library-index-recovery-v1', 'database':library.CATALOG,
                                       'from_version':prior, 'to_version':2, 'reversible':True}]}}
    _migration(package,tmp_path,{})
    _migration(package,tmp_path,{})
    with sqlite3.connect(tmp_path/library.CATALOG) as c:
        assert c.execute('PRAGMA user_version').fetchone()[0] == 2
        health.validate_schema(c)
        assert health.diagnose_connection(c)['status'] == 'MISSING'
        assert list(c.execute('SELECT * FROM research_item')) == before


def test_registered_schema_covers_full_fresh_catalog(tmp_path):
    create_app(tmp_path)
    with sqlite3.connect(tmp_path/library.CATALOG) as c:
        health.validate_catalog_schema(c)
        c.execute('DROP TABLE document_checkpoint_manifests')
        with pytest.raises(health.LibraryIndexFault):
            health.validate_catalog_schema(c)


def test_untrusted_catalog_still_allows_persistent_safety_stop(tmp_path):
    from fastapi.testclient import TestClient
    create_app(tmp_path)
    with sqlite3.connect(tmp_path/library.CATALOG) as c:
        c.execute('DROP TABLE document_checkpoint_manifests')
    app=create_app(tmp_path)
    with TestClient(app) as client:
        client.headers['Authorization']='Bearer '+app.state.tokens['owner']
        assert client.get('/api/v1/library-index-health').json()['status']=='UNTRUSTED'
        response=client.post('/api/v1/runtime-controls/stop',json={'reason':'Synthetic safety stop during catalog fault'},headers={'Idempotency-Key':'safe-stop'})
        assert response.status_code==200,response.text
        assert client.get('/api/v1/runtime-controls').json()['stopped'] is True
        assert client.get('/api/v1/research-items').status_code==503
