"""Assemble 15 retained CONT46 inputs plus this final browser's two actual downloads.
No services/tests/collection. Default is plan only. --execute requires completed
candidate-2-resumed browser evidence; never substitutes an older browser attempt.
"""
from pathlib import Path
import argparse
import datetime
import hashlib
import json

ROOT = Path('/workspace/Codex-AG')
OLD = ROOT/'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/trusted-inputs.json'
ROUND = ROOT/'docs/continuation/cont47/evidence/candidate-2-resumed/round-4'
BROWSER = ROUND/'browser'
OUTPUT = ROUND/'trusted-package-inputs.json'
# Replaced during authoring with retained byte identities, not semantic anchors.
RETAINED_BYTES = {'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/trusted-inputs.json': '291f44d95ea0edaab689a2aff808dae5daeb3c88ea6deb2be9d1784614316227', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/rule_baseline-unified.json': 'c157d0a73df86f006731388c89e3fb7044460655b5325e66b65ab96a2a5f0dc4', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/rule_baseline-evaluation.json': '71c8b29ad0492b939a4d996d2259818a3b119331543a4aabfb3e42713d40e57a', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/strategy-history.json': '4b1053026bd34c76e321c6ce50726d521293219847a14c0922212ca76fd7481d', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/governed-rule-evaluation.json': '1057aeda9ccbfb34b862fc2ee631ce70888ff90569ce94ee0cd3c9a86551bba0', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/model-unified.json': 'cc84d7a038d1f10ac4155f3b77bdbeea513ffc37a84dc80d099b13bdb0b09def', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/model-evaluation.json': '01c22dcb8cc50ce04da3cf46d669ae07f7ec4d4b2d1bd97a38797c36e7f533c1', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/portfolio-unified.json': '7f4de8c7779919bea3a486e66dbb9dcabe30390da959155623b5ecc64ee779b4', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/portfolio-evaluation.json': 'd6bd2f4527b3b7a9e9884842c5d538af4d1aea8b7e09a882470b12dddbc443cf', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/comparison-unified.json': '993333a1aa561ebeb0fb214c9e7afcac9d9c83f33f95293707a5131fa6f0838d', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/comparison-evaluation.json': 'b5eca309d3cbad54189efe19926faad8ff8ad54ac21202979dc6dfeaca84d909', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/walkforward-unified.json': '50a0f9357e9e74ac33778577cf0c9fdd25983b92ef279fb33b79f653ecfd7f34', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/walkforward-evaluation.json': '09bb66b2ba8f97f51b04bc301cf74e79a1fc083d6c4093e4ee5f13445344042b', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/period_report-unified.json': 'ce8b255861057b167c6d9b7d08e089e491ef5c51db319ae16b8916e27419408e', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/period_report-evaluation.json': '9db271b9369110476af842c9e8862cf6d2e811bbcfd960d1c5b2497e78bc2d15', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/campaign-history.json': '1180504188061dbd7ff1b6289edc75798a2aa8d036f1966aaf6bf556e010e4d3'}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(condition, message):
    if not condition:
        raise SystemExit(message)


def read(path, limit=32*1024**2):
    check(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(ROOT), 'Missing or unsafe input: '+str(path))
    check(path.stat().st_size <= limit, 'Oversize input: '+str(path))
    return json.loads(path.read_text(encoding='utf-8'))


def canonical_identity(value, expected):
    key = 'bundle' if 'bundle' in value else 'snapshot'
    canonical = json.dumps(value[key],ensure_ascii=False,sort_keys=True,separators=(',',':'))
    check(value['canonical_'+key+'_json'] == canonical, 'Canonical envelope differs from payload')
    check(hashlib.sha256(canonical.encode()).hexdigest() == expected, 'Semantic canonical digest differs from independent anchor')
    embedded = value.get('bundle_sha256') if key == 'bundle' else value.get('expected_sha256',value.get('sha256'))
    check(embedded == expected, 'Embedded digest inconsistent with independent anchor')
    return value[key]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute',action='store_true')
    args = parser.parse_args()
    if not args.execute:
        print(json.dumps({'status':'PLAN_NOT_RUN','legacy_manifest':str(OLD),'required_browser':str(BROWSER),'output':str(OUTPUT)}))
        return
    check(not OUTPUT.exists() and not OUTPUT.is_symlink(), 'Output exists; retain it, no overwrite')
    for name, expected_bytes in RETAINED_BYTES.items():
        path = ROOT/name
        read(path)
        check(sha(path) == expected_bytes, 'Retained evidence bytes changed: '+name)
    original = read(OLD,1024**2)
    cases = original['cases']
    check(len(cases) == 15 and len({c['name'] for c in cases}) == 15, 'Require original 15 unique cases')
    for case in cases:
        value = read(Path(case['path']))
        canonical_identity(value,case['expected_sha256'])
        case['retained_input_file_sha256'] = sha(Path(case['path']))
        case['input_scope'] = 'RETAINED_CONT46_HISTORICAL_INPUT_REVERIFIED_BY_CURRENT_PACKAGE_NOT_CURRENT_GENERATION'
    coordinator = read(ROUND/'final-browser-coordinator.json')
    execution = read(ROUND/'final-browser.json')
    check(coordinator.get('status') == 'PASS' and coordinator.get('exit_code') == 0 and coordinator.get('finished_at'), 'Final browser not completed PASS')
    check(execution.get('exit_code') == 0 and execution.get('finished_at'), 'Final browser command not completed')
    check(execution['source_sha256'] == coordinator['source_sha256'], 'Browser source identity differs')
    check(execution['log_sha256'] == sha(ROUND/'final-browser.log'), 'Final browser log changed')
    check(all(coordinator.get(k) is True for k in ('source_unchanged','payload_unchanged','historical_unchanged')), 'Final browser freeze checks not passed')
    summary = read(BROWSER/'cont47-browser-summary.json')
    check(summary.get('status') == 'PASS' and summary.get('actual_backend') is True and summary.get('synthetic') is True, 'Require this actual final browser journey')
    observed = {}
    for kind, name, download, anchor_name in [
        ('ACCOUNT','account-history','cont47-account-history.json','cont47-account-external-anchor.json'),
        ('MONTH_HISTORY','monthly-history','cont47-monthly-history.json','cont47-monthly-history-external-anchor.json')]:
        path = BROWSER/download
        anchor_path = BROWSER/anchor_name
        anchor = read(anchor_path,65536)
        check(anchor.get('origin') == 'AUTHENTICATED_EXPORT_RESPONSE', 'Anchor is not independently captured export response')
        expected = anchor['sha256']
        check(isinstance(expected,str) and len(expected) == 64 and all(c in '0123456789abcdef' for c in expected), 'Invalid anchor')
        snapshot = canonical_identity(read(path,16*1024**2),expected)
        account = snapshot['account']['id'] if kind == 'ACCOUNT' else snapshot['account_id']
        check(account == summary['account_id'], 'Download does not belong to final browser account')
        if kind == 'MONTH_HISTORY':
            check(snapshot['format_version'] == 'local-account-month-history-v1' and snapshot['reports'] and snapshot['observations'], 'Require complete monthly history including observations')
        cases.append({'name':name,'kind':kind,'path':str(path),'expected_sha256':expected,
                      'anchor_origin':'CANDIDATE_2_RESUMED_FINAL_BROWSER_AUTHENTICATED_EXPORT_RESPONSE',
                      'anchor_path':str(anchor_path),'input_scope':'CURRENT_FINAL_BROWSER_ACTUAL_DOWNLOAD'})
        for evidence in (path,anchor_path):
            observed[str(evidence.relative_to(ROOT))] = sha(evidence)
    check(len(cases) == 17 and len({c['name'] for c in cases}) == 17, 'Expected exactly 17 unique cases')
    for evidence in (ROUND/'final-browser-coordinator.json',ROUND/'final-browser.json',ROUND/'final-browser.log',BROWSER/'cont47-browser-summary.json'):
        observed[str(evidence.relative_to(ROOT))] = sha(evidence)
    value = {'schema_version':1,'prepared_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
             'status':'INPUTS_PREPARED_NOT_PACKAGE_EXECUTED','cases':cases,
             'legacy_manifest_sha256':sha(OLD),'retained_file_bytes':RETAINED_BYTES,
             'final_browser_evidence_bytes':observed,'source_sha256':execution['source_sha256'],
             'anchor_semantics':'expected_sha256 hashes canonical bundle/snapshot, never the pretty-printed JSON file; file-byte hashes are separate preservation checks',
             'coverage':'15 retained legacy semantic inputs plus 2 current final-browser account/history downloads; all require isolated current-package execution'}
    check(all(sha(ROOT/n) == h for n,h in {**RETAINED_BYTES,**observed}.items()), 'Evidence changed during manifest assembly')
    with OUTPUT.open('x',encoding='utf-8') as stream:
        json.dump(value,stream,ensure_ascii=False,indent=2)
        stream.write('\n')
    print(json.dumps({'status':value['status'],'cases':17,'output':str(OUTPUT),'sha256':sha(OUTPUT)}))


if __name__ == '__main__':
    main()
