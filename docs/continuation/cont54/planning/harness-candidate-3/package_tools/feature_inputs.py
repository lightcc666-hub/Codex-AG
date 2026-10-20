"""Validate separately anchored current browser FeatureSet model/comparison exports."""
import hashlib,json
from pathlib import Path

def feature_cases(browser,read):
    sp=browser/'cont53-browser-summary.json'; summary=read(sp)
    assert summary['status']=='PASS' and summary['actual_backend'] is True
    assert summary['synthetic'] is True and summary['live_enabled'] is False
    assert summary['matrix_dimensions']==[7,5] and summary['rejected']['status']=='REJECTED'
    results=summary['results']; assert len(results)==2 and {r['family'] for r in results}=={'MODEL','COMPARISON'}
    cases=[];evidence=[sp];bundles={}
    for family in ('MODEL','COMPARISON'):
        result=next(r for r in results if r['family']==family)
        path=browser/('cont53-'+family.lower()+'-bundle.json'); ap=browser/('cont53-'+family.lower()+'-anchor.json')
        assert result['file']==path.name and result['anchor']==ap.name
        assert result['status']=='EXACT' and result['verification']['status']=='EXACT'
        assert result['verification']['live_authorized'] is False
        value=read(path,16*1024**2);anchor=read(ap,65536);canonical=value['canonical_bundle_json'];bundle=json.loads(canonical)
        assert anchor['origin']=='AUTHENTICATED_EXPORT_RESPONSE' and anchor['family']==family
        assert anchor['sha256']==value['bundle_sha256']==hashlib.sha256(canonical.encode()).hexdigest()
        assert bundle==value['bundle'] and bundle['family']==family and bundle['scope']=='DEVELOPMENT'
        assert bundle['identifier']==anchor['id']==result['id']
        cases.append({'name':'featureset-'+family.lower(),'kind':'FEATURE_UNIFIED','family':family,'path':str(path),'expected_sha256':anchor['sha256'],'anchor_path':str(ap),'browser_summary_path':str(sp),'anchor_origin':'CONT53_FINAL_BROWSER_AUTHENTICATED_EXPORT_RESPONSE','input_scope':'CURRENT_FINAL_BROWSER_ACTUAL_DOWNLOAD'})
        bundles[family]=bundle;evidence.extend([path,ap])
    model=bundles['MODEL']; comparison=bundles['COMPARISON']; snapshot=model['inputs']['feature_set_snapshot']
    assert snapshot and model['expected']['feature_set_snapshot']==snapshot
    assert model['inputs']['config']['feature_set_version_id']==summary['feature_set_version_id']
    replay=comparison['inputs']['feature_set_model_replay']
    assert replay['training_inputs']==model['inputs'] and replay['training_expected']==model['expected']
    # RAW datasets may omit an explicit session axis; preserve the exported None.
    from datetime import date, datetime
    from zoneinfo import ZoneInfo
    rows=replay['prediction_rows']; lineage=replay['feature_lineage']
    assert isinstance(rows,list) and rows and isinstance(lineage,list) and lineage
    row_dates=sorted({row['date'] for row in rows})
    assert all(isinstance(d,str) and date.fromisoformat(d).isoformat()==d for d in row_dates)
    sessions=replay['prediction_sessions']  # Required key; None is an explicit contract value.
    if sessions is None:
        axis=row_dates
    else:
        assert isinstance(sessions,list) and sessions
        assert all(isinstance(d,str) and date.fromisoformat(d).isoformat()==d for d in sessions)
        assert sessions==sorted(set(sessions))
        axis=sessions
    decision=datetime.fromisoformat(comparison['inputs']['batch']['decision_time'])
    assert decision.tzinfo is not None
    cutoff=decision.astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat()
    axis=[d for d in axis if d<=cutoff]
    assert axis and set(row_dates).issubset(axis)
    assert len(lineage)==len(comparison['inputs']['batch']['rows'])
    assert comparison['inputs']['batch']['model_id']==summary['model_id']==model['identifier']
    assert comparison['identifier']==summary['comparison_id']
    matrix=comparison['expected']['execution_stress']
    assert len(matrix['cases'])==7 and all(len(c['arms'])==5 for c in matrix['cases'])
    assert matrix['research_decision']=='INCONCLUSIVE' and matrix['live_permission'] is False
    return cases,evidence
