"""Tiny explicit smoke command; writes one new file under the supervised TMPDIR."""
from pathlib import Path
import json,os,tempfile,sys
root=Path('/workspace/cont54-runs').resolve()
expected=Path(os.environ['TMPDIR'])
assert expected.is_dir() and expected.resolve().is_relative_to(root)
assert Path(tempfile.gettempdir()).resolve()==expected.resolve()
assert os.environ['TMP']==os.environ['TEMP']==str(expected)
assert Path(sys.executable).resolve()==Path('/workspace/cont52-venv/bin/python').resolve()
path=expected/'path-selfcheck.txt'
with path.open('x') as stream:stream.write('CONT53 supervised temporary path verified\n')
print(json.dumps({'status':'PASS','tmpdir':str(expected),'retained_file':str(path),'scope':'Path and runner smoke only; no product acceptance'}))
