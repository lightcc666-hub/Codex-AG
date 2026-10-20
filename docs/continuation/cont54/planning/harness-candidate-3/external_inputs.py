"""Hash-only repository input closure, including negative existence observations."""
import hashlib,json,os,stat
from pathlib import Path,PurePosixPath
ROOT=Path('/workspace/Codex-AG')
STARTS=['docs/continuation/cont11/engine/synthetic-example.json','docs/continuation/cont05/inputs/original-delivered.zip','docs/continuation/cont23/inputs/qlib-LICENSE','docs/continuation/cont23/inputs/qlib-README.md','docs/requirements-audit.json','docs/engineering/evidence_index.jsonl','docs/engineering/evidence_index.manifest.json']
def observe(name):
    if not isinstance(name,str) or not name or '\\' in name or PurePosixPath(name).is_absolute() or any(p in ('..','.') for p in name.split('/')) or '' in name.split('/'):
        return {'state':'UNSAFE_LEXICAL_PATH'}
    path=ROOT
    for part in PurePosixPath(name).parts:
        path=path/part
        try:mode=path.lstat().st_mode
        except FileNotFoundError:return {'state':'MISSING','first_missing':str(path.relative_to(ROOT))}
        except OSError as exc:return {'state':'UNREADABLE','error_type':type(exc).__name__}
        if stat.S_ISLNK(mode):return {'state':'UNSAFE_SYMLINK','component':str(path.relative_to(ROOT)),'link_target':os.readlink(path)}
    if not stat.S_ISREG(mode):return {'state':'NOT_REGULAR_FILE'}
    h=hashlib.sha256();size=0
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024**2),b''):h.update(block);size+=len(block)
    return {'state':'FILE','bytes':size,'sha256':h.hexdigest()}
def build():
    observations={};references=[];issues=[]
    def add(name,origin):
        if not isinstance(name,str):issues.append({'origin':origin,'reason':'NON_STRING_PATH'});return None
        if name not in observations:observations[name]=observe(name)
        references.append({'path':name,'origin':origin});return observations[name]
    for name in STARTS:add(name,'DIRECT_INPUT')
    index=STARTS[-2];runpaths=set()
    if observations[index]['state']=='FILE':
        if observations[index]['bytes']>20*1024**2:issues.append({'origin':index,'reason':'INDEX_EXCEEDS_API_BOUND'})
        else:
            for number,line in enumerate((ROOT/index).read_text().splitlines(),1):
                if not line.strip():continue
                try:entry=json.loads(line)
                except ValueError:issues.append({'origin':index+':'+str(number),'reason':'INVALID_JSON'});continue
                if not isinstance(entry,dict):issues.append({'origin':index+':'+str(number),'reason':'NON_OBJECT_ENTRY'});continue
                refs=[('artifact',a) for a in entry.get('artifacts',[]) if isinstance(a,dict)]
                reviewer=entry.get('reviewer',{});ra=reviewer.get('artifact') if isinstance(reviewer,dict) else None
                if isinstance(ra,dict):refs.append(('reviewer',ra))
                run=entry.get('run_record')
                if isinstance(run,dict):refs.append(('run_record',run))
                for kind,ref in refs:
                    name=ref.get('path');seen=add(name,f'{index}:{number}:{kind}')
                    if kind=='run_record' and seen and seen['state']=='FILE':runpaths.add(name)
    for name in sorted(runpaths):
        if observations[name]['bytes']>20*1024**2:issues.append({'origin':name,'reason':'RUN_EXCEEDS_API_BOUND'});continue
        try:record=json.loads((ROOT/name).read_text())
        except (ValueError,UnicodeError):issues.append({'origin':name,'reason':'INVALID_RUN_JSON'});continue
        if not isinstance(record,dict):issues.append({'origin':name,'reason':'NON_OBJECT_RUN'});continue
        for field in ('files','dependency_locks','data_inputs'):
            if field=='data_inputs' and 'data_version' not in record:continue
            mapping=record.get(field)
            if isinstance(mapping,dict):
                for key in mapping:add(key,name+':'+field)
            else:issues.append({'origin':name+':'+field,'reason':'MISSING_OR_INVALID_MAP'})
        log=record.get('log')
        if isinstance(log,str) and observe_lexical(log):add(str(PurePosixPath(name).parent/log),name+':log')
        else:issues.append({'origin':name+':log','reason':'UNSAFE_OR_MISSING_RELATIVE_LOG','value':log})
    return {'schema_version':1,'policy':'HASH_ONLY_NO_COPY_NO_SYMLINK_FOLLOW','root':str(ROOT),'observations':dict(sorted(observations.items())),'references':references,'parse_issues':issues,'summary':{'unique_paths':len(observations),'files':sum(v['state']=='FILE' for v in observations.values()),'file_bytes':sum(v.get('bytes',0) for v in observations.values()),'non_files':sum(v['state']!='FILE' for v in observations.values()),'parse_issues':len(issues)}}
def observe_lexical(name):
    return isinstance(name,str) and bool(name) and not PurePosixPath(name).is_absolute() and '\\' not in name and all(p not in ('','.','..') for p in name.split('/'))
def verify(path):
    path=Path(path)
    if not path.is_absolute():path=ROOT/path
    name=str(path.relative_to(ROOT))
    if observe(name)['state']!='FILE':raise ValueError('Unsafe/missing external input manifest')
    value=json.loads(path.read_text())
    if value['schema_version']!=1 or value['root']!=str(ROOT) or value['policy']!='HASH_ONLY_NO_COPY_NO_SYMLINK_FOLLOW':raise ValueError('Wrong external input manifest contract')
    changed=[name for name,old in value['observations'].items() if observe(name)!=old]
    if changed:raise ValueError('External input state changed: '+repr(changed[:10]))
    return value
