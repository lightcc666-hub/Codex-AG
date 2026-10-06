"""Isolated proof: another subsystem's clock read must not consume candidate time."""
from types import SimpleNamespace
import time
import pytest
from tests.test_research_batches import batch_client,create_batch,run
from apps.api import research_batches as batches,quant

@pytest.mark.parametrize('module_local',[False,True],ids=['old-global-patch','module-local-proxy'])
def test_unrelated_subsystem_clock_read(batch_client,monkeypatch,module_local):
    batch,_,_=create_batch(batch_client);job=run(batch_client,batch)
    original_clock=time.monotonic
    assert batches.time is time
    moments=iter([0,31,32,33,34,35,36])
    fake=lambda:next(moments)
    original_simulate=quant.simulate
    def instrumented_simulate(*args,**kwargs):
        # A harmless timing read by the baseline subsystem consumes the old
        # global fake but must leave the candidate-boundary sequence alone.
        time.monotonic()
        return original_simulate(*args,**kwargs)
    monkeypatch.setattr(quant,'simulate',instrumented_simulate)
    if module_local:
        monkeypatch.setattr(batches,'time',SimpleNamespace(monotonic=fake))
        assert time.monotonic is original_clock
        result=batches.execute_batch(job['payload'],batch_client.app.state.var_dir)
        assert result['counts']['BUDGET_EXHAUSTED']==6
        assert result['budget']['actual_attempts']==0
        assert len(result['candidates'])==6
    else:
        monkeypatch.setattr(batches.time,'monotonic',fake)
        assert time.monotonic is fake
        with pytest.raises(StopIteration):
            batches.execute_batch(job['payload'],batch_client.app.state.var_dir)
