import builtins
import importlib.util
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]


def gui():
    spec=importlib.util.spec_from_file_location('desktop_startup_test',ROOT/'scripts/history-research-gui.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


def test_actual_missing_dependencies_no_traceback_or_runtime(tmp_path):
    result=subprocess.run([sys.executable,'-S',str(ROOT/'scripts/history-research-gui.py'),'--check'],
        env={**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'unused'),'PYTHONDONTWRITEBYTECODE':'1'},capture_output=True,text=True)
    assert result.returncode==2
    assert '桌面启动被阻断' in result.stdout and 'Traceback' not in result.stdout+result.stderr
    assert not (tmp_path/'unused').exists()


def test_actual_readonly_check_no_display_needed(tmp_path):
    result=subprocess.run([sys.executable,str(ROOT/'scripts/history-research-gui.py'),'--check'],
        env={**os.environ,'DISPLAY':'','ASHARE_VAR_DIR':str(tmp_path/'unused'),'PYTHONDONTWRITEBYTECODE':'1'},
        capture_output=True,text=True)
    assert result.returncode==0,result.stdout+result.stderr
    assert 'DESKTOP_PREREQUISITES_PRESENT' in result.stdout and '未验证窗口' in result.stdout
    assert not (tmp_path/'unused').exists()


def test_check_never_constructs_tk(monkeypatch):
    import tkinter
    module=gui()
    monkeypatch.setattr(tkinter,'Tk',lambda:(_ for _ in ()).throw(AssertionError('must not open')))
    assert module.main(['--check'])==0


def test_missing_tk_has_specific_guidance(monkeypatch,capsys):
    module=gui();original=builtins.__import__
    def no_tk(name,*args,**kwargs):
        if name=='tkinter':raise ImportError('PRIVATE_NATIVE_PATH')
        return original(name,*args,**kwargs)
    monkeypatch.setattr(builtins,'__import__',no_tk)
    assert module.main(['--check'])==2
    output=capsys.readouterr().out
    assert 'TK_UNAVAILABLE' in output and 'PRIVATE_NATIVE_PATH' not in output


def test_import_failure_blocks_before_window(monkeypatch):
    module=gui()
    monkeypatch.setattr(module,'ENGINE_IMPORT_READY',False)
    assert module.main(['--check'])==2


def test_failed_window_construction_is_controlled(monkeypatch,capsys):
    import tkinter
    module=gui();monkeypatch.setattr(module,'desktop_check',lambda:True)
    monkeypatch.setattr(tkinter,'Tk',lambda:(_ for _ in ()).throw(RuntimeError('PRIVATE_DISPLAY_ERROR')))
    assert module.main([])==2
    output=capsys.readouterr().out
    assert '无法创建桌面窗口' in output and 'PRIVATE_DISPLAY_ERROR' not in output


def test_widget_failure_closes_root(monkeypatch,capsys):
    import tkinter
    module=gui();monkeypatch.setattr(module,'desktop_check',lambda:True)
    class Root:
        destroyed=False
        def destroy(self):self.destroyed=True
    root=Root();monkeypatch.setattr(tkinter,'Tk',lambda:root)
    monkeypatch.setattr(module,'HistoryWindow',lambda _:(_ for _ in ()).throw(RuntimeError('PRIVATE_WIDGET_ERROR')))
    assert module.main([])==2 and root.destroyed
    assert 'PRIVATE_WIDGET_ERROR' not in capsys.readouterr().out


def test_batch_exitcode_preserved_static_only():
    text=(ROOT/'scripts/start-history-research.cmd').read_text()
    assert text.index('set "RESEARCH_EXIT=%ERRORLEVEL%"')<text.index('pause',text.index('set "RESEARCH_EXIT='))
    assert 'exit /b %RESEARCH_EXIT%' in text
    assert 'if errorlevel 1 exit /b 2' in text


def test_check_failure_does_not_leak_path(monkeypatch,capsys):
    module=gui()
    monkeypatch.setattr(module,'desktop_check',lambda:(_ for _ in ()).throw(OSError('PRIVATE_MISSING_SCRIPT_PATH')))
    assert module.main(['--check'])==2
    output=capsys.readouterr().out
    assert 'DESKTOP_CHECK_FAILED' in output and 'PRIVATE_MISSING_SCRIPT_PATH' not in output
