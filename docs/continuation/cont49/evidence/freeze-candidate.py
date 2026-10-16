"""Explicit CONT49 candidate freeze, preserves original metadata and source bytes."""
from pathlib import Path
import json,hashlib,datetime,subprocess
ROOT=Path(__file__).resolve().parents[4]
OUT=ROOT/'docs/continuation/cont49/planning/final-source.json'
if OUT.exists():raise SystemExit('Freeze exists; retain and diagnose rather than overwrite')
files={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for scope in ('apps/api','apps/web/src','apps/web/tests','services','packages','tests','scripts') for p in sorted((ROOT/scope).rglob('*')) if p.is_file() and '__pycache__' not in str(p) and p.suffix in {'.py','.ts','.tsx','.css','.cjs','.mjs','.json'}}
sha=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
original=ROOT/'docs/continuation/cont49/planning/RELEASE-v48-before-update.json'
if original.read_bytes()!=(ROOT/'RELEASE.json').read_bytes():raise SystemExit('Previous metadata changed before freeze')
meta=json.loads(original.read_text());meta.update(version='0.49.0-rc.1',generated_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),parent_git_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),source_sha256=sha,source_files=len(files),source_inventory='docs/continuation/cont49/planning/final-source.json',release_notes='docs/releases/v0.49.0-rc.1.md',prior_release_metadata='docs/continuation/cont49/planning/RELEASE-v48-before-update.json')
meta['checks'].update(acceptance='docs/continuation/cont49/review/acceptance.md',backend_evidence=['docs/continuation/cont49/evidence/candidate-1/round-4/final-backend.json'],prior_release_history='docs/continuation/cont48/CHECKPOINT.md',retained_development_failures='docs/continuation/cont49/DEFECTS.md')
meta['schema_package_scope']['ledger']={'read':[2,4],'write':4,'migration':'ledger-period-reports-v1'}
meta['local_account_period_scope']={'mode':'LOCAL_SIM_SYNTHETIC_ONLY','accounting':'INDEPENDENT_LEDGER_PREFIX_WITH_CASH_AND_IN_KIND_TWR','policy':'APPEND_ONLY_CAS_WITH_LOCAL_EVENT_ORDER_BOUNDARY','real_time_preregistration':'UNKNOWN','history':'FLAT_REPORTS_POLICIES_COMMANDS_AND_PREFIX_VALIDATION','period_coverage':'DECLARED_SESSIONS_NOT_FULL_EXCHANGE_CALENDAR_CERTIFICATION','strict_drawdown_eligible':False,'verification':'SEE_FINAL_ACCEPTANCE_EVIDENCE'}
(ROOT/'VERSION').write_text('0.49.0-rc.1\n');(ROOT/'RELEASE.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2)+'\n')
p=ROOT/'README.md';s=p.read_text().replace('· v0.48.0-rc.1（候选验收状态见 [CONT48 检查点](docs/continuation/cont48/CHECKPOINT.md)）','· v0.49.0-rc.1（候选验收状态见 [CONT49 检查点](docs/continuation/cont49/CHECKPOINT.md)）');p.write_text(s)
record={'files':files,'source_sha256':sha,'source_files':len(files),'frozen_at':meta['generated_at'],'metadata_files':{n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in ['VERSION','RELEASE.json','README.md','Plan.md','requirements.lock','apps/web/pnpm-lock.yaml']},'scope':'CANDIDATE_FROZEN_NOT_ACCEPTED'}
OUT.write_text(json.dumps(record,indent=2)+'\n')
for name in files:
 source=ROOT/name;dest=ROOT/'docs/continuation/cont49/evidence/candidate-1/frozen-source'/name;dest.parent.mkdir(parents=True,exist_ok=True)
 with dest.open('xb') as f:f.write(source.read_bytes())
print(json.dumps({'source_sha256':sha,'files':len(files),'status':'FROZEN_NOT_ACCEPTED'}))
