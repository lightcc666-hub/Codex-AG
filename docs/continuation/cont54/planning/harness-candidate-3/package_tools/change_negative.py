"""Additional negatives; original registered export is a separate positive control."""
import hashlib,json,shutil
from pathlib import Path

def exercise(case,folder,out,checkout,python,run,write_new,sha):
    script=str(checkout/'scripts/replay-change-control.py')
    source=Path(case['negative_control_path']);original_hash=sha(source)
    cp=folder/'change-registered-control.json';shutil.copyfile(source,cp)
    control=out/'change-registered-control-result.json'
    run('change-registered-control',[str(python),script,str(cp),'--expected-sha256',case['negative_control_expected_sha256'],'--output',str(control)])
    assert json.loads(control.read_text())['status']=='VERIFIED'
    wrong=out/'change-wrong-anchor-result.json'
    run('change-wrong-anchor',[str(python),script,str(cp),'--expected-sha256','0'*64,'--output',str(wrong)],expected_exit=1)
    assert json.loads(wrong.read_text())['status']=='REJECTED'
    value=json.loads(cp.read_text());snapshot=json.loads(value['canonical_snapshot_json'])
    def canonical(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
    def digest(v):return hashlib.sha256(canonical(v).encode()).hexdigest()
    request=snapshot['request'];preview=request['content']['preview'];plan=preview['plan']
    assert plan['requirements'] and snapshot['events']==[] and snapshot['evidence']==[]
    plan['requirements']=[];plan['sha256']=digest({k:v for k,v in plan.items() if k!='sha256'})
    preview['preview_sha256']=digest({k:v for k,v in preview.items() if k!='preview_sha256'})
    request['content_sha256']=digest(request['content']);request['id']='pf_'+request['kind']+'_'+request['content_sha256'][:24]
    snapshot['head_sha256']=request['content_sha256']
    forged={'snapshot':snapshot,'canonical_snapshot_json':canonical(snapshot),'expected_sha256':digest(snapshot)}
    assert digest(request['content'])==snapshot['head_sha256'] and digest(json.loads(forged['canonical_snapshot_json']))==forged['expected_sha256']
    fp=folder/'change-rehashed-requirements.json';write_new(fp,forged);result=out/'change-rehashed-requirements-result.json'
    run('change-rehashed-requirements',[str(python),script,str(fp),'--expected-sha256',forged['expected_sha256'],'--output',str(result)],expected_exit=1)
    assert json.loads(result.read_text())['status']=='REJECTED' and sha(source)==original_hash
    return {'registered_positive_control':{'status':'VERIFIED','result_sha256':sha(control),'input_sha256':sha(cp)},'change_negative_cases':[{'name':'wrong-anchor','status':'REJECTED','result_sha256':sha(wrong)},{'name':'self-consistent-empty-requirements','status':'REJECTED','input_sha256':sha(fp),'result_sha256':sha(result)}]}
