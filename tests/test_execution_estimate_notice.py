"""Visible retrospective-execution disclosure, without a browser or Tk window."""
import copy
import importlib.util
from pathlib import Path
import pytest
from apps.api.offline_report import EXECUTION_ESTIMATE_NOTICE, render
from apps.api.offline_research import research
from test_offline_research import inputs
from test_user_history import history_inputs, run


@pytest.mark.parametrize('historical', [False, True])
def test_notice_precedes_results_without_changing_evidence(historical):
    record = run(*history_inputs()) if historical else research(
        *inputs(), {'name': '人工合成提示验证', 'strategy': 'equal_weight'},
        'SELF_AUTHORED_SYNTHETIC_RESEARCH')
    before = copy.deepcopy(record)
    content = render(record)
    notice = content.split('<p class="notice">', 1)[1].split('</p>', 1)[0]
    assert EXECUTION_ESTIMATE_NOTICE in notice
    assert '<strong>撮合限制：</strong>' in notice
    assert content.index(EXECUTION_ESTIMATE_NOTICE) < content.index('<h2>研究参数')
    assert content.index(EXECUTION_ESTIMATE_NOTICE) < content.index('<details>')
    assert record == before  # rendering must not rewrite signed results or their digest


def test_desktop_intro_discloses_before_file_controls(monkeypatch):
    import tkinter as tk
    from tkinter import ttk
    path = Path(__file__).resolve().parents[1] / 'scripts/history-research-gui.py'
    spec = importlib.util.spec_from_file_location('notice_gui', path)
    gui = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gui)
    texts = []

    class ReachedIntro(Exception):
        pass

    class Widget:
        def __init__(self, *args, **kwargs):
            pass
        def pack(self, **kwargs):
            pass

    class Root:
        def title(self, value):
            pass
        def geometry(self, value):
            pass

    def label(*args, **kwargs):
        text = kwargs.get('text', '')
        texts.append(text)
        if text.startswith('仅本地一次性研究'):
            raise ReachedIntro
        return Widget()

    monkeypatch.setattr(gui, 'ScrollableForm', lambda _: type('Form', (), {'frame': Widget()})())
    monkeypatch.setattr(tk, 'StringVar', Widget)
    monkeypatch.setattr(tk, 'BooleanVar', Widget)
    monkeypatch.setattr(ttk, 'Frame', Widget)
    monkeypatch.setattr(ttk, 'Label', label)
    with pytest.raises(ReachedIntro):
        gui.HistoryWindow(Root())
    assert len(texts) == 2
    assert '撮合限制：' + EXECUTION_ESTIMATE_NOTICE in texts[-1]
