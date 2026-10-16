"""Build/check/recover requirement evidence without executing recorded commands."""
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from apps.api.evidence_index import inspect_index,publish_index,recover_index,markdown_report
from scripts.check_evidence import safe_path,sha


def build(root,plan):
    entries=[]
    for item in plan:
        run_path=safe_path(root,item['run_record'])
        run=json.loads(run_path.read_text())
        artifact=lambda name:{'path':name,'sha256':sha(safe_path(root,name))}
        reviewer=item['reviewer'].copy()
        if reviewer.get('artifact'):reviewer['artifact']=artifact(reviewer['artifact'])
        entries.append({**{key:item[key] for key in ('evidence_id','requirement_ids','case_ids','limitations')},
            'data_version':run.get('data_version','UNVERSIONED'),'schema_version':1,'code_version':run['source_sha256'],'environment':run['environment'],
            'command':run['command'],'started_at':run['started_at'],'result':'PASS' if run['exit_code']==0 else 'FAIL',
            'artifacts':[artifact(name) for name in item['artifacts']], 'reviewer':reviewer,'run_record':artifact(item['run_record'])})
    return publish_index(root,entries)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['check','build','recover']);p.add_argument('--root',type=Path,default=ROOT);p.add_argument('--plan',type=Path);p.add_argument('--sha');p.add_argument('--report',type=Path);a=p.parse_args();root=a.root.resolve()
    try:
        if a.action=='build':
            if not a.plan:raise ValueError('--plan required')
            print(json.dumps(build(root,json.loads(a.plan.read_text())),ensure_ascii=False));return
        if a.action=='recover':
            print(json.dumps(recover_index(root,a.sha or ''),ensure_ascii=False));return
        report=inspect_index(root)
        if a.report:a.report.write_text(markdown_report(report),encoding='utf-8')
        print(json.dumps(report,ensure_ascii=False,indent=2))
        raise SystemExit({'PASS':0,'FAIL':1,'UNVERIFIABLE':2}[report['status']])
    except (OSError,ValueError,KeyError) as exc:
        print(json.dumps({'status':'FAIL','message':str(exc)},ensure_ascii=False));raise SystemExit(1)
if __name__=='__main__':main()
