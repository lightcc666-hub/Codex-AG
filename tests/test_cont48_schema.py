"""Registered migration preserves old facts; fail closed on incomplete v2."""
import sqlite3
import pytest
from apps.api import research_simulation_schema as schema
from scripts import application_releases as controller
from test_cont47_migration import old_database, facts, MIGRATION as OLD_MIGRATION


def migration(version):
    return {'registered_id':'research-simulation-bindings-v1','database':'ledger_shadow.sqlite',
            'from_version':version,'to_version':2,'reversible':True}


@pytest.mark.parametrize('version',[0,1])
def test_registered_binding_migration_preserves_legacy_facts(tmp_path,version):
    path=old_database(tmp_path)
    if version:controller._migration({'manifest':{'migrations':[OLD_MIGRATION]}},tmp_path,{})
    before=facts(path)
    controller._migration({'manifest':{'migrations':[migration(version)]}},tmp_path,{})
    assert facts(path)==before
    with sqlite3.connect(path) as c:
        assert c.execute('PRAGMA user_version').fetchone()==(2,)
        schema.validate_schema(c)
        assert c.execute('PRAGMA foreign_key_check').fetchall()==[]
    controller._migration({'manifest':{'migrations':[migration(version)]}},tmp_path,{})
    assert facts(path)==before


def test_binding_migration_failure_retains_prior_schema_and_facts(tmp_path,monkeypatch):
    path=old_database(tmp_path);before=facts(path)
    original=schema.apply_schema
    def fail(c):
        original(c)
        raise RuntimeError('injected binding migration failure')
    monkeypatch.setattr(schema,'apply_schema',fail)
    with pytest.raises(RuntimeError,match='injected'):
        controller._migration({'manifest':{'migrations':[migration(0)]}},tmp_path,{})
    assert facts(path)==before
    with sqlite3.connect(path) as c:
        assert c.execute('PRAGMA user_version').fetchone()==(0,)
        assert not c.execute("SELECT name FROM sqlite_master WHERE name LIKE 'research_simulation_%'").fetchall()


def test_old_and_new_portfolio_component_resolution_are_separate():
    from apps.api.research_strategy_governance import _components
    source={'family':'PORTFOLIO','content':{}}
    old=_components(source)
    assert old['exit']=={'status':'UNKNOWN','value':None}
    new=_components(source,resolution_version=2)
    assert new['exit']['status']=='RESOLVED'
    assert new['exit']['value']['candidate_policy']=='NONE'
    assert _components(source)==old
    # CONT54 explicitly adds v3; this portfolio has no FeatureSet override.
    latest=_components(source,resolution_version=3)
    assert latest==new
    assert _components(source)==old
    assert _components(source,resolution_version=2)==new
    with pytest.raises(ValueError):_components(source,resolution_version=4)
