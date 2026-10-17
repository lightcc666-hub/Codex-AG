"""Independent five-session arithmetic; research diagnostics are not returns/approval."""
from copy import deepcopy
from decimal import Decimal, localcontext

from apps.api.prediction_diagnostics import evaluate_prediction_diagnostics

AXIS=['2025-01-06','2025-01-07','2025-01-08','2025-01-09','2025-01-10']
SPEC={'group_count':2,'score_direction':'HIGHER_IS_BETTER','minimum_cross_section':3,'minimum_group_size':1,
      'windows':[{'id':'all-five-fixed-before-run','start':AXIS[0],'end':AXIS[-1]}]}

def golden_rows():
    rows=[]
    for day,scores,labels in [(AXIS[0],[1,2,3],[1,2,3]),(AXIS[1],[1,2,3,4],[4,3,2,1]),
                              (AXIS[2],[1,1,2,3],[1,2,3,4]),(AXIS[3],[1,1,1],[1,2,3])]:
        for i,(score,label) in enumerate(zip(scores,labels)):
            rows.append({'sample_id':f'{day}:{i}','date':day,'symbol':str(i),'score':str(score),
                         'label':str(label),'label_end':day,'label_available_at':day+'T16:00:00+08:00','partition':'TEST'})
    rows[-1]['label_available_at']='2025-01-13T16:00:00+08:00'
    return rows

def measure(rows=None,spec=None):
    return evaluate_prediction_diagnostics(golden_rows() if rows is None else rows,SPEC if spec is None else spec,
        evaluation_cutoff='2025-01-10T17:00:00+08:00',expected_sessions=AXIS,sample_scope='TEST')

def test_five_day_unequal_cross_sections_average_tie_ranks_hand_arithmetic():
    value=measure();daily=value['daily']
    assert [Decimal(d['ic']) for d in daily[:2]]==[Decimal(1),Decimal(-1)]
    assert [Decimal(d['rank_ic']) for d in daily[:2]]==[Decimal(1),Decimal(-1)]
    # Day3 x=(1,1,2,3),y=(1,2,3,4): centered cross=3.5, ssx=2.75,ssy=5.
    # Average tie ranks=(1.5,1.5,3,4): cross=ssx=4.5, ssy=5.
    with localcontext() as context:
        context.prec=40
        pearson=Decimal('3.5')/Decimal('13.75').sqrt()
        spearman=Decimal('4.5')/Decimal('22.5').sqrt()
        assert abs(Decimal(daily[2]['ic'])-pearson)<Decimal('1e-27')
        assert abs(Decimal(daily[2]['rank_ic'])-spearman)<Decimal('1e-27')
        window=value['windows'][0]
        assert window['expected_sessions']==5 and window['available_ic_sessions']==3
        assert abs(Decimal(window['mean_daily_ic'])-pearson/3)<Decimal('1e-27')
        assert abs(Decimal(window['mean_daily_rank_ic'])-spearman/3)<Decimal('1e-27')
    assert value['summary']['unknown_ic_sessions']==2
    assert value['research_decision']=='INCONCLUSIVE' and value['live_authorized'] is False

def test_missing_and_absent_session_keep_full_registered_denominators():
    before=golden_rows();value=measure(before)
    assert before==golden_rows()
    assert value['coverage']['registered_predictions']==14
    assert value['coverage']['mature_labels']==13
    assert value['coverage']['expected_sessions']==5
    assert value['daily'][3]['missing_label_count']==1
    assert abs(Decimal(value['daily'][3]['missing_label_rate'])-Decimal(1)/3)<Decimal('1e-27')
    assert value['daily'][3]['ic'] is None and value['daily'][4]['ic'] is None
    assert value['daily'][4]['registered_predictions']==0
    assert value['groups'][3]['status']=='UNKNOWN'
    assert value['transitions'][-1]['retention_rate'] is None

def test_predeclared_direction_changes_groups_without_inventing_net_return():
    high=measure();low=measure(spec={**SPEC,'score_direction':'LOWER_IS_BETTER'})
    assert [Decimal(g['high_minus_low_label_mean']) for g in high['groups'][:3]]==[Decimal('1.5'),Decimal(-2),Decimal(2)]
    # Unequal first cross section uses floor group boundaries, so reversed grouping is explicit.
    assert [Decimal(g['high_minus_low_label_mean']) for g in low['groups'][:3]]==[Decimal('-1.5'),Decimal(2),Decimal(-2)]
    assert high['daily']==low['daily']
    assert 'PREDICTION_DIAGNOSTICS_NOT_TRADABLE_NET_RETURN' in high['limitations']

def test_frozen_window_cannot_hide_bad_or_empty_dates_from_overall_population():
    subset=deepcopy(SPEC);subset['windows']=[{'id':'favorable-description','start':AXIS[0],'end':AXIS[0]}]
    original=measure();view=measure(spec=subset)
    assert view['coverage']==original['coverage']
    assert view['daily']==original['daily']
    assert len(view['rows'])==14 and len(view['daily'])==5
    assert view['summary']['no_window_selection'] is True

def test_constant_scores_with_all_labels_mature_are_not_insufficient_samples():
    rows=golden_rows();rows[-1]['label_available_at']=AXIS[3]+'T16:00:00+08:00'
    daily=measure(rows)['daily'][3]
    assert daily['mature_labels']==3 and daily['missing_label_count']==0
    assert daily['status']=='UNKNOWN' and daily['reason']=='CONSTANT_SCORE_OR_LABEL'
    assert daily['ic'] is None and daily['rank_ic'] is None


def test_actual_model_export_five_sessions_independent_arithmetic_and_tamper(client,app):
    """Compute from published row facts, without calling the diagnostic calculator."""
    import json
    from apps.api.core import digest
    from apps.api.unified_replay import verify
    from test_models import train_model
    from test_cont51_protocol_backend import model_body,frozen_body,export
    response=train_model(client,app,frozen_body(client,'/model-experiments',model_body(client)))
    assert response.status_code==200,response.text
    result=response.json();envelope=export(client,'MODEL',result['id'])
    evaluation=envelope['bundle']['expected']['prediction_evaluation']
    assert evaluation==result['prediction_evaluation']
    diagnostic=evaluation['diagnostics'];facts=diagnostic['rows']
    checked=[]
    def correlation(x,y):
        n=Decimal(len(x));sx=sum(x);sy=sum(y)
        cross=n*sum(a*b for a,b in zip(x,y))-sx*sy
        denom=((n*sum(a*a for a in x)-sx*sx)*(n*sum(b*b for b in y)-sy*sy)).sqrt()
        return cross/denom if denom else None
    def ranks(values):
        return [Decimal(sum(other<v for other in values))+Decimal(sum(other==v for other in values)+1)/2 for v in values]
    with localcontext() as ctx:
        ctx.prec=40
        for daily in diagnostic['daily']:
            rows=[r for r in facts if r['date']==daily['date']]
            if len(rows)!=3 or any(r['label_status']!='MATURE' for r in rows):continue
            scores=[Decimal(r['score']) for r in rows];labels=[Decimal(r['label']) for r in rows]
            ic=correlation(scores,labels);rank=correlation(ranks(scores),ranks(labels))
            if ic is None:continue
            assert abs(Decimal(daily['ic'])-ic)<Decimal('1e-26')
            assert abs(Decimal(daily['rank_ic'])-rank)<Decimal('1e-26')
            ordered=sorted(rows,key=lambda r:Decimal(r['score']))
            group=next(g for g in diagnostic['groups'] if g['date']==daily['date'])
            if Decimal(ordered[0]['score'])!=Decimal(ordered[1]['score']):
                gap=(Decimal(ordered[1]['label'])+Decimal(ordered[2]['label']))/2-Decimal(ordered[0]['label'])
                assert abs(Decimal(group['high_minus_low_label_mean'])-gap)<Decimal('1e-26')
            assert daily['missing_label_count']==0 and daily['registered_predictions']==3
            checked.append({'date':daily['date'],'rows':rows,'ic':str(ic),'rank_ic':str(rank)})
            if len(checked)==5:break
    assert len(checked)==5
    (app.state.var_dir/'independent-five-session-export-arithmetic.json').write_text(json.dumps({'synthetic':True,'subject_id':result['id'],'protocol_sha256':evaluation['protocol_sha256'],'bundle_sha256':envelope['bundle_sha256'],'checked':checked},indent=2))
    assert verify(envelope,envelope['bundle_sha256'])['status']=='EXACT'
    for mutation in ('drop_date','change_result'):
        broken=deepcopy(envelope);broken.pop('canonical_bundle_json',None)
        target=broken['bundle']['expected']['prediction_evaluation']['diagnostics']
        if mutation=='drop_date':target['daily'].pop(0)
        else:target['daily'][0]['ic']='0.123456789'
        broken['bundle_sha256']=digest(broken['bundle'])
        assert verify(broken,broken['bundle_sha256'])['status']!='EXACT'
