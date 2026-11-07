#!/usr/bin/env python3
"""Local Chinese desktop form; no browser/server or automatic file upload."""
from pathlib import Path
import queue
import sys
import threading
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
ENGINE_IMPORT_READY=True
try:
    from apps.api.history_research_ui import FILES,HistoryFlow,compute,error_message,open_completed_report,example_summary
    from apps.api.offline_report import EXECUTION_ESTIMATE_NOTICE
except (ImportError,OSError):
    # Missing wheels/native libraries must not leak a traceback before startup guidance.
    ENGINE_IMPORT_READY=False


def visible_fraction(start, size, view_start, view_size, total):
    """Scroll only enough to reveal a focused control; never jump past content."""
    if total <= view_size or view_size <= 0 or total <= 0:
        return None
    if start >= view_start and start + size <= view_start + view_size:
        return None
    target = start if start < view_start or size >= view_size else start + size - view_size
    return max(0, min(target, total - view_size)) / total


class ScrollableForm:
    """Local Tk form viewport; no global bindings or browser operations."""
    def __init__(self, window, *, width=900, height=760):
        import tkinter as tk
        from tkinter import ttk
        window.geometry(f'{max(1, min(width, window.winfo_screenwidth()-60))}x{max(1, min(height, window.winfo_screenheight()-100))}')
        shell=ttk.Frame(window);shell.pack(fill='both',expand=True)
        shell.rowconfigure(0,weight=1);shell.columnconfigure(0,weight=1)
        self.canvas=tk.Canvas(shell,highlightthickness=0)
        vertical=ttk.Scrollbar(shell,orient='vertical',command=self.canvas.yview)
        horizontal=ttk.Scrollbar(shell,orient='horizontal',command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=vertical.set,xscrollcommand=horizontal.set)
        self.canvas.grid(row=0,column=0,sticky='nsew')
        vertical.grid(row=0,column=1,sticky='ns');horizontal.grid(row=1,column=0,sticky='ew')
        self.frame=ttk.Frame(self.canvas,padding=18)
        self.canvas.create_window(0,0,window=self.frame,anchor='nw')
        self.frame.bind('<Configure>',self.update_region)
        window.bind('<FocusIn>',self.reveal_focus,add='+')

    def update_region(self, event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox('all'))

    def reveal_focus(self, event):
        widget=event.widget;parent=widget
        while parent is not None and parent is not self.frame:
            parent=getattr(parent,'master',None)
        if parent is not self.frame:return
        # FocusIn occurs after the control has been mapped. Canvas fractions are
        # relative to the full content, not just the off-screen remainder.
        for axis in ('x','y'):
            start=getattr(widget,'winfo_root'+axis)()-getattr(self.frame,'winfo_root'+axis)()
            size=getattr(widget,'winfo_'+('width' if axis=='x' else 'height'))()
            viewport=getattr(self.canvas,'winfo_'+('width' if axis=='x' else 'height'))()
            total=getattr(self.frame,'winfo_'+('width' if axis=='x' else 'height'))()
            current=getattr(self.canvas,'canvas'+axis)(0)
            fraction=visible_fraction(start,size,current,viewport,total)
            if fraction is not None:getattr(self.canvas,axis+'view_moveto')(fraction)


class HistoryWindow:
    def __init__(self,root):
        import tkinter as tk
        from tkinter import ttk
        self.root=root;self.flow=HistoryFlow();self.messages=queue.Queue();self.closed=False;self.controls=[];self.completed=None;self.last_saved_path=''
        root.title('本地历史研究 · 不开启实盘')
        self.variables={k:tk.StringVar() for k,_,_ in FILES}
        for k,v in [('output',''),('name','我的历史研究'),('strategy','代码排序选股、等额分配'),('initial_cash','100000.00'),('holding_days','5'),('top_n','2'),('stop_loss','0.08'),('commission_rate','0.0003'),('minimum_commission','5.00'),('transfer_fee_treatment','过户费另收'),('research_start_date',''),('research_end_date','')]:self.variables[k]=tk.StringVar(value=v)
        self.confirmed=tk.BooleanVar(value=False);self.status=tk.StringVar(value='请选择文件。选择文件不会计算、上传或生成报告。')
        self.form=ScrollableForm(root);frame=self.form.frame
        ttk.Label(frame,text='用户历史文件 → 中文 HTML 研究报告',font=('',16)).pack(anchor='w')
        ttk.Label(frame,text='仅本地一次性研究，不创建模拟账户。许可与历史可用时点由你声明，系统未独立验证。\n前向观察始终为 0；真实行情与实盘关闭。Windows 图形操作尚待实机验证。\n撮合限制：'+EXECUTION_ESTIMATE_NOTICE,wraplength=850).pack(anchor='w',pady=10)
        example=ttk.Button(frame,text='首次试用：用附带自编样例生成报告',command=self.start_example)
        example.pack(anchor='w',pady=5);self.controls.append((example,'normal'))
        ttk.Label(frame,text='无需准备五份文件。先选择新报告位置、查看固定参数，再确认运行；主表单内容会保留。',wraplength=850).pack(anchor='w')
        ttk.Label(frame,text='改用自己的历史文件：先选行情、证券与日历、许可原件三份材料，再用下方中文声明向导生成两份声明。\n已有声明则逐项选择五份文件；随后填写策略参数、新报告位置并重新确认研究许可。不要复用样例的许可或日历；未知时点、单位或用途权限须先核实。',wraplength=850).pack(anchor='w',pady=6)
        for key,label,limit in FILES:
            self.row(frame,key,f'{label}（最多 {limit//1024} KiB）',lambda k=key:self.select(k))
        reference_button=ttk.Button(frame,text='还没有主数据文件？生成待填写模板',command=self.reference_template)
        reference_button.pack(anchor='w',pady=5);self.controls.append((reference_button,'normal'))
        reference_csv=ttk.Button(frame,text='将填写好的CSV表格转换为主数据',command=self.convert_reference_csv)
        reference_csv.pack(anchor='w',pady=5);self.controls.append((reference_csv,'normal'))
        reference_check=ttk.Button(frame,text='检查已选择的主数据字段',command=self.check_reference)
        reference_check.pack(anchor='w',pady=5);self.controls.append((reference_check,'normal'))
        wizard=ttk.Button(frame,text='还没有声明文件？填写中文声明向导',command=self.declarations)
        wizard.pack(anchor='w',pady=5);self.controls.append((wizard,'normal'))
        for key,label in [('name','报告名称'),('initial_cash','研究初始资金（元，不是实际入金）'),('holding_days','持有周期（1—252 个交易日）')]:self.row(frame,key,label)
        self.row(frame,'stop_loss','研究止损比例（0—1；0仅关闭本项）')
        ttk.Label(frame,text='原默认0.08=8%，不是建议；按持仓成本与可用收盘价形成卖出意向，下一交易日尝试撮合。\n停牌、跌停、T+1等约束可能延迟或拒绝成交，不保证损失封顶；后续信号可能再次买入。0不关闭持有周期等其他退出规则。',wraplength=850).pack(anchor='w')
        for key,label in [('research_start_date','研究开始日期（可选 YYYY-MM-DD）'),('research_end_date','研究结束日期（可选 YYYY-MM-DD）')]:self.row(frame,key,label)
        ttk.Label(frame,text='起止日期同时留空则研究全文件。指定区间时仍校验完整原件，所选区间必须无公司行为。\n每次从空仓和配置资金开始，不继承前期权益、不用区间前行情热身；分段收益不能拼接，事后择窗可能有偏差。',wraplength=850).pack(anchor='w')
        line=ttk.Frame(frame);line.pack(fill='x',pady=3);ttk.Label(line,text='策略',width=38).pack(side='left')
        combo=ttk.Combobox(line,textvariable=self.variables['strategy'],values=['代码排序选股、等额分配','动量','现金对照'],state='readonly');combo.pack(side='left',fill='x',expand=True);self.controls.append((combo,'readonly'))
        self.row(frame,'top_n','每次选股最多数量（1—100，只）')
        ttk.Label(frame,text='原默认只选2只：等额策略从当日合格证券中按代码升序选择前N只；动量按过去5个交易日收益排序，同分按代码排序。\n两者仍按持有周期、止损等规则退出，可能再次买入；不是全股票池买入持有，也不持续调仓至等权。\n资金、整手与成交限制会影响实际持仓；旧仓卖出受阻时可超过N只，因此N不是总持仓数量上限。现金策略不买入；等额对照仍用相同N及退出、费用设置。',wraplength=850).pack(anchor='w')
        costs=ttk.Frame(frame);costs.pack(fill='x',pady=3)
        for key,label in [('commission_rate','佣金比例'),('minimum_commission','最低佣金(元)')]:
            ttk.Label(costs,text=label).pack(side='left')
            entry=ttk.Entry(costs,textvariable=self.variables[key],width=10);entry.pack(side='left',padx=4);self.controls.append((entry,'normal'))
        treatment=ttk.Combobox(costs,textvariable=self.variables['transfer_fee_treatment'],values=['过户费另收','佣金已含过户费'],state='readonly',width=18)
        treatment.pack(side='left');self.controls.append((treatment,'readonly'))
        ttk.Label(frame,text='费用是假设，请按约定修改：0.0003=万分之三，最低5元并非统一报价。印花税/过户费按成交日规则计算。',wraplength=850).pack(anchor='w')
        self.row(frame,'output','报告导出位置（新 .html 文件）',self.select_output)
        ttk.Label(frame,text='完整原件须有明确涨跌停价格、交易状态、已知公司行为标记和 price_type=raw；所选区间须 company_action=NONE。\n两个声明文件不可互相替代；系统不会自动改写摘要、删除事件或推定已获许可。',wraplength=850).pack(anchor='w',pady=8)
        consent=ttk.Checkbutton(frame,text='我确认拥有这些文件的本地历史回测使用权限，并同意本次研究；不是仅有样本检查许可。',variable=self.confirmed)
        consent.pack(anchor='w');self.controls.append((consent,'normal'))
        buttons=ttk.Frame(frame);buttons.pack(fill='x',pady=12)
        self.run_button=ttk.Button(buttons,text='检查并生成中文报告',command=self.start);self.run_button.pack(side='left');self.controls.append((self.run_button,'normal'))
        self.cancel_button=ttk.Button(buttons,text='取消本次导出',command=self.cancel,state='disabled');self.cancel_button.pack(side='left',padx=8)
        self.open_button=ttk.Button(buttons,text='打开本次报告',command=self.open_report,state='disabled');self.open_button.pack(side='left')
        ttk.Label(frame,textvariable=self.status,wraplength=850).pack(anchor='w',pady=8)
        saved=ttk.Frame(frame);saved.pack(fill='x',pady=5)
        ttk.Label(saved,text='最近成功保存的报告路径').pack(anchor='w')
        self.report_path=tk.StringVar(value='')
        ttk.Entry(saved,textvariable=self.report_path,state='readonly',width=72).pack(side='left',fill='x',expand=True)
        self.copy_button=ttk.Button(saved,text='复制报告路径',command=self.copy_report_path,state='disabled')
        self.copy_button.pack(side='left',padx=5)
        ttk.Label(frame,text='最近路径记录不写入磁盘；主动复制后由系统剪贴板管理。打开失败或修改输入后仍可复制；记录不证明文件仍存在或内容未变。',wraplength=850).pack(anchor='w')
        ttk.Label(frame,text='成功后请手动打开显示的报告位置；仅点击“打开本次报告”才会调用本机默认浏览器。\n输入说明：docs/USER_HISTORY_RESEARCH.md',wraplength=850).pack(anchor='w')
        for variable in self.variables.values():variable.trace_add('write',self.changed)
        root.protocol('WM_DELETE_WINDOW',self.close)
        root.after(100,self.poll)
    def convert_reference_csv(self):
        if self.flow.active is not None:return
        from tkinter import filedialog
        from apps.api.reference_csv import convert_directory,ReferenceCSVError
        directory=filedialog.askdirectory(parent=self.root,title='选择包含四份标准CSV的目录（见主数据准备说明）')
        if not directory:return
        output=filedialog.asksaveasfilename(parent=self.root,title='保存新的主数据JSON（不覆盖）',defaultextension='.json',confirmoverwrite=False)
        if not output:return
        try:
            convert_directory(directory,output)
            self.variables['reference'].set(output)
            self.status.set('CSV已转换并选为主数据。原件摘要已记录；许可和历史可得性未核验，请继续声明与研究检查。')
        except ReferenceCSVError as exc:
            self.status.set(exc.message())
        except Exception:
            self.status.set('CSV未导出：请检查读取权限及新输出位置，既有文件不会覆盖。')

    def check_reference(self):
        if self.flow.active is not None:return
        from apps.api.reference_preparation import check
        try:
            with Path(self.variables['reference'].get()).open('rb') as handle:raw=handle.read(4*1024*1024+1)
            if not 0<len(raw)<=4*1024*1024:raise ValueError('INPUT_SIZE')
            result=check(raw)
            if result['valid_structure']:
                self.status.set('主数据结构通过；不代表许可或时点真实性通过。请继续声明及研究检查。')
            else:
                rows='；'.join(e['field']+'：'+e['message'] for e in result['errors'][:5])
                self.status.set(f'主数据待修正，共{result["error_count"]}项（先显示5项）：'+rows)
        except Exception:
            self.status.set('无法检查主数据：请选择不超过4MiB的完整JSON文件，核对格式和读取权限。')

    def reference_template(self):
        if self.flow.active is not None:return
        from tkinter import simpledialog,filedialog,messagebox
        from apps.api.reference_preparation import save_template
        values=[]
        for label in ('覆盖起日 YYYY-MM-DD','覆盖止日 YYYY-MM-DD','证券代码，英文逗号分隔，例如 SH.600000,SZ.000001'):
            value=simpledialog.askstring('生成待填写模板',label,parent=self.root)
            if value is None:return
            values.append(value.strip())
        output=filedialog.asksaveasfilename(parent=self.root,title='保存新的待填写主数据模板',defaultextension='.json',confirmoverwrite=False)
        if not output:return
        try:
            result=save_template(output,*values)
            self.status.set(f'已生成待填写模板（{result["calendar_rows"]} 条日历）：{output}。不能直接研究；请按 docs/REFERENCE_PREPARATION.md 补齐证据。')
            messagebox.showinfo('模板尚不可使用','开休市、历史名称/状态、可用时点及许可均未代填。请按说明编辑并检查；生成模板不会自动选中或授权它。',parent=self.root)
        except Exception:
            self.status.set('模板未生成：请核对日期、沪深主板代码及新输出位置。既有文件不会覆盖。')

    def declarations(self):
        if self.flow.active is not None:return
        DeclarationWindow(self)
    def row(self,frame,key,label,chooser=None):
        from tkinter import ttk
        line=ttk.Frame(frame);line.pack(fill='x',pady=3)
        ttk.Label(line,text=label,width=38).pack(side='left')
        entry=ttk.Entry(line,textvariable=self.variables[key]);entry.pack(side='left',fill='x',expand=True);self.controls.append((entry,'normal'))
        if chooser:
            button=ttk.Button(line,text='选择…',command=chooser);button.pack(side='left',padx=5);self.controls.append((button,'normal'))
    def changed(self,*_):
        self.completed=None
        if hasattr(self,'open_button'):self.open_button.configure(state='disabled')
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
        self.completed=None
        if hasattr(self,'open_button'):self.open_button.configure(state='disabled')
        try:
            values={k:v.get() for k,v in self.variables.items()}
            values['strategy']={'代码排序选股、等额分配':'equal_weight','动量':'momentum','现金对照':'cash'}[values['strategy']]
            if 'transfer_fee_treatment' in values:
                values['transfer_fee_treatment']={'过户费另收':'separate','佣金已含过户费':'included_in_commission'}[values['transfer_fee_treatment']]
            try:values['holding_days']=int(values['holding_days'])
            except (ValueError,TypeError):raise ValueError('HOLDING_DAYS_INTEGER_REQUIRED') from None
            if 'top_n' in values:
                try:values['top_n']=int(values['top_n'])
                except (ValueError,TypeError):raise ValueError('TOP_N_INTEGER_REQUIRED') from None
            values['confirmed']=self.confirmed.get()
            prepared=self.flow.begin(values)
        except Exception as exc:self.status.set(error_message(exc));return
        self.run_prepared(prepared)
    def start_example(self):
        if self.closed or self.flow.active is not None:return
        from tkinter import filedialog,messagebox
        output=filedialog.asksaveasfilename(parent=self.root,title='保存自编样例报告（新文件，不覆盖）',defaultextension='.html',filetypes=[('HTML报告','*.html')],confirmoverwrite=False)
        if not output:return
        prepared=None
        try:
            prepared=self.flow.preview_example(output)
            accepted=messagebox.askyesno('确认自编合成演示',example_summary(prepared),parent=self.root,default='no')
            if self.closed:
                self.flow.failed(prepared);return
            if not accepted:
                self.flow.failed(prepared);self.status.set('已取消样例预览；未计算或导出报告。');return
            prepared=self.flow.confirm_example(prepared,accepted)
        except Exception as exc:
            if prepared is not None:self.flow.failed(prepared)
            self.status.set(error_message(exc));return
        self.completed=None
        if hasattr(self,'open_button'):self.open_button.configure(state='disabled')
        self.run_prepared(prepared)
    def run_prepared(self, prepared):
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
                else:
                    receipt=self.flow.finish(prepared,result);self.status.set(receipt['message'])
                    if receipt['status']=='COMPLETED':
                        self.completed=receipt
                        self.remember_report(receipt)
                        if hasattr(self,'open_button'):self.open_button.configure(state='normal')
            except Exception as exc:self.status.set(error_message(exc))
            finally:self.set_busy(False);self.confirmed.set(False)
        if not self.closed:self.root.after(100,self.poll)
    def remember_report(self, receipt):
        self.last_saved_path=receipt['path']
        if hasattr(self,'report_path'):self.report_path.set(self.last_saved_path)
        if hasattr(self,'copy_button'):self.copy_button.configure(state='normal')
    def copy_report_path(self):
        if self.closed:return
        path=getattr(self,'last_saved_path','')
        if not path:self.status.set('请先成功生成报告，再复制保存位置。');return
        try:
            self.root.clipboard_clear();self.root.clipboard_append(path)
        except Exception:
            if not self.closed:self.status.set('未能复制路径。可在下方只读框中手动选择并复制；文件不会重算或覆盖。')
            return
        if not self.closed:self.status.set('已复制最近保存的报告路径，可粘贴到本机文件管理器查找；请核对文件是否仍在原位置。')
    def open_report(self):
        if self.closed:return
        try:open_completed_report(self.completed)
        except Exception as exc:
            if self.closed:return
            code=str(exc) if isinstance(exc,ValueError) else ''
            messages={'REPORT_NOT_READY':'本次打开资格已失效；最近保存路径仍可复制，但不会自动恢复打开资格。',
                      'REPORT_CHANGED':'报告内容或类型已变化，已阻止打开；请核对最近保存路径与原文件。',
                      'REPORT_OPEN_FAILED':'系统未确认已接受打开请求；可复制下方路径到文件管理器查找。'}
            message='找不到本次报告文件；请按最近保存路径核对是否已移动或移除。' if isinstance(exc,FileNotFoundError) else messages.get(code,'读取文件或调用系统浏览器失败；可复制下方路径核对，未自动重算或覆盖。')
            self.status.set(message);return
        if not self.closed:self.status.set('已请求系统打开报告，是否显示请在本机确认；下方保存路径仍可复制。')
    def close(self):
        self.closed=True;self.completed=None;self.flow.cancel();self.root.destroy()



class DeclarationWindow:
    def __init__(self,parent):
        import tkinter as tk
        from tkinter import ttk
        self.parent=parent;self.window=tk.Toplevel(parent.root);self.window.title('填写本地研究声明')
        self.window.transient(parent.root);self.window.grab_set()
        self.form=ScrollableForm(self.window,width=840,height=660);frame=self.form.frame
        ttk.Label(frame,text='仅生成你填写的声明，不验证或取得数据许可。\n请先在主窗口选择行情、日历和许可原件。不会修改它们的内容或历史时点。',wraplength=700).pack(anchor='w',pady=6)
        self.variables={key:tk.StringVar() for key in ('source_id','format','volume','amount','valid_from','valid_until','output_directory')}
        labels={'source_id':'来源标识（由你填写，不能为空）','format':'行情文件格式','volume':'成交量单位','amount':'成交额单位','valid_from':'许可允许使用的起始时点（含时区）','valid_until':'许可允许使用的截止时点（含时区）','output_directory':'保存两份声明的新文件夹（不得存在）'}
        options={'format':['CSV','JSON'],'volume':['股','手（每手100股）'],'amount':['元','千元']}
        for key,label in labels.items():
            line=ttk.Frame(frame);line.pack(fill='x',pady=4);ttk.Label(line,text=label,width=42).pack(side='left')
            if key in options:widget=ttk.Combobox(line,textvariable=self.variables[key],values=options[key],state='readonly')
            else:widget=ttk.Entry(line,textvariable=self.variables[key],width=38)
            widget.pack(side='left',fill='x',expand=True)
        ttk.Button(frame,text='选择存放父文件夹…',command=self.choose_directory).pack(anchor='w')
        ttk.Label(frame,text='时间格式：YYYY-MM-DDTHH:MM:SS+08:00。请按实际许可填写，不要编造有效期。\n价格单位固定为元/股；未知单位或许可时请取消。用途仅限样本检查和本地历史回测。',wraplength=700).pack(anchor='w',pady=8)
        self.check_permission=tk.BooleanVar(value=False);self.research_permission=tk.BooleanVar(value=False)
        ttk.Checkbutton(frame,text='我声明拥有这些文件的离线样本检查使用权限。',variable=self.check_permission).pack(anchor='w')
        ttk.Checkbutton(frame,text='我另行声明拥有该来源数据的本地历史回测权限。',variable=self.research_permission).pack(anchor='w')
        self.status=tk.StringVar(value='请填写全部字段并明确确认；未确认不会写入声明。')
        ttk.Label(frame,textvariable=self.status,wraplength=700).pack(anchor='w',pady=8)
        line=ttk.Frame(frame);line.pack(fill='x');ttk.Button(line,text='生成两份声明并带回主窗口',command=self.submit).pack(side='left');ttk.Button(line,text='取消，不生成',command=self.window.destroy).pack(side='left',padx=8)
        for variable in self.variables.values():variable.trace_add('write',self.changed)
    def changed(self,*_):
        self.check_permission.set(False);self.research_permission.set(False)
    def choose_directory(self):
        from tkinter import filedialog
        path=filedialog.askdirectory(parent=self.window,title='选择存放父文件夹；将在其中新建声明文件夹')
        if path:self.variables['output_directory'].set(str(Path(path)/'历史研究声明'))
    def submit(self):
        from apps.api.history_declarations import generate
        try:
            values={key:value.get() for key,value in self.variables.items()}
            values.update({key:self.parent.variables[key].get() for key in ('sample','reference','license')})
            values.update(sample_check_confirmed=self.check_permission.get(),local_research_confirmed=self.research_permission.get())
            values['format']={'CSV':'csv','JSON':'json'}.get(values['format'],'')
            values['volume']={'股':'shares','手（每手100股）':'lots'}.get(values['volume'],'')
            values['amount']={'元':'CNY','千元':'THOUSAND_CNY'}.get(values['amount'],'')
            result=generate(values)
        except Exception as exc:
            self.check_permission.set(False);self.research_permission.set(False)
            self.status.set(declaration_error(exc));return
        self.parent.variables['declaration'].set(result['declaration']);self.parent.variables['permission'].set(result['permission'])
        self.parent.confirmed.set(False);self.parent.status.set('两份用户声明已生成并选入。系统未核实许可；请继续核对参数并确认本次研究。')
        self.window.destroy()


def declaration_error(error):
    from apps.api.history_input_files import HistoryInputError,file_validation_message
    if isinstance(error,HistoryInputError):return error.message()
    file_hint=file_validation_message(error)
    if file_hint:return file_hint
    from apps.api.sample_inspection import SampleCheckFailed,sample_error_message
    if isinstance(error,SampleCheckFailed):return sample_error_message(error)
    messages={'DECLARATION_PERMISSION_REQUIRED':'必须分别确认样本检查和本地研究权限；不确定请取消。',
      'DECLARATION_DIRECTORY_EXISTS':'文件夹已存在，请选择新的文件夹名；已有文件不会覆盖。',
      'DECLARATION_TIME_RANGE':'许可起始时点必须早于截止时点，且必须包含时区。',
      'DECLARATION_SOURCE_REQUIRED':'请填写实际来源标识，不能只填空格。',
      'DECLARATION_SAMPLE_REJECTED':'文件、单位、日历、时点或许可有效期检查未通过，请核对输入。'}
    return messages.get(str(error),'声明未完成，请核对字段、权限与文件。若已产生新文件夹，请保留它并换新名字重试；不删除或覆盖旧文件。')



def desktop_check():
    # Reuse the existing offline probe; never initialize runtime storage or Tk windows.
    import importlib.util
    spec=importlib.util.spec_from_file_location('desktop_readiness',Path(__file__).with_name('first_use_readiness.py'))
    readiness=importlib.util.module_from_spec(spec);spec.loader.exec_module(readiness)
    report=readiness.inspect_checkout(Path(__file__).resolve().parents[1],mode='offline-research')
    readiness.display(report)
    if report['status']=='BLOCKED' or not ENGINE_IMPORT_READY:
        print('桌面启动被阻断：请核对项目 .venv、锁定依赖及Python原生库。Windows用 scripts/install.ps1 -Mode OfflineResearch；已有环境失败时保留现场并使用新目录，不自动修复。')
        return False
    try:
        import tkinter
    except (ImportError,OSError):
        print('TK_UNAVAILABLE：当前Python缺少可用Tk。请使用带Tcl/Tk的Python3.12安装；命令行研究仍可单独检查。未打开窗口。')
        return False
    print('DESKTOP_PREREQUISITES_PRESENT：依赖与Tk导入通过；未验证窗口、文件对话框、Windows原生执行或浏览器。')
    return True


def main(argv=None):
    import argparse
    parser=argparse.ArgumentParser(description='本地历史研究桌面入口；不启动工作台或实盘。')
    parser.add_argument('--check',action='store_true',help='只读检查依赖与Tk导入，不打开窗口')
    args=parser.parse_args(argv)
    try:
        ready=desktop_check()
    except Exception:
        print('DESKTOP_CHECK_FAILED：无法完成只读启动检查。请核对完整源码、依赖及读取权限；未打开窗口，不自动修改环境。')
        return 2
    if not ready:return 2
    if args.check:return 0
    try:
        import tkinter as tk
        root=tk.Tk()
    except Exception:
        print('无法创建桌面窗口。请在本地桌面环境核对 Python/Tk 支持；未启动服务、未读取输入。')
        return 2
    try:
        HistoryWindow(root);root.mainloop()
    except Exception:
        print('DESKTOP_INITIALIZATION_FAILED：窗口初始化或事件循环失败，请保留现场并检查桌面环境；不要通过关闭安全检查重试。')
        try:root.destroy()
        except Exception:pass
        return 2
    return 0

if __name__=='__main__':raise SystemExit(main())
