"""Golden calendar effects: excluded bars cannot shorten the simulated holding clock."""
import pytest
from apps.api.data import demo_payload
from apps.api.quant import ExperimentInput,simulate

def test_whole_market_quarantine_keeps_curve_days_and_does_not_bridge_momentum_window():
    rows=[r.model_dump(mode="json") if hasattr(r,'model_dump') else r for r in demo_payload().rows]
    axis=sorted({r['date'] for r in rows})[:8]
    removed=axis[3]
    kept=[r for r in rows if r['date'] in axis and r['date']!=removed]
    config=ExperimentInput(name='calendar golden',dataset_id='fixture',lookback=2).model_dump()
    result=simulate(kept,config,session_dates=axis)
    assert [p['date'] for p in result['equity_curve']]==axis
    assert not any(t['date']==removed for t in result['trades'])
    for day in axis[3:6]:
        assert not any(p['date']==day for p in result['predictions'])
    assert any(p['date']==axis[6] for p in result['predictions'])
    assert any(x['reason']=='QUARANTINED_OR_MISSING_FEATURE_WINDOW' for x in result['blocked_events'])

def test_quarantine_axis_cannot_omit_kept_dates():
    rows=[r.model_dump(mode="json") if hasattr(r,'model_dump') else r for r in demo_payload().rows]
    axis=sorted({r['date'] for r in rows})
    config=ExperimentInput(name='calendar reject',dataset_id='fixture').model_dump()
    with pytest.raises(ValueError,match='SESSION_AXIS_INVALID'):simulate(rows,config,session_dates=axis[:-1])
