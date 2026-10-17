"""Cross-process admission is independent of the accounting implementation."""
import multiprocessing
import os
from pathlib import Path

import pytest
from fastapi import HTTPException
from apps.api.core import account_coordinator, database


def _try_lock(path, output):
    try:
        with account_coordinator(path, timeout=0.15):
            output.put('ACQUIRED')
    except HTTPException as exc:
        output.put(exc.detail['code'])


def _hold_lock(path, ready):
    with account_coordinator(path):
        ready.set()
        # Parent terminates the holder, exercising OS lock release on crash.
        multiprocessing.Event().wait(20)


@pytest.mark.skipif(os.name != 'posix', reason='Linux process evidence; Windows needs native validation')
def test_account_lock_reentrant_but_excludes_another_process(tmp_path):
    ctx = multiprocessing.get_context('spawn')
    output = ctx.Queue()
    with account_coordinator(tmp_path), account_coordinator(tmp_path):
        child = ctx.Process(target=_try_lock, args=(str(tmp_path), output))
        child.start()
        try:
            assert output.get(timeout=10) == 'ACCOUNT_COORDINATOR_BUSY'
            child.join(timeout=10)
            assert child.exitcode == 0
        finally:
            if child.is_alive():
                child.terminate(); child.join(timeout=5)
    child = ctx.Process(target=_try_lock, args=(str(tmp_path), output))
    child.start()
    try:
        assert output.get(timeout=10) == 'ACQUIRED'
        child.join(timeout=10)
        assert child.exitcode == 0
    finally:
        if child.is_alive():
            child.terminate(); child.join(timeout=5)
    output.close()


@pytest.mark.skipif(os.name != 'posix', reason='Linux process evidence; Windows needs native validation')
def test_account_lock_released_after_holder_crash(tmp_path):
    ctx = multiprocessing.get_context('spawn')
    ready = ctx.Event()
    child = ctx.Process(target=_hold_lock, args=(str(tmp_path), ready))
    child.start()
    try:
        assert ready.wait(timeout=10)
        child.terminate(); child.join(timeout=10)
        assert child.exitcode is not None
        with account_coordinator(tmp_path, timeout=0.2):
            pass
    finally:
        if child.is_alive():
            child.kill(); child.join(timeout=5)


def test_account_lock_rejects_symlink_without_touching_target(tmp_path):
    target = tmp_path / 'protected'
    target.write_bytes(b'keep')
    (tmp_path / '.account-write.lock').symlink_to(target)
    with pytest.raises(HTTPException) as exc:
        with account_coordinator(tmp_path):
            pytest.fail('symlink admitted')
    assert exc.value.detail['code'] == 'ACCOUNT_LOCK_INVALID'
    assert target.read_bytes() == b'keep'


def test_account_lock_rejects_database_first_order(tmp_path):
    with database(tmp_path):
        with pytest.raises(HTTPException) as exc:
            with account_coordinator(tmp_path):
                pytest.fail('inverted lock order admitted')
        assert exc.value.detail['code'] == 'ACCOUNT_LOCK_ORDER_INVALID'
    with account_coordinator(tmp_path), database(tmp_path), account_coordinator(tmp_path):
        pass
