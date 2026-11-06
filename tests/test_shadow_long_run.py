"""63 invented sessions, actual API/engine; no real observation credit."""
import copy,json
from datetime import date,timedelta
from apps.api.data import DatasetImport
from apps.api.core import database,digest
from tests import test_walkforward_portfolio_research as prep
from tests.test_shadow_runtime import prepare_shadow,daily
from tests.test_portfolio_research import ok

def prepare_long_shadow(client,app,monkeypatch):
    original=prep.demo_payload
    def longer():
        raw=original().model_dump(mode='json');last=max(r['date'] for r in raw['rows'])
        template=[r for r in raw['rows'] if r['date']==last];day=date.fromisoformat(last);n=0
        while n<45:
            day+=timedelta(days=1)
            if day.weekday()>=5:continue
            for row in template:
                value=copy.deepcopy(row);value.update(date=str(day),available_at=str(day)+'T15:05:00+08:00');raw['rows'].append(value)
            n+=1
        return DatasetImport.model_validate(raw)
    monkeypatch.setattr(prep,'demo_payload',longer)
    f=prepare_shadow(client,app,monkeypatch)
    config=copy.deepcopy(f['config']);config['name']='63 explicit synthetic sessions'
    config['daily_schedule'].update(end_date=f['dates'][124],max_sessions=63)
    f['strategy']=ok(client,'/shadow-strategies',config)
    ok(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':f['data']['id']})
    return f


def test_same_strategy_crosses_sixty_with_missing_day_and_idempotence(client,app,monkeypatch):
    f=prepare_long_shadow(client,app,monkeypatch)
    prefix=None
    for index in range(62,125):
        if index==122:continue # missing 61st declared session: recovery, no invented fill
        response=daily(client,f,index);assert response.status_code==200,response.text
        value=response.json();assert value['result']['reconciliation']['status']=='EXACT'
        ledger=value['result']['canonical_ledger']
        if prefix is not None:assert ledger[:len(prefix)]==prefix
        prefix=copy.deepcopy(ledger)
        if index in (121,123,124):
            assert daily(client,f,index).json()==value
    runs=client.get('/api/v1/shadow-runs',params={'strategy_version':f['strategy']['id']}).json()['items']
    assert len(runs)==63 and len({r['business_date'] for r in runs})==63
    missed=next(r for r in runs if r['business_date']==f['dates'][122])
    assert missed['completion_state']=='RECONCILED_MISSING' and missed['decision_id'] is None
    assert not any(x['date']==f['dates'][122] for x in value['result']['canonical_fills'])
    review=ok(client,'/shadow-reviews',{'strategy_version':f['strategy']['id']})
    assert review['content']['effective_real_observation_days']==0 and not review['content']['live_permission']
    health=client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health')
    assert health.status_code==200 and health.json()['effective_forward_days']==0


def test_extended_budget_does_not_relax_default_or_real_scope():
    import pytest
    from fastapi import HTTPException
    from apps.api.portfolio_engine import _validate_session_budget
    expected={'2025-01-02'};clocks={'2025-01-02':'2025-01-02T16:00:00+08:00'}
    _validate_session_budget(120,61,{'synthetic':True},clocks,expected)
    for limit,count,ref,c in [(60,61,{'synthetic':True},clocks),(True,1,{'synthetic':True},clocks),(121,1,{'synthetic':True},clocks),(120,121,{'synthetic':True},clocks),(120,61,{'synthetic':False},clocks),(120,61,{'synthetic':True},None),(120,61,{'synthetic':True},{})]:
        with pytest.raises(HTTPException):_validate_session_budget(limit,count,ref,c,expected)
