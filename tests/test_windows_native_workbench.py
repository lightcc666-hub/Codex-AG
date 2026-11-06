"""Native acceptance probes only; passing these alone cannot open the workbench."""
import os
from pathlib import Path
import subprocess
import sys
import time
import pytest

pytestmark=pytest.mark.skipif(sys.platform!='win32',reason='Requires actual Windows; Linux is not native evidence')


def test_native_windows_clock_is_diagnostic_only():
    from apps.api.windows_primitives import read_clock_diagnostic
    from apps.api.queue_clock import _validate_sample,ClockFault
    a=read_clock_diagnostic();b=read_clock_diagnostic()
    assert b['mono_ns']>=a['mono_ns'] and not b['queue_usable']
    with pytest.raises(ClockFault):_validate_sample(b)


def test_native_windows_lock_process_crash(tmp_path):
    from apps.api.workbench_writer import RuntimeWriter
    ready=tmp_path/'ready'
    code="import sys,time;from pathlib import Path;from apps.api.workbench_writer import RuntimeWriter;w=RuntimeWriter(sys.argv[1]);Path(sys.argv[2]).write_text('ready');time.sleep(60)"
    child=subprocess.Popen([sys.executable,'-c',code,str(tmp_path/'runtime'),str(ready)],cwd=Path(__file__).resolve().parents[1],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    try:
        deadline=time.monotonic()+10
        while not ready.exists() and child.poll() is None and time.monotonic()<deadline:time.sleep(.05)
        assert ready.exists(),'Native lock subprocess did not become ready'
        with pytest.raises(OSError):RuntimeWriter(tmp_path/'runtime')
        child.kill();child.wait(timeout=10)
        # Windows may release a terminated process lock asynchronously; fail closed while busy.
        deadline=time.monotonic()+5
        while True:
            try:owner=RuntimeWriter(tmp_path/'runtime');break
            except OSError:
                if time.monotonic()>=deadline:raise
                time.sleep(.05)
        owner.close()
    finally:
        if child.poll() is None:child.kill();child.wait(timeout=10)
        child.stderr.close()
