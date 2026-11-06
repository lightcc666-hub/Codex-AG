import sys,asyncio,builtins
from types import SimpleNamespace
from contextlib import asynccontextmanager
sys.path.insert(0,'/workspace/Codex-AG-action-pit')
import pytest
from apps.api import guarded_workbench as guard
from apps.api.workbench_writer import RuntimeWriter,WriterUnavailable
@pytest.fixture
def fake(tmp_path,monkeypatch):
 monkeypatch.setenv('ASHARE_VAR_DIR',str(tmp_path/'runtime'))
 @asynccontextmanager
 async def life(app):yield
 app=SimpleNamespace(router=SimpleNamespace(lifespan_context=life),state=SimpleNamespace())
 original=builtins.__import__
 def importing(name,*args,**kwargs):
  if name=='main':return SimpleNamespace(app=app)
  return original(name,*args,**kwargs)
 monkeypatch.setattr(builtins,'__import__',importing)
 assert 'apps.api.main' not in sys.modules
 return app,tmp_path/'runtime'

def test_completed_app_cannot_reenter_without_ownership(fake):
 original,path=fake;app=guard.create_app()
 async def go():
  async with app.router.lifespan_context(app):pass
  contender=RuntimeWriter(path)
  try:
   with pytest.raises((WriterUnavailable,RuntimeError)):
    async with app.router.lifespan_context(app):pass
  finally:contender.close()
 asyncio.run(go())

def test_startup_exception_releases_kernel_lock(fake):
 app,path=fake
 @asynccontextmanager
 async def broken(a):
  raise RuntimeError('synthetic startup error')
  yield
 app.router.lifespan_context=broken
 wrapped=guard.create_app()
 async def go():
  with pytest.raises(RuntimeError):
   async with wrapped.router.lifespan_context(wrapped):pass
 asyncio.run(go());w=RuntimeWriter(path);w.close()

def test_overlapping_lifespan_rejected_without_unlocking_original(fake):
 app,path=fake;app=guard.create_app()
 async def go():
  async with app.router.lifespan_context(app):
   with pytest.raises(WriterUnavailable):
    async with app.router.lifespan_context(app):pass
   with pytest.raises(OSError):RuntimeWriter(path)
 asyncio.run(go());w=RuntimeWriter(path);w.close()
