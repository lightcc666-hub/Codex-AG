"""Known shared test helpers must not bootstrap a default application on import.

Each probe runs in a new private cwd. Its audit hook rejects all file writes and
database/network opens, so a regression cannot create a default runtime as proof.
Production main:app remains an explicit application startup entrypoint.
"""
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


def probe(tmp_path, source):
    env = {k: v for k, v in os.environ.items() if not k.startswith('ASHARE_')}
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    preamble = '''
import os, sys
from pathlib import Path
sys.path[:0] = [sys.argv[1], str(Path(sys.argv[1]) / 'tests')]
def deny_writes(event, args):
    if event == 'open':
        mode = args[1] or ''
        flags = args[2] or 0
        if any(c in mode for c in 'wax+') or flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            raise RuntimeError('IMPORT_SIDE_EFFECT:open')
    if event in ('os.mkdir', 'os.remove', 'os.rmdir', 'os.rename', 'os.chmod', 'os.truncate',
                 'sqlite3.connect', 'socket.connect', 'socket.bind', 'subprocess.Popen'):
        raise RuntimeError('IMPORT_SIDE_EFFECT:' + event)
sys.addaudithook(deny_writes)
'''
    done = subprocess.run([sys.executable, '-B', '-c', preamble + source, str(ROOT)],
                          cwd=tmp_path, env=env, text=True, capture_output=True, timeout=20)
    assert done.returncode == 0, done.stdout + done.stderr
    assert list(tmp_path.iterdir()) == []
    return done.stdout


@pytest.mark.parametrize('module', ['tests.conftest', 'test_integration', 'test_reference_data'])
def test_shared_helper_import_has_no_runtime_side_effect(tmp_path, module):
    result = probe(tmp_path, f'''
import importlib
importlib.import_module({module!r})
assert 'apps.api.main' not in sys.modules
assert 'ASHARE_VAR_DIR' not in os.environ
print('PURE_HELPER_IMPORT')
''')
    assert 'PURE_HELPER_IMPORT' in result


@pytest.mark.parametrize('fixture', ['app', 'running_system'])
def test_explicit_fixture_binds_private_runtime_before_app_factory_import(tmp_path, fixture):
    module = 'tests.conftest' if fixture == 'app' else 'test_integration'
    result = probe(tmp_path, f'''
import importlib, types
helper = importlib.import_module({module!r})
assert 'apps.api.main' not in sys.modules
target = Path.cwd() if {fixture!r} == 'app' else Path.cwd() / 'runtime'
class ExpectedFactoryCall(Exception): pass
stub = types.ModuleType('apps.api.main')
def create_app(path):
    assert Path(path) == target
    assert Path(os.environ['ASHARE_VAR_DIR']) == target
    raise ExpectedFactoryCall()
def factory_attribute(name):
    if name != 'create_app': raise AttributeError(name)
    assert Path(os.environ['ASHARE_VAR_DIR']) == target
    return create_app
stub.__getattr__ = factory_attribute
sys.modules['apps.api.main'] = stub
class Environment:
    def setenv(self, name, value): os.environ[name] = value
try:
    result = getattr(helper, {fixture!r}).__wrapped__(Path.cwd(), Environment())
    if {fixture!r} == 'running_system': next(result)
except ExpectedFactoryCall:
    print('EXPLICIT_PRIVATE_FACTORY')
else:
    raise AssertionError('fixture did not call the explicitly bound factory')
''')
    assert 'EXPLICIT_PRIVATE_FACTORY' in result
