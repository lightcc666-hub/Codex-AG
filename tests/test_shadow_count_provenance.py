"""Conflicting labels cannot override the committed synthetic engine result."""
import json
from apps.api.core import database
from tests.test_shadow_runtime import prepare_shadow,daily
from tests.test_portfolio_research import ok

def test_top_level_relabel_cannot_count_synthetic_result(client,app,monkeypatch):
    f=prepare_shadow(client,app,monkeypatch)
    daily(client,f,62)
    value=daily(client,f,63).json()
    assert value['result']['synthetic'] is True
    # Explicit corruption of this new synthetic test database only.
    with database(app.state.var_dir) as c:
        row=c.execute('SELECT content FROM shadow_daily_runs WHERE id=?',(value['id'],)).fetchone()
        body=json.loads(row[0]);body.update(synthetic=False,mode='SHADOW',real_forward_verified=True,exclusion_reasons=[],actual_decision_at=f['dates'][63]+'T16:00:00+08:00')
        c.execute('UPDATE shadow_daily_runs SET content=? WHERE id=?',(json.dumps(body),value['id']))
    response=client.post('/api/v1/shadow-reviews',json={'strategy_version':f['strategy']['id']},headers={'Idempotency-Key':'corrupted-review'})
    assert response.status_code==409
    assert response.json()['error']['code']=='SHADOW_DAILY_PROVENANCE_INTEGRITY'


def test_report_cannot_override_known_synthetic_or_backfill_result():
    from tests.test_shadow_reports import records,review
    for mode in ('BACKFILL','SYNTHETIC_SHADOW','HISTORICAL_RESEARCH','SHADOW'):
        rows=records()
        for row in rows:
            row.update(synthetic=False,mode='SHADOW',real_forward_verified=True,exclusion_reasons=[])
            row['result']['mode']=mode
        assert review(rows)['content']['effective_real_observation_days']==0
