"""Independent authenticated ABC anchors; numerical verification runs in extracted CLI."""
import hashlib,json,re
from pathlib import Path
REQUIRED_CHANGE_CASES={'display':'COSMETIC','calculation':'CALCULATION','decision':'DECISION'}
def change_cases(browser,read):
    sp=browser/'cont54-browser-summary.json';summary=read(sp)
    assert summary['status']=='PASS' and summary['actual_backend'] is True and summary['synthetic'] is True and summary['live_enabled'] is False
    results=summary['results'];assert len(results)==3 and {r['name'] for r in results}==set(REQUIRED_CHANGE_CASES)
    evidence=[sp];cases=[]
    def capture(filename,anchorname,identifier,category):
        assert Path(filename).name==filename and Path(anchorname).name==anchorname
        path=browser/filename;ap=browser/anchorname;value=read(path,16*1024**2);anchor=read(ap,65536)
        expected=anchor['sha256'];assert re.fullmatch('[a-f0-9]{64}',expected)
        assert anchor['origin']=='AUTHENTICATED_EXPORT_RESPONSE' and anchor['family']=='CHANGE_CONTROL' and anchor['id']==identifier
        canonical=value['canonical_snapshot_json'];snapshot=json.loads(canonical)
        assert snapshot==value['snapshot'] and hashlib.sha256(canonical.encode()).hexdigest()==expected==value['expected_sha256']
        assert snapshot['schema_version']=='change-control-history-v1' and snapshot['current_authority_restored'] is False
        assert snapshot['request']['id']==identifier and snapshot['request']['content']['preview']['classification']['categories']==[category]
        evidence.extend([path,ap]);return path,ap,expected,snapshot
    for result in results:
        name=result['name'];category=REQUIRED_CHANGE_CASES[name]
        assert result['classification']==category and result['verification']['status']=='VERIFIED' and result['verification']['live_authorized'] is False
        prefix='cont54-changecontrol' if name=='decision' else 'cont54-'+name
        assert result['file']==prefix+'-bundle.json' and result['anchor']==prefix+'-anchor.json'
        path,ap,expected,snapshot=capture(result['file'],result['anchor'],result['id'],category)
        if name!='display':assert snapshot['evidence'], 'B/C require actual revalidation evidence'
        case={'name':'change-'+name,'kind':'CHANGE_CONTROL','path':str(path),'expected_sha256':expected,'anchor_path':str(ap),'browser_summary_path':str(sp),'anchor_origin':'CONT54_FINAL_BROWSER_AUTHENTICATED_EXPORT_RESPONSE','input_scope':'CURRENT_FINAL_BROWSER_ACTUAL_DOWNLOAD'}
        if name=='display':
            control=summary['registered_negative_control'];assert control['id']==result['id']
            cp,ca,ch,cs=capture(control['file'],control['anchor'],control['id'],category)
            assert cs['status']=='REGISTERED' and cs['events']==[] and cs['evidence']==[] and cs['head_sha256']==cs['request']['content_sha256']
            assert cs['request']==snapshot['request']
            case.update(negative_control_path=str(cp),negative_control_anchor_path=str(ca),negative_control_expected_sha256=ch)
        cases.append(case)
    return cases,evidence
