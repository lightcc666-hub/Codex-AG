"""Preserve failed CONT47 candidate1 only after completed nonzero backend.
Preparation by default. No deletion, runtime archival, services or tests.
"""
from pathlib import Path
import argparse
import datetime
import fcntl
import hashlib
import json
import shutil

ROOT = Path('/workspace/Codex-AG')
BASE = ROOT/'docs/continuation/cont47'
CANDIDATE = BASE/'evidence/candidate-1'
DEST = CANDIDATE/'frozen-source'
MANIFEST = BASE/'planning/candidate-1-preservation.json'
FREEZE = BASE/'planning/final-source.json'
SCOPE = ('apps/api','apps/web/src','apps/web/tests','services','packages','tests','scripts')
EXT = {'.py','.ts','.tsx','.css','.cjs','.mjs','.json'}
EXPECTED_SOURCE = 'bcde6049ba9b734072c44bd6146c611dcbe4ff203136b1c4a361f5e77fa42b63'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def safe_file(path):
    require(path.is_file() and not path.is_symlink(), 'Missing/nonregular/symlink input: '+str(path))
    require(path.resolve().is_relative_to(ROOT), 'Input escapes repository: '+str(path))
    for parent in path.parents:
        if parent == ROOT:
            break
        require(not parent.is_symlink(), 'Symlink parent: '+str(parent))


def snapshot():
    found = {}
    for base in SCOPE:
        for path in sorted((ROOT/base).rglob('*')):
            if path.is_file() and '__pycache__' not in str(path) and path.suffix in EXT:
                safe_file(path)
                found[str(path.relative_to(ROOT))] = sha(path)
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args()
    if not args.execute:
        print(json.dumps({'status':'PLAN_NOT_RUN','destination':str(DEST),'manifest':str(MANIFEST)}))
        return
    # Same lock as final coordinator; cannot copy while its process is running.
    with open('/workspace/c47-verify.lock','a+') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit('Coordinator still holds verification lock; no preservation')
        require(not DEST.exists() and not DEST.is_symlink(), 'Frozen destination already exists; retain it')
        require(not MANIFEST.exists() and not MANIFEST.is_symlink(), 'Preservation mapping exists; never overwrite')
        rounddir = CANDIDATE/'round-4'
        coordinator_path = rounddir/'final-backend-coordinator.json'
        result_path = rounddir/'final-backend.json'
        for path in (FREEZE, coordinator_path, result_path, rounddir/'final-backend.log', rounddir/'final-backend.xml'):
            safe_file(path)
        state = json.loads(coordinator_path.read_text())
        result = json.loads(result_path.read_text())
        require(state.get('status') == 'FAIL' and state.get('finished_at'), 'Backend not completed FAIL')
        require(type(state.get('exit_code')) is int and state['exit_code'] != 0, 'Real backend exit must be nonzero')
        require(result.get('finished_at') and result.get('exit_code') == state['exit_code'], 'Recorded real exit differs')
        require(result.get('label') == 'final-backend' and state.get('phase') == 'backend', 'Wrong candidate phase')
        require(result.get('log_sha256') == sha(rounddir/'final-backend.log'), 'Completed backend log hash differs')
        for path in rounddir.glob('*-coordinator.json'):
            value = json.loads(path.read_text())
            require(value.get('status') != 'RUNNING' and value.get('finished_at') and type(value.get('exit_code')) is int,
                    'A candidate phase is not complete: '+path.name)
        freeze = json.loads(FREEZE.read_text())
        current = snapshot()
        digest = hashlib.sha256(json.dumps(current,sort_keys=True).encode()).hexdigest()
        require(len(current) == 409 and current == freeze['files'] == result['files'], '409 source files differ from original freeze/result')
        require(digest == EXPECTED_SOURCE == freeze['source_sha256'] == state['source_sha256'] == result['source_sha256'], 'Candidate source digest differs')
        require(all(state.get(k) is True for k in ('source_unchanged','payload_unchanged','historical_unchanged','helper_unchanged')),
                'Coordinator did not verify immutable source/payload/history/helper')
        payload = {**freeze['additional_data_inputs'], **freeze['root_payload']}
        for name, digest_value in state['payload_inputs'].items():
            require(name not in payload or payload[name] == digest_value, 'Conflicting frozen payload digest')
            payload[name] = digest_value
        require(all(name in payload for name in ('VERSION','RELEASE.json','README.md','Plan.md',
                    'docs/continuation/cont47/evidence/final-runner.py','docs/continuation/cont47/evidence/package-exercise.py')), 'Required metadata/helpers absent')
        for name, digest_value in payload.items():
            safe_file(ROOT/name)
            require(sha(ROOT/name) == digest_value, 'Frozen payload changed: '+name)
        inputs = {**current, **payload, str(FREEZE.relative_to(ROOT)):sha(FREEZE)}
        dist = ROOT/'apps/web/dist'
        require(dist.is_dir() and not dist.is_symlink(), 'Built dist missing')
        dist_files = [path for path in sorted(dist.rglob('*')) if path.is_file()]
        require(dist_files and (dist/'index.html').is_file(), 'Dist incomplete')
        for path in dist_files:
            safe_file(path)
            inputs[str(path.relative_to(ROOT))] = sha(path)
        # Dist is captured at preservation; it is not falsely claimed part of the 409-source freeze.
        result_files = {}
        for path in sorted(rounddir.rglob('*')):
            if path.is_file():
                safe_file(path)
                result_files[str(path.relative_to(ROOT))] = sha(path)
        require(shutil.disk_usage(CANDIDATE).free > sum((ROOT/n).stat().st_size for n in inputs)+64*1024**2,
                'Insufficient room for exact copies and reserve; nothing deleted')
        DEST.mkdir()
        copies = {}
        logical_sources = {}
        for name, digest_value in inputs.items():
            target = DEST/name
            target.parent.mkdir(parents=True,exist_ok=True)
            with target.open('xb') as output:
                output.write((ROOT/name).read_bytes())
            require(sha(target) == digest_value == sha(ROOT/name), 'Copy/source SHA mismatch: '+name)
            archived_name = str(target.relative_to(ROOT))
            copies[archived_name] = digest_value
            logical_sources[name] = {'preserved_path':archived_name,'sha256':digest_value}
        require(snapshot() == current, 'Source changed during preservation; copies retained but no success manifest')
        require(all(sha(ROOT/n) == h for n,h in inputs.items()), 'Payload/dist changed during preservation')
        require(all(sha(ROOT/n) == h for n,h in result_files.items()), 'Completed evidence changed during preservation')
        require(all(sha(ROOT/n) == h for n,h in copies.items()), 'Copied files changed')
        mapping = {'status':'PRESERVED_FAILED_CANDIDATE','preserved_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
                   'candidate':'candidate-1','source_count':409,'source_sha256':EXPECTED_SOURCE,
                   'backend_exit_code':state['exit_code'],'runtime_archived':False,'deleted_files':False,
                   'original_freeze_copy':str((DEST/FREEZE.relative_to(ROOT)).relative_to(ROOT)),
                   'logical_source_mapping':logical_sources,'files':{**copies,**result_files},
                   'path_semantics':'files keys point only to immutable candidate copies or completed candidate1 results; logical_source_mapping keys are labels, not live input references',
                   'dist_scope':'Preservation-time built bytes; not part of original 409-source digest'}
        with MANIFEST.open('x',encoding='utf-8') as output:
            json.dump(mapping,output,ensure_ascii=False,indent=2)
            output.write('\n')
        print(json.dumps({'status':mapping['status'],'copies':len(copies),'completed_evidence':len(result_files),'manifest':str(MANIFEST)}))


if __name__ == '__main__':
    main()
