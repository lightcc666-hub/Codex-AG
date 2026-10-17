"""Current-source fixture contracts do not grant legacy packages schema compatibility.

Historical SQL migration coverage remains in test_cont47_migration and
 test_cont48_schema. This test is not an archived v0 application upgrade rehearsal.
"""
import hashlib
import sqlite3

import pytest

from apps.api.main import create_app
from scripts import application_releases as controller


@pytest.mark.parametrize('legacy_version',[0,1,2,3])
@pytest.mark.parametrize('target',[False,True])
def test_legacy_ledger_contract_rejects_fresh_v4_without_mutation(tmp_path,legacy_version,target):
    runtime=tmp_path/'current-runtime'
    create_app(runtime)
    ledger=runtime/'ledger_shadow.sqlite'
    with sqlite3.connect(ledger) as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0]==4
    before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in runtime.glob('*.sqlite')}
    package={'manifest':{
        'config_contract':{'required_keys':[],'forbidden_keys':[]},
        'schema_contract':[{'database':'ledger_shadow.sqlite',
                            'version_basis':'SQLITE_PRAGMA_USER_VERSION',
                            'read_versions':[legacy_version],'write_version':legacy_version}],
        'migrations':[]}}
    with pytest.raises(controller.ReleaseError) as error:
        controller._compatibility(package,runtime,target=target)
    assert error.value.code=='SCHEMA_MISMATCH'
    assert 'ledger_shadow.sqlite' in str(error.value)
    assert {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in runtime.glob('*.sqlite')}==before
    with sqlite3.connect(ledger) as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0]==4
