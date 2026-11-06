import pytest
from apps.api.windows_primitives import _diagnostic_sample, read_clock_diagnostic, lock_file_descriptor, WindowsPrimitiveUnavailable
from apps.api.queue_clock import _validate_sample,ClockFault
import sys


def test_candidate_cannot_be_accepted_as_queue_sample():
    ticks=iter([100,102]);sample=_diagnostic_sample(lambda:next(ticks),lambda:1000000000)
    assert sample['mono_ns']==101000000 and not sample['queue_usable']
    with pytest.raises(ClockFault):_validate_sample(sample)


@pytest.mark.parametrize('ticks',[[101,100],[100,1101],[-1,1],[True,2]])
def test_clock_anomalies_fail_closed(ticks):
    values=iter(ticks)
    with pytest.raises(WindowsPrimitiveUnavailable):_diagnostic_sample(lambda:next(values),lambda:1)


@pytest.mark.skipif(sys.platform=='win32',reason='Non-Windows rejection check only')
def test_no_native_fallback_on_linux():
    with pytest.raises(WindowsPrimitiveUnavailable):read_clock_diagnostic()
    with pytest.raises(WindowsPrimitiveUnavailable):lock_file_descriptor(-1)
