"""Synthetic local prediction API: ISO text ordering is not actual time ordering."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
import json
import pytest

from apps.api import models
from apps.api.data import demo_payload
from test_models import post,train_model


def test_actual_prediction_and_persisted_lineage_use_latest_instant(client,app,tmp_path):
    data=demo_payload().model_dump(mode='json')
    days=sorted({r['date'] for r in data['rows']});last,prior=days[-1],days[-2]
    symbol='SH.600000';latest=datetime.fromisoformat(last+'T15:30:00+08:00')
    # Same valid publication time, represented in UTC-12 on the previous date.
    latest_text=latest.astimezone(timezone(timedelta(hours=-12))).isoformat()
    earlier_text=prior+'T23:00:00+08:00'
    assert latest_text<earlier_text and latest>datetime.fromisoformat(earlier_text)
    for row in data['rows']:
        if row['symbol']==symbol and row['date']==last:row['available_at']=latest_text
        elif row['symbol']==symbol and row['date']==prior:row['available_at']=earlier_text
    imported=post(client,'/datasets/import',data)
    assert imported.status_code==201,imported.text
    dataset=imported.json()['id']
    trained=train_model(client,app,{'dataset_id':dataset,'lookback':2})
    assert trained.status_code==200 and trained.json()['status']=='COMPLETED',trained.text
    endpoint='/model-experiments/'+trained.json()['id']+'/predict'
    early=post(client,endpoint,{'dataset_id':dataset,'as_of':(latest-timedelta(seconds=1)).isoformat()})
    assert early.status_code==200,early.text
    assert symbol not in {r['symbol'] for r in early.json()['rows']}
    response=post(client,endpoint,{'dataset_id':dataset,'as_of':latest.isoformat()})
    assert response.status_code==200,response.text
    batch=response.json();identifier=batch['batch_id']
    reread=client.get('/api/v1/predictions/'+identifier)
    lineage_response=client.get('/api/v1/predictions/'+identifier+'/lineage')
    assert reread.status_code==lineage_response.status_code==200
    output=next(r for r in batch['rows'] if r['symbol']==symbol)
    feature=next(r for r in lineage_response.json()['lineage']['features'] if r['symbol']==symbol)
    (tmp_path/'time-proof.json').write_text(json.dumps({'synthetic':True,'latest_actual':latest.isoformat(),
        'early_response_symbols':[r['symbol'] for r in early.json()['rows']],
        'row':output,'feature':feature,'decision_time':batch['decision_time'],
        'trading_authorized':batch['trading_authorized']},ensure_ascii=False,indent=2))
    assert batch['trading_authorized'] is False and batch['allowed_modes']==['research']
    assert datetime.fromisoformat(output['feature_available_at'])==latest
    assert datetime.fromisoformat(feature['feature_available_at'])==latest
    assert output['feature_available_at']==next(r for r in reread.json()['rows'] if r['symbol']==symbol)['feature_available_at']


@pytest.mark.parametrize('first_available,first_fill',[
    ('2025-01-02T17:59:59+08:00','2025-01-03'),
    ('2025-01-02T10:00:00+00:00','2025-01-03'), # Exactly18:00 Shanghai.
    ('2025-01-02T10:00:01+00:00','2025-01-06'),
])
def test_rule_cutoff_is_an_instant_and_execution_is_next_session(first_available,first_fill):
    from test_independent_history_trust import rows,cfg,DAYS
    from apps.api.quant import simulate
    bars=rows(3);bars[0]['available_at']=first_available
    result=simulate(bars,cfg(holding_days=252),False,DAYS[:3])
    assert len(result['trades'])==1
    trade=result['trades'][0]
    assert trade['date']==first_fill
    assert trade['decision_date']<trade['date']
    assert trade['quantity']==1000 and trade['price']=='10.00' and trade['cash_after']=='0.00'
    assert result['metrics']['final_equity']=='10000.00'
    # A later correction cannot travel back into either the signal or marked curve.
    late={**bars[0],'revision':2,'available_at':'2025-01-07T10:00:00+00:00',
          'close':'19','high':'19'}
    assert simulate(bars+[late],cfg(holding_days=252),False,DAYS[:3])==result
