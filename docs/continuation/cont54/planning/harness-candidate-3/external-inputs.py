"""Write new hash inventory and freeze metadata argv, never run acceptance."""
import argparse,json
from pathlib import Path
from external_inputs import ROOT,build,verify,observe_lexical
p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args()
name=str(a.output.absolute().relative_to(ROOT))
if not observe_lexical(name) or not name.startswith('docs/continuation/cont54/planning/'):raise ValueError('CONT54 planning path required')
value=build();value['metadata_args']=[part for n,v in value['observations'].items() if v['state']=='FILE' for part in ('--metadata',n)]+['--metadata',name]
with (ROOT/name).open('x') as stream:json.dump(value,stream,ensure_ascii=False,indent=2);stream.write('\n')
verify(ROOT/name)
print(json.dumps({'output':name,**value['summary']}))
