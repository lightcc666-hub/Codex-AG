import sys,json
sys.path[:0]=['/workspace/Codex-AG-action-pit','/workspace/Codex-AG-action-pit/tests']
from tests.test_shadow_action_timeline import setup,revision
from tests.test_shadow_engine import step
from apps.api.core import digest
f,rows=setup();revision(f,'2025-01-07T14:30:00+08:00',cash='2')
s=None
for day in ('2025-01-06','2025-01-07','2025-01-08','2025-01-09'):s=step(f,rows,day,s)
print(json.dumps({'state':digest(s),'ledger':digest(s['canonical_ledger']),'batches':digest(s['accepted_batches']),'real_days':s['effective_forward_days']}))
