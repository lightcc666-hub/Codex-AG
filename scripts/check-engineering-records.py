"""Check actual conflict clauses, full requirement routing, and risk-directed regression evidence."""
import argparse,json,re,sys,xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.check_evidence import check_record,safe_path,sha,junit_node_id


def inspect(root,backend_record,frontend_record,legacy_record,priority_map='docs/continuation/cont04/priority-map.json',regression_map='docs/continuation/cont04/decisions/regression-map.json'):
    issues=[];validated=[]
    def require(condition,message):
        if not condition:issues.append(message)
    def read(name):return json.loads(safe_path(root,name).read_text())
    audit=read('docs/requirements-audit.json');ids={r['requirement_id'] for r in audit['requirements']}
    routing=read(priority_map);routed=[r['requirement_id'] for r in routing['rows']]
    require(len(routed)==len(set(routed)) and set(routed)==ids,'priority map must cover every exact requirement once')
    require(all(r['next_concrete_action'] and r['primary'] in ('engineering','data_model_access','user_decision','elapsed_observation') for r in routing['rows']),'priority map contains missing action/category')
    conflicts=read('docs/engineering/conflicts.json')
    for conflict in conflicts['conflicts']:
        require(bool(conflict['affected_tasks']) and bool(conflict['recommendation']) and bool(conflict['authority']),'conflict lacks required disposition '+conflict['id'])
        if conflict.get('authority_change'):
            require(conflict['status']=='WAITING_AUTHORITY','unauthorized authority-changing conflict must wait '+conflict['id'])
        else:
            require(conflict['status'] in ('RESOLVED_WITHIN_EXISTING_AUTHORITY','WAITING_AUTHORITY'),'invalid conflict status '+conflict['id'])
        for clause in conflict['source_clauses']:
            path=safe_path(root,clause['path'])
            # Captured file hashes describe the baseline. Exact clauses persist even after append-only continuation notes.
            require(clause['clause'] in path.read_text(), 'original conflict clause missing '+conflict['id']+':'+clause['path'])
        for name in conflict['evidence']:require(safe_path(root,name).is_file(),'conflict evidence missing '+name)
    record_names=[backend_record,frontend_record,legacy_record]
    records={}
    for name in record_names:
        checked=check_record(safe_path(root,name),root)
        require(checked['status']=='PASS','noncurrent execution record '+name)
        records[name]=read(name)
    backend=records[backend_record]
    xmlarg=next((arg.split('=',1)[1] for arg in backend['command'] if arg.startswith('--junitxml=')),None)
    require(bool(xmlarg),'backend command did not record actual JUnit output')
    cases={}
    if xmlarg:
        for case in ET.parse(safe_path(root,xmlarg)).iter('testcase'):
            node=junit_node_id(case.attrib['classname'],case.attrib['name'],root)
            cases[node]=not any(case.find(tag) is not None for tag in ('failure','error','skipped'))
    webpath=safe_path(root,str(Path(frontend_record).parent/records[frontend_record]['log']))
    weblog=webpath.read_text()
    legacypath=safe_path(root,str(Path(legacy_record).parent/records[legacy_record]['log']))
    legacy=json.loads(legacypath.read_text())
    require(legacy['status']=='PASS','legacy schema compatibility probe not passed')
    mapping=read(regression_map)
    for row in mapping['records']:
        failures=[];actual=[]
        historical=row['historical_review']
        require(sha(safe_path(root,historical['path']))==historical['sha256'],'historical review identity changed '+row['id'])
        for name,expected in row['repaired_or_affected_sources'].items():
            require(sha(safe_path(root,name))==expected,'affected source changed since mapping '+row['id']+':'+name)
        for node in row['regression_tests']:
            if node.startswith('tests/'):
                matching=[case for case in cases if case==node or case.startswith(node+'[')]
                if not matching or not all(cases[case] for case in matching):failures.append(node)
                actual.extend(matching)
                parameter=row.get('parameter_coverage_required')
                if parameter and not any(parameter in case for case in matching):failures.append(node+' missing parameter '+parameter)
            elif node.startswith('apps/web/tests/'):
                title=node.split('::',1)[1]
                if not re.search(r'^✔ '+re.escape(title)+r'(?: \(|$)',weblog,re.M):failures.append(node)
                actual.append(node)
            else:
                if node not in records[legacy_record]['command']:failures.append(node)
                actual.append(node)
        require(not failures,'regression not actually passed '+row['id']+': '+', '.join(failures))
        validated.append({'defect_id':row['id'],'severity':row['severity'],'status':'FAIL' if failures else 'PASS','actual_cases':actual})
    return {'status':'FAIL' if issues else 'PASS','requirements':['RQ-E019','RQ-E040'],'issues':issues,
        'priority_requirements':len(routed),'conflicts':len(conflicts['conflicts']),'regression_records':validated,
        'actual_execution_records':{name:sha(safe_path(root,name)) for name in record_names},
        'supporting_artifacts':{name:sha(safe_path(root,name)) for name in ['docs/engineering/conflicts.json',priority_map,regression_map]},
        'limits':['machine consistency only; independent reviewer separately assesses substantive sufficiency','captured baseline file hashes do not claim current matrix status','synthetic software tests; no real data/Windows/observation approval']}


def main():
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=ROOT);p.add_argument('--backend-record',required=True);p.add_argument('--frontend-record',required=True);p.add_argument('--legacy-record',required=True);p.add_argument('--priority-map',default='docs/continuation/cont04/priority-map.json');p.add_argument('--regression-map',default='docs/continuation/cont04/decisions/regression-map.json');p.add_argument('--output',type=Path);a=p.parse_args()
    try:result=inspect(a.root.resolve(),a.backend_record,a.frontend_record,a.legacy_record,a.priority_map,a.regression_map)
    except (OSError,ValueError,KeyError,TypeError,AttributeError,ET.ParseError) as exc:result={'status':'FAIL','issues':['invalid or missing engineering evidence: '+str(exc)]}
    if a.output:
        from apps.api.workbench_writer import require_owner
        require_owner(a.output.parent)
        with a.output.open('x',encoding='utf-8') as output:output.write(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(result,ensure_ascii=False,indent=2));raise SystemExit(0 if result['status']=='PASS' else 1)
if __name__=='__main__':main()
