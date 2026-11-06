"""Actual POSIX subprocess ownership; never native Windows acceptance."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import pytest
from apps.api.workbench_writer import RuntimeWriter, WriterUnavailable

ROOT=Path(__file__).resolve().parents[1]
pytestmark=pytest.mark.skipif(sys.platform!='linux',reason='Linux process acceptance only; Windows stays closed')


def child(runtime,code):
    return subprocess.Popen([sys.executable,'-u','-c',code],cwd=ROOT,
        env=dict(os.environ,ASHARE_VAR_DIR=str(runtime),PYTHONDONTWRITEBYTECODE='1'),
        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)


def finish(p):
    if p.poll() is None:
        p.kill();p.wait(timeout=10)
    for stream in (p.stdin,p.stdout,p.stderr):stream.close()


def test_second_process_rejected_and_crash_releases_kernel_owner(tmp_path):
    code="import os,sys;from apps.api.workbench_writer import RuntimeWriter;w=RuntimeWriter(os.environ['ASHARE_VAR_DIR']);print('OWNED',flush=True);sys.stdin.read()"
    first=child(tmp_path,code)
    try:
        assert first.stdout.readline().strip()=='OWNED'
        with pytest.raises(OSError):RuntimeWriter(tmp_path)
        first.kill();first.wait(timeout=10)
        writer=RuntimeWriter(tmp_path);writer.close();writer.close()
        assert (tmp_path/'.workbench-writer.lock').exists()
    finally:finish(first)


def test_independent_runtime_and_noninherited_descriptor(tmp_path):
    first=RuntimeWriter(tmp_path/'a');second=RuntimeWriter(tmp_path/'b')
    try:assert not os.get_inheritable(first.fd)
    finally:first.close();second.close()


def test_symlink_and_hardlink_rejected(tmp_path):
    target=tmp_path/'target';target.write_text('unchanged');runtime=tmp_path/'runtime';runtime.mkdir()
    lock=runtime/'.workbench-writer.lock';lock.symlink_to(target)
    with pytest.raises(WriterUnavailable):RuntimeWriter(runtime)
    lock.unlink();os.link(target,lock)
    with pytest.raises(WriterUnavailable):RuntimeWriter(runtime)
    assert target.read_text()=='unchanged'


def test_factory_rejects_second_before_initialization_and_cleanly_releases(tmp_path):
    code="""import sys,asyncio
from apps.api.guarded_workbench import create_app
app=create_app()
async def run():
 async with app.router.lifespan_context(app):
  print('READY',flush=True)
  await asyncio.to_thread(sys.stdin.read)
asyncio.run(run())
"""
    first=child(tmp_path,code)
    try:
        assert first.stdout.readline().strip()=='READY'
        second=child(tmp_path,"from apps.api.guarded_workbench import create_app;create_app()")
        stdout,stderr=second.communicate(timeout=20)
        assert second.returncode!=0 and 'main.py' not in stderr
        first.communicate('',timeout=20);assert first.returncode==0
        writer=RuntimeWriter(tmp_path);writer.close()
    finally:finish(first)


def test_windows_gate_before_any_runtime_files(tmp_path):
    p=child(tmp_path/'absent',"import sys;sys.platform='win32';from apps.api.guarded_workbench import create_app;create_app()")
    stdout,stderr=p.communicate(timeout=10)
    assert p.returncode!=0 and 'WINDOWS_WORKBENCH_NOT_VALIDATED' in stderr
    assert not (tmp_path/'absent').exists()


def test_import_failure_releases_writer(tmp_path):
    p=child(tmp_path,"""import builtins,os
from apps.api.guarded_workbench import create_app
from apps.api.workbench_writer import RuntimeWriter
original=builtins.__import__
def fail(name,*a,**kw):
 if name=='main':raise RuntimeError('synthetic init failure')
 return original(name,*a,**kw)
builtins.__import__=fail
try:create_app()
except RuntimeError:pass
else:raise AssertionError('expected failure')
builtins.__import__=original
w=RuntimeWriter(os.environ['ASHARE_VAR_DIR']);w.close()
""")
    stdout,stderr=p.communicate(timeout=10);assert p.returncode==0,stderr


def test_app_lifespan_cannot_be_reused_without_lock(tmp_path):
    p=child(tmp_path,"""import asyncio
from apps.api.guarded_workbench import create_app
from apps.api.workbench_writer import WriterUnavailable
app=create_app()
async def run():
 async with app.router.lifespan_context(app):
  try:
   async with app.router.lifespan_context(app):raise AssertionError('overlap accepted')
  except WriterUnavailable:pass
 try:
  async with app.router.lifespan_context(app):raise AssertionError('reuse accepted')
 except WriterUnavailable:pass
asyncio.run(run())
""")
    stdout,stderr=p.communicate(timeout=20);assert p.returncode==0,stderr
