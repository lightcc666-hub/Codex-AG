"""A missing future loser can leave apparently perfect observed-label error."""
import math
from datetime import date,timedelta
from apps.api import models


def fixture():
    dates=[(date(2024,1,1)+timedelta(days=i)).isoformat() for i in range(20)]
    samples=[{'symbol':symbol,'date':dates[2],'date_index':2,'x':[0.]} for symbol in ['survivor','missing_loser']]
    observed={(symbol,dates[i]):{'open':str(price),'available_at':dates[i]+'T15:05:00+08:00'}
        for symbol in ['survivor','missing_loser'] for i,price in [(3,100),(4,1 if symbol=='missing_loser' else 100)]}
    config=models.ModelExperiment(dataset_id='ds_'+'a'*24,factors=['momentum'],lookback=2,horizon=1)
    return dates,samples,observed,config


def test_hidden_future_loss_is_disclosed_not_fabricated():
    dates,samples,observed,config=fixture()
    full,_=models.labelled_splits(samples,dates,observed,config)
    zero={'mean':[0.],'scale':[1.],'coefficients':[0.],'intercept':0.}
    assert math.isclose(models.metrics(full['train'],zero)['mse'],math.log(.01)**2/2)
    observed.pop(('missing_loser',dates[4]))
    partial,protocol=models.labelled_splits(samples,dates,observed,config)
    assert models.metrics(partial['train'],zero)['mse']==0
    coverage=protocol['label_coverage']['partitions']['train']
    assert coverage['feature_ready_candidates']==2 and coverage['labelled']==1
    assert coverage['unavailable_labels']==1 and coverage['boundary_purged']==0
    assert coverage['reason_counts']=={'LABEL_ENTRY_OR_FINAL_MISSING':1}
    assert coverage['label_coverage_ratio']==.5
    assert protocol['label_coverage']['metric_scope']=='OBSERVED_LABELS_ONLY'
    assert protocol['label_coverage']['universe_completeness']=='UNVERIFIED'
    assert partial['train'][0]['symbol']=='survivor'  # Unknown return is not invented.


def test_boundary_purge_and_embargo_not_counted_as_missing_market_data():
    dates,samples,observed,config=fixture()
    samples += [{'symbol':'boundary','date':dates[11],'date_index':11,'x':[0.]},
                {'symbol':'embargo','date':dates[12],'date_index':12,'x':[0.]}]
    audit=[]
    _,protocol=models.labelled_splits(samples,dates,observed,config,audit=audit)
    coverage=protocol['label_coverage']
    assert coverage['outside_partition_candidates']==1
    train=coverage['partitions']['train']
    assert train['feature_ready_candidates']==3 and train['labelled']==2
    assert train['boundary_purged']==1 and train['unavailable_labels']==0
    assert train['label_coverage_ratio']==1
    assert len(audit)==3


def test_normal_training_publishes_missing_label_coverage_without_protocol(client,app):
    from tests.test_models import train_model,post
    from apps.api.data import demo_payload
    body=demo_payload().model_dump(mode='json')
    days=sorted({r['date'] for r in body['rows']})
    symbol=body['rows'][0]['symbol']
    # One actual future row absent; other symbols retain the same calendar axis.
    missing=days[int(len(days)*.85)]
    body['rows']=[r for r in body['rows'] if (r['symbol'],r['date'])!=(symbol,missing)]
    imported=post(client,'/datasets/import',body)
    assert imported.status_code==201,imported.text
    response=train_model(client,app,{'dataset_id':imported.json()['id'],'factors':['momentum'],'lookback':2,'horizon':1})
    assert response.status_code==200,response.text
    report=response.json()
    assert report['status']=='COMPLETED',report
    assert not report.get('prediction_protocol')
    coverage=report['split_protocol']['label_coverage']['partitions']
    assert coverage['test']['unavailable_labels']>0
    for name,v in coverage.items():
        assert v['feature_ready_candidates']==v['labelled']+v['boundary_purged']+v['unavailable_labels']
        assert report['split_protocol']['partitions'][name]['count']==v['labelled']
    assert report['holdout']['assessment']=='EXPLORATORY'
