import csv
import io
import json
import hashlib
import importlib.util
from pathlib import Path
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
import pytest
from apps.api.reference_csv import HEADERS, ReferenceCSVError, convert, convert_directory
from apps.api.reference_data import ReferenceImport

ROOT=Path(__file__).resolve().parents[1]


def fixture():
    return {n:(ROOT/'examples/reference-csv-synthetic'/n).read_bytes() for n in HEADERS}


def table(raws,name,edit):
    rows=list(csv.reader(io.StringIO(raws[name].decode('utf-8'))))
    edit(rows)
    out=io.StringIO(newline='');csv.writer(out).writerows(rows);raws[name]=out.getvalue().encode()


def test_bom_hash_and_complete_contract():
    raws=fixture();raws['source.csv']=b'\xef\xbb\xbf'+raws['source.csv']
    value,hashes=convert(raws)
    ReferenceImport.model_validate(value)
    assert len(value['calendar'])==8
    assert hashes=={n:hashlib.sha256(r).hexdigest() for n,r in raws.items()}
    assert all(h in value['source_document'] for h in hashes.values())
    assert value['instruments'][0]['name_history'][0]['available_at']=='2000-01-01T00:00:00Z' or value['instruments'][0]['name_history'][0]['available_at']=='1999-12-31T16:00:00Z'


@pytest.mark.parametrize('kind', ['missing','extra','duplicate','empty','unknown_id','overlap','missing_day','duplicate_day','encoding','boolean','timezone','short_code','empty_license'])
def test_fail_closed(kind):
    r=fixture()
    if kind=='missing':table(r,'calendar.csv',lambda a:[row.pop(0) for row in a])
    elif kind=='extra':table(r,'source.csv',lambda a:[row.append('PRIVATE_UNKNOWN_COLUMN') for row in a])
    elif kind=='duplicate':table(r,'calendar.csv',lambda a:a[0].__setitem__(0,a[0][1]))
    elif kind=='empty':table(r,'history.csv',lambda a:a[1].__setitem__(5,''))
    elif kind=='unknown_id':table(r,'history.csv',lambda a:a[1].__setitem__(0,'ins_UNKNOWN'))
    elif kind=='overlap':table(r,'history.csv',lambda a:a.append(a[1][:]))
    elif kind=='missing_day':table(r,'calendar.csv',lambda a:a.pop())
    elif kind=='duplicate_day':table(r,'calendar.csv',lambda a:a.append(a[1][:]))
    elif kind=='encoding':r['source.csv']=r['source.csv'].decode().encode('gbk')
    elif kind=='boolean':table(r,'calendar.csv',lambda a:a[1].__setitem__(2,'1'))
    elif kind=='timezone':table(r,'history.csv',lambda a:a[1].__setitem__(5,'2025-01-01T00:00:00'))
    elif kind=='short_code':table(r,'instruments.csv',lambda a:a[1].__setitem__(2,'1'))
    elif kind=='empty_license':table(r,'source.csv',lambda a:a[1].__setitem__(3,' '))
    with pytest.raises(ReferenceCSVError) as error:convert(r)
    assert 'PRIVATE_UNKNOWN_COLUMN' not in error.value.message()


def test_concurrent_output_and_preserved_input(tmp_path):
    source=ROOT/'examples/reference-csv-synthetic';out=tmp_path/'out.json';before=fixture()
    def attempt(_):
        try:convert_directory(source,out);return True
        except FileExistsError:return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt,range(2)))==[False,True]
    assert fixture()==before
    original=out.read_bytes()
    with pytest.raises(FileExistsError):convert_directory(source,out)
    assert out.read_bytes()==original


def test_cli_error_without_output(tmp_path):
    directory=tmp_path/'inputs';directory.mkdir()
    for n,raw in fixture().items():(directory/n).write_bytes(raw)
    (directory/'calendar.csv').write_bytes(b'PRIVATE_ACCOUNT_SECRET\n')
    out=tmp_path/'out.json'
    r=subprocess.run([sys.executable,str(ROOT/'scripts/prepare-reference.py'),'csv','--directory',str(directory),'--output',str(out)],capture_output=True,text=True)
    assert r.returncode==2 and not out.exists()
    assert 'PRIVATE_ACCOUNT_SECRET' not in r.stdout+r.stderr
    assert '列名' in r.stdout


def test_gui_cancel_convert_and_retry(monkeypatch,tmp_path):
    import tkinter.filedialog
    spec=importlib.util.spec_from_file_location('history_csv_ui',ROOT/'scripts/history-research-gui.py')
    ui=importlib.util.module_from_spec(spec);spec.loader.exec_module(ui)
    class Variable:
        value=''
        def set(self,value):self.value=value
    class Flow:active=None
    class Window:
        flow=Flow();root=None;variables={'reference':Variable()};status=Variable()
    w=Window()
    monkeypatch.setattr(tkinter.filedialog,'askdirectory',lambda **k:'')
    ui.HistoryWindow.convert_reference_csv(w)
    assert not w.variables['reference'].value
    monkeypatch.setattr(tkinter.filedialog,'askdirectory',lambda **k:str(ROOT/'examples/reference-csv-synthetic'))
    out=tmp_path/'out.json'
    monkeypatch.setattr(tkinter.filedialog,'asksaveasfilename',lambda **k:str(out))
    ui.HistoryWindow.convert_reference_csv(w);first=out.read_bytes()
    assert w.variables['reference'].value==str(out) and '已转换' in w.status.value
    ui.HistoryWindow.convert_reference_csv(w)
    assert out.read_bytes()==first and '未导出' in w.status.value


def test_gui_conversion_revokes_confirmation_with_real_tcl_trace(monkeypatch,tmp_path):
    import tkinter as tk
    import tkinter.filedialog
    spec=importlib.util.spec_from_file_location('history_csv_trace',ROOT/'scripts/history-research-gui.py')
    ui=importlib.util.module_from_spec(spec);spec.loader.exec_module(ui)
    interpreter=tk.Tcl()
    class Flow:active=None
    class Window:root=None;flow=Flow();completed=None
    w=Window();w.variables={'reference':tk.StringVar(interpreter),'declaration':tk.StringVar(interpreter,value='old-declaration.json')}
    w.confirmed=tk.BooleanVar(interpreter,value=True);w.status=tk.StringVar(interpreter)
    w.variables['reference'].trace_add('write',lambda *args:ui.HistoryWindow.changed(w,*args))
    monkeypatch.setattr(tkinter.filedialog,'askdirectory',lambda **k:str(ROOT/'examples/reference-csv-synthetic'))
    monkeypatch.setattr(tkinter.filedialog,'asksaveasfilename',lambda **k:str(tmp_path/'out.json'))
    ui.HistoryWindow.convert_reference_csv(w)
    assert not w.confirmed.get()
    assert w.variables['declaration'].get()=='old-declaration.json'


def test_exact_instant_and_leading_zero_preserved():
    r=fixture()
    table(r,'instruments.csv',lambda a:(a[1].__setitem__(1,'SZ'),a[1].__setitem__(2,'000001')))
    value,_=convert(r)
    assert value['instruments'][0]['local_code']=='000001'
    assert value['instruments'][0]['name_history'][0]['available_at']=='1999-12-31T16:00:00Z'
