"""Independent exact-field comparison; not included as additional pytest count."""
import copy
import hashlib
import json
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[4]
sys.path.insert(0,str(ROOT))
from tests.test_cont18_independent import stress_fixture
from apps.api.walkforward_portfolio_engine import simulate_walkforward_portfolio
from apps.api.research_stress import _compact_arm
from apps.api.core import digest

inputs=stress_fixture();inputs.pop('spec')
original=simulate_walkforward_portfolio(**inputs)
before=copy.deepcopy(original)
compact=_compact_arm(original)
assert original==before
assert compact['boundaries']==compact['report']['rebalance_events']
targets=0
for full,reduced in zip(original['report']['rebalance_events'],compact['report']['rebalance_events'],strict=True):
    expected=copy.deepcopy(full)
    if 'target' in expected:
        targets+=1
        target=expected.pop('target')
        expected.update(target_sha256=digest(target),target_detail='REBUILD_FROM_FROZEN_INPUTS')
    assert reduced==expected
restored=copy.deepcopy(compact)
restored.pop('evidence_detail')
restored['boundaries']=original['boundaries']
restored['report']['rebalance_events']=original['report']['rebalance_events']
assert restored==original and targets>0
manifest=json.loads((ROOT/'docs/continuation/cont18/planning/final-source.json').read_text())
assert all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==h for p,h in manifest['files'].items())
print(json.dumps({'status':'PASS','targets_verified':targets,'all_other_fields_exact':True,
                  'input_untouched':True,'source_sha256':manifest['source_sha256']}))
