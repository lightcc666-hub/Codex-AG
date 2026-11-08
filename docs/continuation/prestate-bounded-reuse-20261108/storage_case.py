"""Test-only independent CAS variant, without the input-registry layer."""
import importlib.util
from pathlib import Path
import storage

HERE = Path(__file__).resolve().parent
path = HERE.parent / 'cas-result-store-20261108/store.py'
spec = importlib.util.spec_from_file_location('private_reuse_store_tests', path)
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)
s.CONTRACT = 'ISOLATED_REUSE_STORE_TEST_ONLY'
s.commit = lambda c, manifest, frames, binding, mode, **kw: storage.commit(s, c, manifest, frames, binding, mode, **kw)
