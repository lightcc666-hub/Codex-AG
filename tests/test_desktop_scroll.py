"""Viewport arithmetic and Tk wiring doubles, not Windows/native UI acceptance."""
import importlib.util
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('scroll_gui',ROOT/'scripts/history-research-gui.py')
gui=importlib.util.module_from_spec(spec);spec.loader.exec_module(gui)


@pytest.mark.parametrize('args,expected',[
    ((1100,40,0,500,1200),640/1200),  # bottom submit button below viewport
    ((100,40,640,500,1200),100/1200),  # shift-tab back to a top file field
    ((100,40,0,500,1200),None),
    ((0,40,0,500,200),None),
    ((1100,200,0,500,1200),700/1200),
    ((0,600,100,500,1200),0),
])
def test_focus_reveal_uses_whole_content_fraction(args,expected):
    assert gui.visible_fraction(*args)==expected


def test_real_form_wiring_uses_both_scrollbars_and_scoped_focus(monkeypatch):
    import tkinter as tk
    from tkinter import ttk
    widgets=[]
    class Widget:
        def __init__(self,master=None,**kw):
            self.master=master;self.kw=kw;self.bindings={};self.moves=[];self.config={};widgets.append(self)
        def pack(self,**kw):pass
        def grid(self,**kw):self.grid_spec=kw
        def rowconfigure(self,*a,**kw):pass
        def columnconfigure(self,*a,**kw):pass
        def configure(self,**kw):self.config.update(kw)
        def bind(self,event,callback,**kw):self.bindings[event]=callback;self.bind_options=kw
        def create_window(self,*a,**kw):self.embedded=kw
        def bbox(self,*a):return (0,0,1000,1200)
        def yview(self,*a):pass
        def xview(self,*a):pass
        def set(self,*a):pass
        def geometry(self,value):self.geometry_value=value
        def winfo_screenwidth(self):return 800
        def winfo_screenheight(self):return 600
        def winfo_rootx(self):return 0
        def winfo_rooty(self):return 0
        def winfo_width(self):return 1000
        def winfo_height(self):return 1200
        def canvasx(self,_):return 0
        def canvasy(self,_):return 0
        def xview_moveto(self,value):self.moves.append(('x',value))
        def yview_moveto(self,value):self.moves.append(('y',value))
    for name in ('Frame','Scrollbar'):monkeypatch.setattr(ttk,name,Widget)
    monkeypatch.setattr(tk,'Canvas',Widget)
    window=Widget();form=gui.ScrollableForm(window)
    assert window.geometry_value=='740x500'
    assert {w.kw.get('orient') for w in widgets} >= {'vertical','horizontal'}
    assert window.bind_options=={'add':'+'}
    form.frame.bindings['<Configure>']();assert form.canvas.config['scrollregion']==(0,0,1000,1200)
    form.canvas.winfo_height=lambda:400;form.canvas.winfo_width=lambda:600
    button=Widget(form.frame);button.winfo_rooty=lambda:1100;button.winfo_height=lambda:40
    button.winfo_rootx=lambda:900;button.winfo_width=lambda:80
    window.bindings['<FocusIn>'](type('Event',(),{'widget':button})())
    assert form.canvas.moves==[('x',380/1000),('y',740/1200)]
    before=list(form.canvas.moves)
    window.bindings['<FocusIn>'](type('Event',(),{'widget':Widget(window)})())
    assert form.canvas.moves==before  # other dialogs/root focus must not scroll this form
