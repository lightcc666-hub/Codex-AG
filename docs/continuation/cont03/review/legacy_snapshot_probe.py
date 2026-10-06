"""Reopen a snapshot produced by original delivered data.py; isolated temp storage."""
from pathlib import Path
import datetime
import hashlib
import json
import sys
import tempfile
import types
import zipfile

ROOT=Path(__file__).resolve().parents[4]
sys.path.insert(0,str(ROOT))
from apps.api.core import init_core
from apps.api.main import create_app
from apps.api import data

archive=Path('/workspace/attachments/00fdfdcd-b21c-4669-969e-25095332f0a0/A股量化交易Agent系统-研究版.zip')
member='ashare-research-system/apps/api/data.py'
started=datetime.datetime.now(datetime.timezone.utc).isoformat()
with zipfile.ZipFile(archive) as handle:
    original=handle.read(member)
legacy=types.ModuleType('apps.api._independent_delivered_data')
legacy.__package__='apps.api'
legacy.__file__=str(archive)+'/'+member
sys.modules[legacy.__name__]=legacy
exec(compile(original,legacy.__file__,'exec'),legacy.__dict__)
payload={'name':'Independent legacy fixture','source':'synthetic-original-version','license':'Synthetic offline test only','synthetic':True,
    'rows':[{'symbol':'SH.600000','date':'2025-01-02','open':'10.00','high':'11.00','low':'9.50','close':'10.50','volume':100000,
        'available_at':'2025-01-02T15:05:00+08:00','ingested_at':'2025-01-03T08:00:00+08:00'}]}
with tempfile.TemporaryDirectory(prefix='ashare-legacy-probe-') as folder:
    var=Path(folder)
    init_core(var);legacy.init_storage(var)
    request=types.SimpleNamespace(app=types.SimpleNamespace(state=types.SimpleNamespace(var_dir=var)))
    prior=legacy.publish_dataset(request,legacy.DatasetImport.model_validate(payload))
    assert prior['schema_version']=='daily-bar-v1'
    prior_file=hashlib.sha256((var/prior['path']).read_bytes()).hexdigest()
    # Current initialization adds new tables while retaining original stored metadata.
    app=create_app(var)
    meta=data.get_dataset_manifest(var,prior['id'])
    rows=data.load_rows(var,prior['id'])
    assert meta['id']==prior['id'] and meta['schema_version']=='daily-bar-v1'
    assert rows[0]['volume']==100000 and rows[0]['close']=='10.500000'
    assert 'amount_cny' not in rows[0], 'Legacy missing amount must not silently become zero'
    newer_request=types.SimpleNamespace(app=app)
    repeated=data.publish_dataset(newer_request,data.DatasetImport.model_validate(payload))
    assert repeated['id']==prior['id'] and repeated['duplicate'] is True
    assert hashlib.sha256((var/prior['path']).read_bytes()).hexdigest()==prior_file
    result={'status':'PASS','reviewer':'/root/baseline_review','started_at':started,'finished_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'source_archive_sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'original_member':member,
        'original_data_py_sha256':hashlib.sha256(original).hexdigest(),'current_data_py_sha256':hashlib.sha256(Path(data.__file__).read_bytes()).hexdigest(),
        'legacy_dataset_id':prior['id'],'legacy_parquet_sha256':prior_file,'checks':['original-v1 fixture','current app reinitialization','legacy metadata/rows readable','missing amount remains missing','repeat import same identity and duplicate','original parquet bytes unchanged'],
        'limits':['one synthetic legacy daily snapshot','original data module uses current locked dependencies/core storage','not arbitrary database migration or Windows validation']}
print(json.dumps(result,indent=2))
