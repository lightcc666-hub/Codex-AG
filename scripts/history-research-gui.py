#!/usr/bin/env python3
"""Local Chinese desktop form; no browser/server or automatic file upload."""
from pathlib import Path
import queue
import sys
import threading
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from apps.api.history_research_ui import FILES,HistoryFlow,compute,error_message


class HistoryWindow:
    def __init__(self,root):
        import tkinter as tk
        from tkinter import ttk
        self.root=root;self.flow=HistoryFlow();self.messages=queue.Queue();self.closed=False;self.controls=[]
        root.title('本地历史研究 · 不开启实盘');root.geometry('900x760')
        self.variables={k:tk.StringVar() for k,_,_ in FILES}
        for k,v in [('output',''),('name','我的历史研究'),('strategy','等权持有'),('initial_cash','100000.00'),('holding_days','5')]:self.variables[k]=tk.StringVar(value=v)
        self.confirmed=tk.BooleanVar(value=False);self.status=tk.StringVar(value='请选择文件。选择文件不会计算、上传或生成报告。')
        frame=ttk.Frame(root,padding=18);frame.pack(fill='both',expand=True)
        ttk.Label(frame,text='用户历史文件 → 中文 HTML 研究报告',font=('',16)).pack(anchor='w')
        ttk.Label(frame,text='仅本地一次性研究，不创建模拟账户。许可与历史可用时点由你声明，系统未独立验证。\n前向观察始终为 0；真实行情与实盘关闭。Windows 图形操作尚待实机验证。',wraplength=850).pack(anchor='w',pady=10)
        for key,label,limit in FILES:
            self.row(frame,key,f'{label}（最多 {limit//1024} KiB）',lambda k=key:self.select(k))
        for key,label in [('name','报告名称'),('initial_cash','研究初始资金（元，不是实际入金）'),('holding_days','持有周期（1—252 个交易日）')]:self.row(frame,key,label)
        line=ttk.Frame(frame);line.pack(fill='x',pady=3);ttk.Label(line,text='策略',width=38).pack(side='left')
        combo=ttk.Combobox(line,textvariable=self.variables['strategy'],values=['等权持有','动量','现金对照'],state='readonly');combo.pack(side='left',fill='x',expand=True);self.controls.append((combo,'readonly'))
        self.row(frame,'output','报告导出位置（新 .html 文件）',self.select_output)
        ttk.Label(frame,text='原始日线须有明确涨跌停价格、交易状态、company_action=NONE 和 price_type=raw。\n两个声明文件不可互相替代；系统不会自动改写摘要或推定已获许可。',wraplength=850).pack(anchor='w',pady=8)
        consent=ttk.Checkbutton(frame,text='我确认拥有这些文件的本地历史回测使用权限，并同意本次研究；不是仅有样本检查许可。',variable=self.confirmed)
        consent.pack(anchor='w');self.controls.append((consent,'normal'))
        buttons=ttk.Frame(frame);buttons.pack(fill='x',pady=12)
        self.run_button=ttk.Button(buttons,text='检查并生成中文报告',command=self.start);self.run_button.pack(side='left');self.controls.append((self.run_button,'normal'))
        self.cancel_button=ttk.Button(buttons,text='取消本次导出',command=self.cancel,state='disabled');self.cancel_button.pack(side='left',padx=8)
        ttk.Label(frame,textvariable=self.status,wraplength=850).pack(anchor='w',pady=8)
        ttk.Label(frame,text='成功后请手动打开显示的报告位置；程序不会自动启动浏览器。\n输入说明：docs/USER_HISTORY_RESEARCH.md',wraplength=850).pack(anchor='w')
        for variable in self.variables.values():variable.trace_add('write',self.changed)
        root.protocol('WM_DELETE_WINDOW',self.close)
        root.after(100,self.poll)
    def row(self,frame,key,label,chooser=None):
        from tkinter import ttk
        line=ttk.Frame(frame);line.pack(fill='x',pady=3)
        ttk.Label(line,text=label,width=38).pack(side='left')
        entry=ttk.Entry(line,textvariable=self.variables[key]);entry.pack(side='left',fill='x',expand=True);self.controls.append((entry,'normal'))
        if chooser:
            button=ttk.Button(line,text='选择…',command=chooser);button.pack(side='left',padx=5);self.controls.append((button,'normal'))
    def changed(self,*_):
        self.confirmed.set(False)
        if self.flow.active is None:self.status.set('内容已变化，请重新确认本次研究许可。')
    def select(self,key):
        from tkinter import filedialog
        path=filedialog.askopenfilename(parent=self.root,title='选择'+dict((k,l) for k,l,_ in FILES)[key])
        if path:self.variables[key].set(path)
    def select_output(self):
        from tkinter import filedialog
        path=filedialog.asksaveasfilename(parent=self.root,title='选择新的报告文件（不得覆盖）',defaultextension='.html',filetypes=[('HTML报告','*.html')],confirmoverwrite=False)
        if path:self.variables['output'].set(path)
    def set_busy(self,busy):
        for widget,normal in self.controls:widget.configure(state='disabled' if busy else normal)
        self.cancel_button.configure(state='normal' if busy else 'disabled')
    def start(self):
        if self.flow.active is not None:return
        try:
            values={k:v.get() for k,v in self.variables.items()}
            values['strategy']={'等权持有':'equal_weight','动量':'momentum','现金对照':'cash'}[values['strategy']]
            values['holding_days']=int(values['holding_days']);values['confirmed']=self.confirmed.get()
            prepared=self.flow.begin(values)
        except Exception as exc:self.status.set(error_message(exc));return
        self.set_busy(True);self.status.set('正在本地检查与计算，请勿修改输入。取消只会丢弃本次结果，不保存报告。')
        def work():
            try:self.messages.put((prepared,compute(prepared),None))
            except Exception as exc:self.messages.put((prepared,None,exc))
        try:threading.Thread(target=work,daemon=True).start()
        except Exception as exc:
            self.flow.failed(prepared);self.set_busy(False);self.confirmed.set(False)
            self.status.set(error_message(exc))
    def cancel(self):
        self.flow.cancel();self.status.set('已请求取消导出；正在进行的本地计算结束后会丢弃结果。')
    def poll(self):
        if self.closed:return
        try:
            prepared,result,error=self.messages.get_nowait()
        except queue.Empty:pass
        else:
            try:
                if error is not None:
                    self.flow.failed(prepared);self.status.set(error_message(error))
                else:self.status.set(self.flow.finish(prepared,result)['message'])
            except Exception as exc:self.status.set(error_message(exc))
            finally:self.set_busy(False);self.confirmed.set(False)
        if not self.closed:self.root.after(100,self.poll)
    def close(self):
        self.closed=True;self.flow.cancel();self.root.destroy()


def main():
    try:
        import tkinter as tk
        root=tk.Tk()
    except Exception:
        print('无法创建桌面窗口。请在本地桌面环境核对 Python/Tk 支持；未启动服务、未读取输入。')
        return 2
    HistoryWindow(root);root.mainloop();return 0

if __name__=='__main__':raise SystemExit(main())
