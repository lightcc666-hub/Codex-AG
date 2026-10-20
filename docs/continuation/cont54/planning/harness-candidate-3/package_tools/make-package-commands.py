"""Create only the argv manifest for the coordinator to freeze; never execute phases."""
import argparse,json,re
from pathlib import Path
TOOLS=Path(__file__).resolve().parent
ROOT=Path('/workspace/Codex-AG')
PY='/workspace/cont52-venv/bin/python'
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--attempt',required=True);p.add_argument('--freeze',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    if a.attempt!='candidate-3':raise ValueError('Only approved candidate-3 package')
    freeze=a.freeze.resolve();output=a.output.resolve()
    if not freeze.is_relative_to(ROOT/'docs/continuation/cont54/planning') or not output.is_relative_to(ROOT/'docs/continuation/cont54/planning'):raise ValueError('CONT54 planning paths required')
    final=ROOT/'docs/continuation/cont54/evidence'/a.attempt/'round-4'
    work=Path('/workspace/cont54-runs')/a.attempt/'package'
    commands=[
        [PY,str(TOOLS/'export-current-package-inputs.py'),'--freeze',str(freeze),'--final-round',str(final),'--runtime',str(work/'api-exports'),'--execute'],
        [PY,str(TOOLS/'prepare-final-package-inputs.py'),'--freeze',str(freeze),'--final-round',str(final),'--output',str(final/'trusted-package-inputs.json'),'--execute'],
        [PY,str(TOOLS/'package-exercise.py'),str(final/'cont54-software.zip'),'--freeze',str(freeze),'--inputs',str(final/'trusted-package-inputs.json'),'--output-dir',str(final/'package-exercise'),'--temp-root',str(work/'extracted'),'--execute']]
    with output.open('x') as f:json.dump(commands,f,indent=2);f.write('\n')
    print(json.dumps({'status':'COMMANDS_WRITTEN_NOT_EXECUTED','output':str(output),'positive_cases':29,'negative_cases':4,'additional_registered_positive_controls':1}))
if __name__=='__main__':main()
