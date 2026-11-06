import importlib.util
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import pytest
from apps.api.reference_preparation import template, save_template, check

ROOT = Path(__file__).resolve().parents[1]


def test_calendar_complete_unknown_facts():
    draft=template('2024-02-28','2024-03-02','SH.600000,SZ.000001')
    assert len(draft['calendar'])==8
    assert {r['date'] for r in draft['calendar']}=={'2024-02-28','2024-02-29','2024-03-01','2024-03-02'}
    assert all(r['is_open'] is None and r['available_at'] is None for r in draft['calendar'])
    assert draft['license'] is None and draft['instruments'][0]['listed_at'] is None
    result=check(json.dumps(draft).encode())
    assert not result['valid_structure'] and not result['license_authorized']


@pytest.mark.parametrize('start,end,symbols', [
    ('2025-01-02','2025-01-01','SH.600000'),
    ('2000-01-01','2025-01-01','SH.600000'),
    ('2025-01-01','2025-01-02','SH.600000,SH.600000'),
    ('2025-01-01','2025-01-02','SZ.600000'),
    ('2025-01-01','2025-01-02','SH600000'),
    ('2025-01-01','2025-01-02','SH.688001'),
])
def test_invalid_scope(start,end,symbols):
    with pytest.raises(ValueError):template(start,end,symbols)


def test_concurrent_new_output_one_winner(tmp_path):
    out=tmp_path/'模板.json'
    def attempt(_):
        try:save_template(out,'2025-01-06','2025-01-09','SH.600000');return True
        except FileExistsError:return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt,range(2)))==[False,True]
    first=out.read_bytes()
    with pytest.raises(FileExistsError):save_template(out,'2025-01-06','2025-01-09','SZ.000001')
    assert out.read_bytes()==first


def test_cli_and_no_sensitive_error(tmp_path):
    out=tmp_path/'draft.json'
    run=lambda *args:subprocess.run([sys.executable,str(ROOT/'scripts/prepare-reference.py'),*args],capture_output=True,text=True)
    assert run('template','--start','2025-01-06','--end','2025-01-09','--symbols','SH.600000','--output',str(out)).returncode==0
    result=run('check','--input',str(out))
    assert result.returncode==2 and not json.loads(result.stdout)['valid_structure']
    secret='PRIVATE_SOURCE_NOT_FOR_ERROR'
    draft=json.loads(out.read_text());draft['calendar'][0][secret]=secret
    assert secret not in json.dumps(check(json.dumps(draft).encode()))
    out.write_text('{"source":1,"source":2}')
    assert run('check','--input',str(out)).returncode==2


def test_gui_cancel(monkeypatch):
    import tkinter.simpledialog
    spec=importlib.util.spec_from_file_location('history_gui',ROOT/'scripts/history-research-gui.py')
    ui=importlib.util.module_from_spec(spec);spec.loader.exec_module(ui)
    monkeypatch.setattr(tkinter.simpledialog,'askstring',lambda *a,**k:None)
    class Flow:active=None
    class Window:flow=Flow();root=None
    ui.HistoryWindow.reference_template(Window())


def test_gui_save_cancel_success_and_existing_retry(monkeypatch,tmp_path):
    import tkinter.simpledialog
    import tkinter.filedialog
    import tkinter.messagebox
    spec=importlib.util.spec_from_file_location('history_gui_save',ROOT/'scripts/history-research-gui.py')
    ui=importlib.util.module_from_spec(spec);spec.loader.exec_module(ui)
    class Flow:active=None
    class Status:
        value=''
        def set(self,value):self.value=value
    class Window:flow=Flow();root=None;status=Status()
    window=Window();out=tmp_path/'draft.json'
    def run(destination):
        values=iter(['2025-01-06','2025-01-09','SH.600000'])
        monkeypatch.setattr(tkinter.simpledialog,'askstring',lambda *a,**k:next(values))
        monkeypatch.setattr(tkinter.filedialog,'asksaveasfilename',lambda **k:destination)
        monkeypatch.setattr(tkinter.messagebox,'showinfo',lambda *a,**k:None)
        ui.HistoryWindow.reference_template(window)
    run('')
    assert not out.exists()
    run(str(out));original=out.read_bytes()
    assert '已生成待填写模板' in window.status.value
    run(str(out))
    assert out.read_bytes()==original and '模板未生成' in window.status.value
    second=tmp_path/'retry.json';run(str(second));assert second.exists()


def test_gui_check_draft_without_permission(monkeypatch,tmp_path):
    spec=importlib.util.spec_from_file_location('history_gui_check',ROOT/'scripts/history-research-gui.py')
    ui=importlib.util.module_from_spec(spec);spec.loader.exec_module(ui)
    out=tmp_path/'draft.json';save_template(out,'2025-01-06','2025-01-09','SH.600000')
    class Variable:
        def get(self):return str(out)
    class Status:
        value=''
        def set(self,value):self.value=value
    class Flow:active=None
    class Window:flow=Flow();variables={'reference':Variable()};status=Status()
    window=Window();ui.HistoryWindow.check_reference(window)
    assert '待修正' in window.status.value
