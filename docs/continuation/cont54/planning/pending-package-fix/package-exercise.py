"""CONT53 isolated package bytes and offline CLI checks. Reuses locked venv.
Preparation only until root explicitly invokes it. No service, install, deletion,
or live runtime mutation. Trusted anchors must be supplied separately in --inputs.
"""
import argparse,datetime,hashlib,json,os,re,shutil,subprocess,sys,tempfile,zipfile,selectors,time
from pathlib import Path
from package_common import ROOT,PY as PYTHON,verify_freeze,check_free,walk,tree_bytes
from feature_inputs import feature_cases
from change_inputs import change_cases
from change_negative import exercise as change_negative
FREEZE=None
FAMILIES={'RULE_BASELINE','MODEL','PORTFOLIO','COMPARISON','WALKFORWARD','PERIOD_REPORT'}
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write_new(p,value):
    with p.open('x',encoding='utf-8') as f:json.dump(value,f,ensure_ascii=False,indent=2);f.write('\n')
def frozen_source_identity():
    f=verify_freeze(FREEZE)
    return f['source_sha256'],sha(FREEZE)
def main():
    global FREEZE
    if not __debug__ or os.environ.get('PYTHONOPTIMIZE'):
        raise SystemExit('Optimized Python is forbidden: package validation assertions must remain active')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--execute',action='store_true')
    p.add_argument('archive',type=Path);p.add_argument('--inputs',type=Path,required=True)
    p.add_argument('--output-dir',type=Path,required=True)
    p.add_argument('--temp-root',type=Path,required=True)
    p.add_argument('--freeze',type=Path,required=True)
    a=p.parse_args();FREEZE=a.freeze.resolve();a.archive=a.archive.resolve();a.inputs=a.inputs.resolve();a.output_dir=a.output_dir.resolve();a.temp_root=a.temp_root.resolve()
    if not a.execute:
        print(json.dumps({'status':'PLAN_NOT_RUN','cases':29,'archive':str(a.archive),'runtime_root':str(a.temp_root)}));return
    if a.archive.exists() or a.output_dir.exists():raise SystemExit('Output already exists; retain it, choose a new attempt')
    if not all(p.is_relative_to(Path('/workspace')) for p in (a.temp_root,a.archive,a.output_dir)):raise SystemExit('Persistent workspace paths required')
    check_free()
    if shutil.disk_usage('/workspace').free<176*1024**2:raise SystemExit('Need176MiB bounded package allocation; nothing started')
    application_version=(ROOT/'VERSION').read_text().strip()
    if not re.fullmatch(r'0\.54\.0-rc\.[1-9][0-9]*',application_version):raise SystemExit('CONT54 metadata not frozen')
    frozen=verify_freeze(FREEZE)
    release_id='cont54-'+application_version+'-'+frozen['attempt']
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,79}',release_id) or release_id.endswith('.'):raise SystemExit('Version/attempt release ID invalid; no truncation allowed')
    raw=a.inputs.read_bytes()
    if len(raw)>1024**2:raise SystemExit('Input manifest exceeds bound')
    inputs=json.loads(raw);cases=inputs['cases'];assert isinstance(cases,list) and len(cases)==29
    source_hash,freeze_file_sha256=frozen_source_identity()
    harness_sha256=sha(Path(__file__))
    assert inputs['freeze_sha256']==freeze_file_sha256
    built=json.loads(Path(inputs['final_dist']).read_text())
    assert built['source_sha256']==source_hash and built['freeze_sha256']==freeze_file_sha256
    assert built['files']=={str(p.relative_to(ROOT)):sha(p) for p in walk(ROOT/'apps/web/dist')}
    if inputs.get('source_sha256')!=source_hash:raise SystemExit('Package input source does not match current CONT53 final freeze')
    evidence_bytes={**inputs['retained_file_bytes'],**inputs['final_browser_evidence_bytes']}
    assert evidence_bytes and all(sha(ROOT/name)==expected for name,expected in evidence_bytes.items()), 'Prepared evidence changed'
    keys=set();families=set();kinds=set()
    required_legacy={f.lower()+'-'+suffix:(kind,f) for f in FAMILIES for suffix,kind in [('unified','UNIFIED'),('evaluation','EVALUATION')]}
    required_legacy.update({'strategy-history':('STRATEGY',None),'governed-rule-evaluation':('EVALUATION','RULE_BASELINE'),'campaign-history':('CAMPAIGN',None)})
    required_legacy.update({'period-report':('PERIOD_REPORT',None),'period-history':('PERIOD_HISTORY',None)})
    required_legacy.update({'account-history':('ACCOUNT',None),'monthly-history':('MONTH_HISTORY',None),'research-integration':('INTEGRATION',None)})
    required_legacy['data-continuity']=('DATA_CONTINUITY',None)
    required_legacy.update({'prerun-model':('PREDICTION_UNIFIED','MODEL'),'prerun-walkforward':('PREDICTION_UNIFIED','WALKFORWARD')})
    required_legacy['comparison-stress']=('STRESS_UNIFIED','COMPARISON')
    required_legacy.update({'featureset-model':('FEATURE_UNIFIED','MODEL'),'featureset-comparison':('FEATURE_UNIFIED','COMPARISON')})
    def read_feature(path,limit=32*1024**2):
        assert path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(ROOT) and path.stat().st_size<=limit
        return json.loads(path.read_text())
    feature_expected,feature_evidence=feature_cases(Path(inputs['final_dist']).parent/'browser',read_feature)
    assert all(evidence_bytes.get(str(p.resolve()))==sha(p) for p in feature_evidence)
    change_expected,change_evidence=change_cases(Path(inputs['final_dist']).parent/'browser',read_feature)
    assert all(evidence_bytes.get(str(p.resolve()))==sha(p) for p in change_evidence)
    required_legacy.update({c['name']:('CHANGE_CONTROL',None) for c in change_expected})
    original_cases={}

    for case in cases:
        assert case['kind'] in {'UNIFIED','EVALUATION','STRATEGY','CAMPAIGN','ACCOUNT','MONTH_HISTORY','INTEGRATION','PERIOD_REPORT','PERIOD_HISTORY','DATA_CONTINUITY','PREDICTION_UNIFIED','STRESS_UNIFIED','FEATURE_UNIFIED','CHANGE_CONTROL'}
        assert re.fullmatch('[a-zA-Z0-9_-]{1,80}',case['name']) and case['name'] not in keys
        assert re.fullmatch('[0-9a-f]{64}',case['expected_sha256'])
        assert isinstance(case.get('anchor_origin'),str) and case['anchor_origin'].strip(), 'Record independent browser summary or retained trusted digest origin'
        raw_path=Path(case['path']);assert not raw_path.is_symlink()
        path=raw_path.resolve();assert path.is_relative_to(ROOT) and path.is_file() and path.stat().st_size<=32*1024**2
        if case['kind'] in {'UNIFIED','PREDICTION_UNIFIED','STRESS_UNIFIED','FEATURE_UNIFIED','CHANGE_CONTROL'}:
            assert path.stat().st_size<=16*1024**2, 'Unified replay CLI bound is16MiB'
        case['path']=str(path);keys.add(case['name']);kinds.add(case['kind'])
        original_cases[case['name']]=(case['kind'],case.get('family'))
        case['frozen_input_file_sha256']=sha(path)
        assert evidence_bytes.get(str(path.resolve()))==case['frozen_input_file_sha256'], 'Case must be pinned in prepared evidence'
        if case['kind'] in {'ACCOUNT','MONTH_HISTORY'}:
            assert path.stat().st_size<=16*1024**2, 'Account CLI bound is 16 MiB'
            anchor_path=Path(case['anchor_path']).resolve()
            assert anchor_path.is_file() and anchor_path!=path and anchor_path.stat().st_size<=65536
            anchor=json.loads(anchor_path.read_text())
            assert anchor['origin']=='AUTHENTICATED_EXPORT_RESPONSE' and anchor['sha256']==case['expected_sha256'], 'Independent browser export anchor required'
            browser_summary=anchor_path.parent/'cont47-browser-summary.json'
            browser=json.loads(browser_summary.read_text())
            assert browser['status']=='PASS' and browser['actual_backend'] is True and browser['synthetic'] is True
            assert path.parent==anchor_path.parent, 'Use actual retained browser download alongside independent anchor'
            value=json.loads(path.read_text());snapshot=value['snapshot']
            assert value['expected_sha256']==case['expected_sha256']
            if case['kind']=='ACCOUNT':assert snapshot['account']['id']==browser['account_id']
            else:assert snapshot['format_version']=='local-account-month-history-v1' and snapshot['account_id']==browser['account_id']
            case['anchor_path']=str(anchor_path);case['anchor_file_sha256']=sha(anchor_path)
            case['browser_summary_path']=str(browser_summary);case['browser_summary_sha256']=sha(browser_summary)

        if case['kind']=='INTEGRATION':
            assert path.stat().st_size<=16*1024**2
            anchor_path=Path(case['anchor_path']).resolve()
            assert anchor_path.is_file() and anchor_path!=path and anchor_path.stat().st_size<=65536
            anchor=json.loads(anchor_path.read_text());browser_summary=anchor_path.parent/'cont48-browser-summary.json'
            browser=json.loads(browser_summary.read_text());value=json.loads(path.read_text());snapshot=value['snapshot']
            assert path.parent==anchor_path.parent and anchor['origin']=='AUTHENTICATED_EXPORT_UI'
            assert evidence_bytes.get(str(anchor_path.resolve()))==sha(anchor_path)
            assert evidence_bytes.get(str(browser_summary.resolve()))==sha(browser_summary)
            assert anchor['sha256']==case['expected_sha256']==value['expected_sha256']
            assert browser['status']=='PASS' and browser['actual_backend'] is True and browser['mode']=='LOCAL_SIM'
            assert snapshot['schema_version']=='research-simulation-integration-v1'
            assert snapshot['account_id']==browser['account_id'] and snapshot['binding_id']==browser['binding_id']
            assert snapshot['current_authority_restored'] is False
            case['anchor_path']=str(anchor_path);case['anchor_file_sha256']=sha(anchor_path)
            case['browser_summary_path']=str(browser_summary);case['browser_summary_sha256']=sha(browser_summary)

        if case['kind'] in {'PERIOD_REPORT','PERIOD_HISTORY'}:
            assert path.stat().st_size<=16*1024**2
            anchor_path=Path(case['anchor_path']).resolve()
            assert anchor_path.is_file() and anchor_path!=path and anchor_path.stat().st_size<=65536
            anchor=json.loads(anchor_path.read_text());browser_summary=anchor_path.parent/'cont49-browser-summary.json'
            browser=json.loads(browser_summary.read_text());value=json.loads(path.read_text());snapshot=value['snapshot']
            assert path.parent==anchor_path.parent and anchor['origin']=='AUTHENTICATED_EXPORT_UI'
            assert evidence_bytes.get(str(anchor_path.resolve()))==sha(anchor_path)
            assert evidence_bytes.get(str(browser_summary.resolve()))==sha(browser_summary)
            assert anchor['sha256']==case['expected_sha256']==value['expected_sha256']
            assert browser['status']=='PASS' and browser['actual_backend'] is True and browser['mode']=='LOCAL_SIM'
            assert snapshot['account_id']==browser['account_id']
            fmt='local-account-period-v1' if case['kind']=='PERIOD_REPORT' else 'local-account-period-history-v1'
            assert snapshot['format_version']==fmt
            canonical=value['canonical_snapshot_json']
            assert json.loads(canonical)==snapshot and hashlib.sha256(canonical.encode()).hexdigest()==case['expected_sha256']
            verified=browser['verified_report' if case['kind']=='PERIOD_REPORT' else 'verified_history']
            expected_status='VERIFIED_HISTORICAL_PERIOD_REPORT' if case['kind']=='PERIOD_REPORT' else 'VERIFIED_HISTORICAL_PERIOD_REPORT_HISTORY'
            assert verified['status']==expected_status and verified['expected_sha256']==case['expected_sha256']
            assert case['input_scope']=='CURRENT_FINAL_BROWSER_ACTUAL_DOWNLOAD'
            case['anchor_path']=str(anchor_path);case['anchor_file_sha256']=sha(anchor_path)
            case['browser_summary_path']=str(browser_summary);case['browser_summary_sha256']=sha(browser_summary)

        if case['kind']=='DATA_CONTINUITY':
            assert path.stat().st_size<=16*1024**2
            anchor_path=Path(case['anchor_path']).resolve();browser_summary=path.parent/'cont50-ui-summary.json'
            assert anchor_path.parent==path.parent and anchor_path!=path and anchor_path.is_file() and anchor_path.stat().st_size<=65536
            anchor=json.loads(anchor_path.read_text());browser=json.loads(browser_summary.read_text());value=json.loads(path.read_text())
            assert evidence_bytes.get(str(anchor_path.resolve()))==sha(anchor_path)
            assert evidence_bytes.get(str(browser_summary.resolve()))==sha(browser_summary)
            assert anchor['origin']=='AUTHENTICATED_EXPORT_UI' and anchor['sha256']==case['expected_sha256']==value['bundle_sha256']==browser['bundle_sha256']
            assert browser['status']=='PASS' and browser['actual_backend'] is True and browser['mode']=='SYNTHETIC_PAGED'
            assert browser['report_status']=='COMPLETED' and browser['report_replay_status']=='EXACT'
            canonical=value['canonical_bundle_json']
            assert json.loads(canonical)==value['bundle'] and hashlib.sha256(canonical.encode()).hexdigest()==case['expected_sha256']
            assert case['input_scope']=='CURRENT_FINAL_BROWSER_ACTUAL_DOWNLOAD'
            case['anchor_path']=str(anchor_path);case['anchor_file_sha256']=sha(anchor_path)
            case['browser_summary_path']=str(browser_summary);case['browser_summary_sha256']=sha(browser_summary)

        if case['kind']=='PREDICTION_UNIFIED':
            assert case['family'] in {'MODEL','WALKFORWARD'} and case['input_scope']=='CURRENT_FINAL_BROWSER_ACTUAL_DOWNLOAD'
            anchor_path=Path(case['anchor_path']).resolve();browser_summary=path.parent/'cont51-browser-summary.json'
            assert anchor_path.parent==path.parent and anchor_path!=path and anchor_path.stat().st_size<=65536
            anchor=json.loads(anchor_path.read_text());browser=json.loads(browser_summary.read_text());value=json.loads(path.read_text())
            assert evidence_bytes.get(str(anchor_path.resolve()))==sha(anchor_path) and evidence_bytes.get(str(browser_summary.resolve()))==sha(browser_summary)
            assert anchor['origin']=='AUTHENTICATED_EXPORT_RESPONSE' and anchor['family']==case['family'] and anchor['sha256']==case['expected_sha256']==value['bundle_sha256']
            assert browser['status']=='PASS' and browser['actual_backend'] is True and browser['synthetic'] is True and browser['live_enabled'] is False and browser['blind_status']=='NOT_ESTABLISHED'
            match=[r for r in browser['results'] if r['family']==case['family']]
            assert len(match)==1 and match[0]['anchor']==case['expected_sha256'] and anchor['id']==match[0]['id']
            assert Path(match[0]['file']).resolve()==path and match[0]['verification']['status']=='EXACT' and match[0]['wrong_anchor']['status']=='REJECTED'
            canonical=value['canonical_bundle_json'];bundle=json.loads(canonical)
            assert hashlib.sha256(canonical.encode()).hexdigest()==case['expected_sha256']
            assert bundle['family']==case['family'] and bundle['scope']=='DEVELOPMENT' and bundle['identifier']==match[0]['id']
            inner=bundle if case['family']=='MODEL' else bundle['inputs']['envelope']['bundle']
            protocol=inner['inputs']['prediction_protocol'];evaluation=inner['expected']['prediction_evaluation']
            assert protocol['protocol_sha256']==case['protocol_sha256']==evaluation['protocol_sha256']
            assert protocol['family']==case['family'] and protocol['scope']==('TEST' if case['family']=='MODEL' else 'DEVELOPMENT_OOS') and evaluation['subject_id']==match[0]['id']
            assert protocol['version']=='pre-run-prediction-protocol-v1' and protocol['semantics']=='PRE_RUN_FROZEN_NOT_HISTORICAL_BLIND' and protocol['blind_status']=='NOT_ESTABLISHED'
            assert evaluation['version']=='frozen-prediction-evaluation-v1' and evaluation['status']=='COMPUTED' and evaluation['research_decision']=='INCONCLUSIVE' and evaluation['live_authorized'] is False
            case['anchor_path']=str(anchor_path);case['anchor_file_sha256']=sha(anchor_path)
            case['browser_summary_path']=str(browser_summary);case['browser_summary_sha256']=sha(browser_summary)

        if case['kind']=='CHANGE_CONTROL':
            expected_case=next(c for c in change_expected if c['name']==case['name'])
            assert all(case.get(k)==v for k,v in expected_case.items())
            case['anchor_file_sha256']=sha(Path(case['anchor_path']))
            case['browser_summary_sha256']=sha(Path(case['browser_summary_path']))
        if case['kind']=='FEATURE_UNIFIED':
            expected_case=next(c for c in feature_expected if c['name']==case['name'])
            assert all(case.get(k)==v for k,v in expected_case.items())
            case['anchor_file_sha256']=sha(Path(case['anchor_path']))
            case['browser_summary_sha256']=sha(Path(case['browser_summary_path']))
        if case['kind']=='STRESS_UNIFIED':
            anchor_path=Path(case['anchor_path']).resolve();browser_summary=path.parent/'cont52-browser-summary.json'
            assert anchor_path.parent==path.parent and anchor_path!=path and anchor_path.stat().st_size<=65536
            anchor=json.loads(anchor_path.read_text());browser=json.loads(browser_summary.read_text());value=json.loads(path.read_text())
            assert evidence_bytes.get(str(anchor_path.resolve()))==sha(anchor_path) and evidence_bytes.get(str(browser_summary.resolve()))==sha(browser_summary)
            assert anchor['origin']=='AUTHENTICATED_EXPORT_RESPONSE' and anchor['family']=='COMPARISON'
            assert anchor['sha256']==case['expected_sha256']==value['bundle_sha256']==browser['bundle_sha256']
            assert browser['status']=='PASS' and browser['actual_backend'] is True and browser['synthetic'] is True and browser['live_enabled'] is False
            bundle=json.loads(value['canonical_bundle_json'])
            assert hashlib.sha256(value['canonical_bundle_json'].encode()).hexdigest()==case['expected_sha256']
            assert bundle['identifier']==anchor['id']==browser['id'] and bundle['family']=='COMPARISON'
            assert bundle['inputs']['config']['execution_stress']['schema_version']=='comparison-execution-stress-v1'
            assert len(bundle['expected']['execution_stress']['cases'])==7
            case['anchor_path']=str(anchor_path);case['anchor_file_sha256']=sha(anchor_path)
            case['browser_summary_path']=str(browser_summary);case['browser_summary_sha256']=sha(browser_summary)
        if case['kind']=='UNIFIED':assert case['family'] in FAMILIES;families.add(case['family'])
    assert all(original_cases.get(name)==identity for name,identity in required_legacy.items()), 'All original21 named cases and both new protocol cases must remain'
    complete=families==FAMILIES and {'EVALUATION','STRATEGY','CAMPAIGN','ACCOUNT','MONTH_HISTORY','INTEGRATION','PERIOD_REPORT','PERIOD_HISTORY','DATA_CONTINUITY','PREDICTION_UNIFIED','STRESS_UNIFIED','FEATURE_UNIFIED','CHANGE_CONTROL'}<=kinds
    if not complete:raise SystemExit('All24 legacy cases plus2 FeatureSet whole-chain browser anchors are required; no tests started')
    sys.path.insert(0,str(ROOT))
    from scripts import release_packages as packages
    a.temp_root.mkdir(parents=True,exist_ok=True);folder=Path(tempfile.mkdtemp(prefix='p-',dir=a.temp_root));checkout=folder/'app';checkout.mkdir();(folder/'tmp').mkdir()
    a.output_dir.mkdir(parents=True)
    record={'status':'RUNNING','scope':'ISOLATED_PACKAGE_BYTES_AND_OFFLINE_CLI_REUSED_LOCKED_ENVIRONMENT',
      'started_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'fresh_dependencies_installed':False,
      'reused_python':str(PYTHON),'independent_virtualenv':False,'api_worker_started':False,'backup_restore_tested':False,'migration_executed':False,'v0_package_upgrade_tested':False,'declared_ledger_migration':'2_TO_4','declared_business_migration':'6_TO_7',
      'harness_sha256':harness_sha256,'source_sha256':source_hash,'freeze_file_sha256':freeze_file_sha256,'runtime_root':str(folder),'input_manifest_sha256':hashlib.sha256(raw).hexdigest(),'requested_full_scope':True,
      'live_enabled':False,'cases':[]}
    write_new(a.output_dir/'inputs.json',inputs)
    try:
        if frozen_source_identity()!=(source_hash,freeze_file_sha256):raise SystemExit('Source/freeze changed before package construction')
        inspection=packages.build_package(ROOT,a.archive,release_id=release_id,application_version=application_version,
            schema_contract=[{'database':n,'read_versions':[2,4] if n=='ledger_shadow.sqlite' else ([6,7] if n=='business.sqlite' else [v]),'write_version':v,'version_basis':'SQLITE_PRAGMA_USER_VERSION'} for n,v in [('artifact_publication.sqlite',0),('business.sqlite',7),('ledger_shadow.sqlite',4),('research_catalog.sqlite',2)]],
            config_contract={'format_version':1,'required_keys':[],'forbidden_keys':[]},
            migrations=[{'registered_id':'comparison-execution-progress-v1','database':'business.sqlite','from_version':6,'to_version':7,'reversible':True},{'registered_id':'ledger-period-reports-v1','database':'ledger_shadow.sqlite','from_version':2,'to_version':4,'reversible':True}])
        assert a.archive.stat().st_blocks*512<=16*1024**2, 'Software ZIP cap16MiB exceeded; archive retained'
        write_new(a.output_dir/'package-inspection.json',inspection)
        assert inspection['manifest']['release_id']==release_id and inspection['manifest']['application_version']==application_version
        record['release_id']=release_id;record['application_version']=application_version
        rows=inspection['manifest']['file_manifest']
        # Compare the full current allowlisted payload inventory, never a stale fixed count.
        expected_payload=set()
        for name in packages.ROOT_FILES|packages.WEB_FILES:
            if (ROOT/name).is_file():expected_payload.add(name)
        for prefix in packages.TREE_ROOTS:
            for directory,subdirs,names in os.walk(ROOT/prefix,followlinks=False):
                subdirs[:]=[d for d in subdirs if d not in {'__pycache__','node_modules','.git','.pytest_cache'}]
                for name in names:
                    if not name.endswith(('.pyc','.pyo','.tsbuildinfo')):expected_payload.add(str((Path(directory)/name).relative_to(ROOT)))
        assert len(rows)==len(expected_payload) and {r['path'] for r in rows}==expected_payload,'Package payload inventory differs'
        assert packages.REQUIRED<=expected_payload
        assert application_version in (ROOT/'README.md').read_text(), 'README version must match release'
        assert all(r['sha256']==sha(ROOT/r['path']) for r in rows)
        assert {'scripts/replay-data-continuity.py','apps/api/data_continuity.py','apps/api/data_continuity_replay.py','scripts/replay-change-control.py','apps/api/change_control.py','apps/api/feature_sets.py','apps/api/feature_expressions.py','apps/api/models.py','apps/api/replay_exports.py'}<=expected_payload
        with zipfile.ZipFile(a.archive) as archive:
            for row in rows:
                name=row['path'];target=checkout/name;assert target.resolve().is_relative_to(checkout)
                content=archive.read(name);assert len(content)==row['size'] and hashlib.sha256(content).hexdigest()==row['sha256']
                assert (ROOT/name).read_bytes()==content,'Source payload changed during packaging'
                target.parent.mkdir(parents=True,exist_ok=True)
                with target.open('xb') as stream:stream.write(content)
                assert sha(target)==row['sha256']
                assert tree_bytes(folder)['allocated_bytes']<=144*1024**2, 'Extracted sources cap144MiB exceeded; files retained'
        env={**os.environ,'PYTHONPATH':str(checkout),'PYTHONNOUSERSITE':'1','PYTHONDONTWRITEBYTECODE':'1',
             'ASHARE_VAR_DIR':str(folder/'unused-runtime'),'TMPDIR':str(folder/'tmp'),'TEMP':str(folder/'tmp'),'TMP':str(folder/'tmp')}
        def package_capacity():
            check_free()
            if a.archive.stat().st_blocks*512>16*1024**2:raise RuntimeError('Software ZIP allocated cap16MiB exceeded')
            if tree_bytes(folder)['allocated_bytes']>144*1024**2:raise RuntimeError('Extracted sources/copied inputs cap144MiB exceeded')
            if tree_bytes(a.output_dir)['allocated_bytes']>80*1024**2:raise RuntimeError('Package results/logs cap80MiB exceeded')
        total_log_bytes=0
        def run(name,command,timeout=600,expected_exit=0):
            nonlocal total_log_bytes
            package_capacity();started=time.monotonic();written=0
            with (a.output_dir/(name+'.log')).open('xb') as log:
                # Inherit the runner process group so its whole-phase stop includes this child.
                child=subprocess.Popen(command,cwd=checkout,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
                selector=selectors.DefaultSelector();selector.register(child.stdout,selectors.EVENT_READ)
                last_capacity=started
                try:
                    while selector.get_map():
                        now=time.monotonic()
                        if now-started>=timeout:raise TimeoutError(f'{name}: {timeout}s wall timeout; partial log retained')
                        if now-last_capacity>=1:
                            package_capacity();last_capacity=now
                        for key,_ in selector.select(timeout=min(0.25,max(0,timeout-(now-started)))):
                            chunk=os.read(key.fileobj.fileno(),65536)
                            if not chunk:
                                selector.unregister(key.fileobj);continue
                            allowance=min(1024**2-written,8*1024**2-total_log_bytes)
                            kept=chunk[:max(0,allowance)]
                            log.write(kept);log.flush();written+=len(kept);total_log_bytes+=len(kept)
                            if len(kept)!=len(chunk):
                                raise RuntimeError(f'{name}: log limit exceeded; bounded prefix retained, output truncated, phase FAIL')
                    remaining=timeout-(time.monotonic()-started)
                    if remaining<=0:raise TimeoutError(f'{name}: wall timeout')
                    child.wait(timeout=remaining)
                except BaseException:
                    if child.poll() is None:
                        child.terminate()
                        try:child.wait(timeout=5)
                        except subprocess.TimeoutExpired:child.kill();child.wait()
                    raise
                finally:
                    selector.close();child.stdout.close()
            package_capacity()
            assert child.returncode==expected_exit,f'{name} failed; preserve its log'
        # This import is checked inside the extracted source, with original venv dependencies.
        probe="""import json,pathlib;from scripts.release_packages import environment_contract
import apps.api.research_evaluation as evaluation
import apps.api.research_strategy_governance as governance
import apps.api.research_campaign as campaign
import apps.api.ledger_lifecycle_replay as account
import apps.api.ledger_monthly_reports as monthly
import apps.api.research_simulation_integration as integration
import apps.api.ledger_period_reports as periods
import apps.api.ledger_account_valuation as valuation
import apps.api.ledger_period_returns as arithmetic
import apps.api.data_continuity_replay as continuity
import apps.api.prediction_protocol as protocol
import apps.api.comparison_stress as stress
import apps.api.change_control as change_control
import apps.api.feature_sets as feature_sets
import apps.api.feature_expressions as feature_expressions
root=pathlib.Path.cwd().resolve()
assert pathlib.Path(evaluation.__file__).resolve().is_relative_to(root)
assert pathlib.Path(governance.__file__).resolve().is_relative_to(root)
assert pathlib.Path(campaign.__file__).resolve().is_relative_to(root)
assert pathlib.Path(account.__file__).resolve().is_relative_to(root)
assert pathlib.Path(monthly.__file__).resolve().is_relative_to(root)
assert pathlib.Path(integration.__file__).resolve().is_relative_to(root)
assert all(pathlib.Path(m.__file__).resolve().is_relative_to(root) for m in (periods,valuation,arithmetic,continuity,protocol,stress,feature_sets,feature_expressions,change_control))
print(json.dumps({'environment_contract':environment_contract((root/'requirements.lock').read_bytes()),'source_isolated':True}))
"""
        run('isolated-import-and-lockeddeps',[str(PYTHON),'-c',probe])
        observed=json.loads((a.output_dir/'isolated-import-and-lockeddeps.log').read_text())
        assert observed['environment_contract']==inspection['manifest']['environment_contract']
        for case in cases:
            assert sha(Path(case['path']))==case['frozen_input_file_sha256'], 'Input changed after validation'
            input_path=folder/(case['name']+'-input.json');shutil.copyfile(case['path'],input_path)
            assert sha(input_path)==case['frozen_input_file_sha256']
            output=a.output_dir/(case['name']+'-result.json')
            if case['kind'] in ('UNIFIED','EVALUATION','PREDICTION_UNIFIED','STRESS_UNIFIED','FEATURE_UNIFIED'):
                script='replay-experiment-bundle.py' if case['kind'] in ('UNIFIED','PREDICTION_UNIFIED','STRESS_UNIFIED','FEATURE_UNIFIED') else 'replay-research-evaluation.py'
                run(case['name'],[str(PYTHON),str(checkout/'scripts'/script),str(input_path),'--expected-sha256',case['expected_sha256'],'--output',str(output)])
                expected='EXACT'
            elif case['kind'] in {'ACCOUNT','MONTH_HISTORY'}:
                run(case['name'],[str(PYTHON),str(checkout/'scripts/replay-account-bundle.py'),str(input_path),'--expected-sha256',case['expected_sha256'],'--output',str(output)])
                expected='VERIFIED_HISTORICAL_ACCOUNTING' if case['kind']=='ACCOUNT' else 'VERIFIED_HISTORICAL_ACCOUNT_MONTH_HISTORY'
            elif case['kind'] in {'PERIOD_REPORT','PERIOD_HISTORY'}:
                run(case['name'],[str(PYTHON),str(checkout/'scripts/replay-account-bundle.py'),str(input_path),'--expected-sha256',case['expected_sha256'],'--output',str(output)])
                expected='VERIFIED_HISTORICAL_PERIOD_REPORT' if case['kind']=='PERIOD_REPORT' else 'VERIFIED_HISTORICAL_PERIOD_REPORT_HISTORY'
            elif case['kind']=='DATA_CONTINUITY':
                run(case['name'],[str(PYTHON),str(checkout/'scripts/replay-data-continuity.py'),str(input_path),'--expected-sha256',case['expected_sha256'],'--output',str(output)])
                expected='EXACT'
            elif case['kind']=='CHANGE_CONTROL':
                run(case['name'],[str(PYTHON),str(checkout/'scripts/replay-change-control.py'),str(input_path),'--expected-sha256',case['expected_sha256'],'--output',str(output)])
                expected='VERIFIED'
            elif case['kind']=='INTEGRATION':
                run(case['name'],[str(PYTHON),str(checkout/'scripts/replay-research-simulation.py'),str(input_path),'--expected-sha256',case['expected_sha256'],'--output',str(output)])
                expected='VERIFIED_HISTORICAL_INTEGRATION'
            elif case['kind']=='CAMPAIGN':
                run(case['name'],[str(PYTHON),str(checkout/'scripts/replay-research-campaign.py'),str(input_path),'--expected-sha256',case['expected_sha256'],'--output',str(output)])
                expected='VERIFIED_HISTORICAL_ACCOUNTING'
            else:
                code="""import json,sys;from pathlib import Path
from apps.api.research_strategy_governance import verify_strategy_history
value=json.loads(Path(sys.argv[1]).read_text());snapshot=value.get('snapshot',value)
r=verify_strategy_history(snapshot,sys.argv[2])
with Path(sys.argv[3]).open('x') as f:json.dump(r,f,ensure_ascii=False,indent=2)
print(json.dumps({'status':r['status'],'scope':'CAPTURED_HISTORY_ONLY_NO_CURRENT_AUTHORITY'}))
sys.exit(0 if r['status']=='VERIFIED' else 1)
"""
                run(case['name'],[str(PYTHON),'-c',code,str(input_path),case['expected_sha256'],str(output)]);expected='VERIFIED'
            result=json.loads(output.read_text());assert result['status']==expected
            if case['kind'] in {'ACCOUNT','MONTH_HISTORY'}:
                assert result['current_authority_restored'] is False and result['live_authorized'] is False
                assert sha(Path(case['anchor_path']))==case['anchor_file_sha256']
                assert sha(Path(case['browser_summary_path']))==case['browser_summary_sha256']
                if case['kind']=='MONTH_HISTORY':assert result['promotion_approved'] is False and result['reports']>=1 and result['observations']>=1
            if case['kind'] in {'PERIOD_REPORT','PERIOD_HISTORY'}:
                assert result['expected_sha256']==case['expected_sha256']
                assert result['current_authority_restored'] is False and result['live_authorized'] is False and result['promotion_approved'] is False
                assert result['benchmark_qualification']=='UNKNOWN' and result['market_permission']=='UNKNOWN'
                assert sha(Path(case['anchor_path']))==case['anchor_file_sha256']
                assert sha(Path(case['browser_summary_path']))==case['browser_summary_sha256']
                if case['kind']=='PERIOD_HISTORY':assert result['supersedes_reference_verified'] is True and result['report_count']>=1
            if case['kind']=='INTEGRATION':
                assert result['current_authority_restored'] is False and result['live_enabled'] is False
                assert result['external_qualification']=='UNKNOWN'
                assert sha(Path(case['anchor_path']))==case['anchor_file_sha256']
                assert sha(Path(case['browser_summary_path']))==case['browser_summary_sha256']
            if case['kind']=='DATA_CONTINUITY':
                assert result['research']['status']=='EXACT' and result['qualification']=='UNKNOWN'
                assert result['live_authorized'] is False and result['research_decision']=='INCONCLUSIVE'
                assert sha(Path(case['anchor_path']))==case['anchor_file_sha256']
                assert sha(Path(case['browser_summary_path']))==case['browser_summary_sha256']
            if case['kind']=='PREDICTION_UNIFIED':
                assert result['whole_experiment_reconstructed'] is False and result['numerical']['status']=='EXACT'
                assert result['live_authorized'] is False and result['research_decision']=='INCONCLUSIVE'
                assert sha(Path(case['anchor_path']))==case['anchor_file_sha256'] and sha(Path(case['browser_summary_path']))==case['browser_summary_sha256']
            if case['kind']=='FEATURE_UNIFIED':
                assert result['numerical']['status']=='EXACT' and result['live_authorized'] is False
                assert result['research_decision']=='INCONCLUSIVE' and result['whole_experiment_reconstructed'] is False
                assert sha(Path(case['anchor_path']))==case['anchor_file_sha256']
                assert sha(Path(case['browser_summary_path']))==case['browser_summary_sha256']
            if case['kind']=='CHANGE_CONTROL':
                assert result['current_authority_restored'] is False and result['live_authorized'] is False and result['promotion_authorized'] is False
                shared_checks={'SOURCE_CONTENT_BINDING','ACTUAL_DIFFERENCES','TYPED_IMPACT_CLOSURE','REVALIDATION_PLAN','EVENT_CHAIN'}
                checks=set(result['checks']);assert shared_checks<=checks and result['external_anchor_matched'] is True
                snapshot=json.loads(json.loads(input_path.read_text())['canonical_snapshot_json'])
                preview=snapshot['request']['content']['preview']
                if case['name']=='change-display':
                    assert preview['journey']=='DISPLAY_REVISION' and preview['classification']['categories']==['COSMETIC']
                    assert snapshot['evidence']==[]
                    assert checks==shared_checks|{'NO_NUMERICAL_EXECUTION_CLAIMED'}
                else:
                    journey,category={'change-calculation':('REPORT_FEE_BASIS','CALCULATION'),'change-decision':('DECISION_VERSION','DECISION')}[case['name']]
                    assert preview['journey']==journey and preview['classification']['categories']==[category]
                    assert snapshot['evidence'], 'B/C require actual numerical revalidation evidence'
                    assert checks==shared_checks|{'NUMERICAL_EVIDENCE_RECOMPUTED'}
                assert sha(Path(case['anchor_path']))==case['anchor_file_sha256'] and sha(Path(case['browser_summary_path']))==case['browser_summary_sha256']
                if case['name']=='change-display':record.update(change_negative(case,folder,a.output_dir,checkout,PYTHON,run,write_new,sha))
            if case['kind']=='STRESS_UNIFIED':
                assert result['numerical']['status']=='EXACT' and result['live_authorized'] is False
                assert result['research_decision']=='INCONCLUSIVE' and result['whole_experiment_reconstructed'] is False
                assert sha(Path(case['anchor_path']))==case['anchor_file_sha256'] and sha(Path(case['browser_summary_path']))==case['browser_summary_sha256']
                negative=a.output_dir/'comparison-stress-wrong-anchor-result.json'
                run('comparison-stress-wrong-anchor',[str(PYTHON),str(checkout/'scripts/replay-experiment-bundle.py'),str(input_path),'--expected-sha256','0'*64,'--output',str(negative)],expected_exit=1)
                assert json.loads(negative.read_text())['status']=='REJECTED'
                forged=json.loads(input_path.read_text());forged['bundle']=json.loads(forged.pop('canonical_bundle_json'))
                forged['bundle']['expected']['execution_stress']['threshold_screen']['overall']='FORGED'
                def content_hash(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
                forged['bundle']['expected_sha256']=content_hash(forged['bundle']['expected'])
                forged['bundle_sha256']=content_hash(forged['bundle'])
                forged_path=folder/'comparison-stress-rehashed-input.json';write_new(forged_path,forged)
                negative2=a.output_dir/'comparison-stress-rehashed-result.json'
                run('comparison-stress-rehashed',[str(PYTHON),str(checkout/'scripts/replay-experiment-bundle.py'),str(forged_path),'--expected-sha256',forged['bundle_sha256'],'--output',str(negative2)],expected_exit=1)
                bad=json.loads(negative2.read_text());assert bad['status']=='DIFFERENT' and bad['numerical']['status']=='DIFFERENT'
                record['stress_negative_cases']=[{'name':'wrong-anchor','status':'REJECTED','result_sha256':sha(negative)}, {'name':'self-rehashed-threshold','status':'DIFFERENT','result_sha256':sha(negative2),'input_sha256':sha(forged_path)}]
            if case['kind']=='CAMPAIGN':
                assert result['current_authority_restored'] is False and result['live_authorized'] is False
                assert result['original_experiment_reexecuted'] is False and result['decision']=='INCONCLUSIVE'
                assert result['summary']['hypothesis_count']==2 and result['summary']['used']['logical_runs']==1
                assert len(result['summary']['members'])==2
            record['cases'].append({'name':case['name'],'kind':case['kind'],'family':case.get('family'),'status':result['status'],
                'input_scope':case.get('input_scope'),'log_sha256':sha(a.output_dir/(case['name']+'.log')),'input_file_sha256':sha(input_path),'expected_sha256':case['expected_sha256'],'anchor_origin':case['anchor_origin'],'result_sha256':sha(output),'anchor_file_sha256':case.get('anchor_file_sha256'),'browser_summary_sha256':case.get('browser_summary_sha256')})
        # Recheck all preserved inputs and current package bytes; historical inputs are not historical pass claims.
        assert all(sha(ROOT/name)==expected for name,expected in evidence_bytes.items()), 'Prepared evidence changed during execution'
        assert all(sha(ROOT/r['path'])==r['sha256'] and sha(checkout/r['path'])==r['sha256'] for r in rows)
        if frozen_source_identity()!=(source_hash,freeze_file_sha256):raise SystemExit('Source/freeze changed during package execution')
        assert built['files']=={str(p.relative_to(ROOT)):sha(p) for p in walk(ROOT/'apps/web/dist')}
        assert sha(Path(__file__))==harness_sha256, 'Harness changed during execution'
        assert len(record['cases'])==29 and len(record['stress_negative_cases'])==2 and len(record['change_negative_cases'])==2 and record['registered_positive_control']['status']=='VERIFIED'
        record.update(status='PASS',positive_cases=29,negative_cases=4,additional_registered_positive_controls=1,change_control_abc_verified=True,feature_set_chain_verified=True,archive_sha256=sha(a.archive),payload_count=len(rows),
                      payload_bytes=sum(r['size'] for r in rows),six_family_verified=families==FAMILIES,
                      derived_evaluation_verified='EVALUATION' in kinds,strategy_snapshot_verified='STRATEGY' in kinds,campaign_history_verified='CAMPAIGN' in kinds,account_history_verified='ACCOUNT' in kinds,monthly_history_verified='MONTH_HISTORY' in kinds,original_18_cases_preserved=True,original_20_cases_preserved=True,original_21_cases_preserved=True,prerun_model_and_wf_verified=all(any(c['name']==n and c['status']=='EXACT' for c in record['cases']) for n in ('prerun-model','prerun-walkforward')),data_continuity_verified='DATA_CONTINUITY' in kinds,period_report_verified='PERIOD_REPORT' in kinds,period_history_verified='PERIOD_HISTORY' in kinds,integration_history_verified='INTEGRATION' in kinds)
    except BaseException as exc:
        record.update(status='FAIL',error_type=type(exc).__name__,error=str(exc)[:1000]);raise
    finally:
        record['finished_at']=datetime.datetime.now(datetime.timezone.utc).isoformat();record['free_tmp_bytes']=shutil.disk_usage('/tmp').free
        write_new(a.output_dir/'package-result.json',record)
    print(json.dumps({k:record[k] for k in ('status','payload_count','six_family_verified','derived_evaluation_verified','strategy_snapshot_verified','campaign_history_verified','account_history_verified','monthly_history_verified','integration_history_verified')}))
if __name__=='__main__':main()
