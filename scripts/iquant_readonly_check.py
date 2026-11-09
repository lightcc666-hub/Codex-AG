"""Local Windows file/USER-OBSERVED checks only. No broker/SDK transport.
No credentials, account IDs, SDK imports, provider calls, output files or grants.
"""
import argparse
import ctypes
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import sys

MAX_FILE=128*1024*1024
MAX_VERSION=1024*1024
LABELS=('unknown','simulation_visible','live_visible')
class Refused(ValueError):pass

def need(ok,code):
    if not ok:raise Refused(code)

def windows_path(value):
    need(type(value) is str and 0<len(value)<=512 and '\x00' not in value,'LOCAL_EXE_PATH_REQUIRED')
    p=PureWindowsPath(value)
    need(re.fullmatch(r'[A-Za-z]:',p.drive) is not None and p.root=='\\'
         and not p.is_reserved() and p.suffix.lower()=='.exe' and all(x not in ('.','..') and ':' not in x for x in p.parts[1:])
         and not value.startswith(('\\\\','//')),'LOCAL_EXE_PATH_REQUIRED')
    need(not any(ord(x)<32 for x in value),'LOCAL_EXE_PATH_REQUIRED');return str(p)

class FixedVersion(ctypes.Structure):
    _fields_=[(name,ctypes.c_uint32) for name in ('signature','structure','file_ms','file_ls','product_ms','product_ls','flags_mask','flags','os','type','subtype','date_ms','date_ls')]

def version_numbers(value):
    need(value.signature==0xFEEF04BD,'INVALID_VERSION_RESOURCE')
    def parts(hi,lo):return '.'.join(str(v) for v in (hi>>16,hi&65535,lo>>16,lo&65535))
    return {'file_version':parts(value.file_ms,value.file_ls),'product_version':parts(value.product_ms,value.product_ls)}


def local_file_metadata(value):
    need(sys.platform=='win32','WINDOWS_NATIVE_REQUIRED');path=windows_path(value);p=Path(path)
    # Only system DLLs, never LoadLibrary on the selected executable/SDK.
    kernel=ctypes.WinDLL('kernel32.dll',use_last_error=True,winmode=0x800)
    drive=kernel.GetDriveTypeW;drive.argtypes=[ctypes.c_wchar_p];drive.restype=ctypes.c_uint32
    need(drive(str(PureWindowsPath(path).anchor))==3,'LOCAL_FIXED_DRIVE_REQUIRED')
    for item in (p,*p.parents):
        info=item.lstat();need(not stat.S_ISLNK(info.st_mode) and not getattr(info,'st_file_attributes',0)&1024,'REPARSE_PATH_REFUSED')
    before=p.stat();need(stat.S_ISREG(before.st_mode) and 0<before.st_size<=MAX_FILE,'EXE_SIZE_OR_TYPE')
    library=ctypes.WinDLL('version.dll',use_last_error=True,winmode=0x800)
    size_fn=library.GetFileVersionInfoSizeW;size_fn.argtypes=[ctypes.c_wchar_p,ctypes.POINTER(ctypes.c_uint32)];size_fn.restype=ctypes.c_uint32
    read_fn=library.GetFileVersionInfoW;read_fn.argtypes=[ctypes.c_wchar_p,ctypes.c_uint32,ctypes.c_uint32,ctypes.c_void_p];read_fn.restype=ctypes.c_int
    query=library.VerQueryValueW;query.argtypes=[ctypes.c_void_p,ctypes.c_wchar_p,ctypes.POINTER(ctypes.c_void_p),ctypes.POINTER(ctypes.c_uint32)];query.restype=ctypes.c_int
    handle=ctypes.c_uint32();size=size_fn(path,ctypes.byref(handle));need(0<size<=MAX_VERSION,'VERSION_RESOURCE_MISSING_OR_LARGE')
    buffer=ctypes.create_string_buffer(size);need(read_fn(path,0,size,buffer)!=0,'VERSION_RESOURCE_READ_FAILED')
    ptr=ctypes.c_void_p();length=ctypes.c_uint32();need(query(buffer,'\\',ctypes.byref(ptr),ctypes.byref(length))!=0,'VERSION_RESOURCE_QUERY_FAILED')
    base=ctypes.addressof(buffer);need(ptr.value is not None and length.value>=ctypes.sizeof(FixedVersion) and base<=ptr.value and ptr.value+ctypes.sizeof(FixedVersion)<=base+size,'VERSION_RESOURCE_POINTER')
    version=version_numbers(FixedVersion.from_buffer_copy(ctypes.string_at(ptr,ctypes.sizeof(FixedVersion))))
    after=p.stat();need((before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns)==(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns),'FILE_CHANGED_DURING_CHECK')
    return {**version,'evidence':'LOCAL_FILE_RESOURCE_ONLY','software_vendor_verified':False,'running_client_verified':False}


def provider_gate(provider=None):
    # Deliberately do not inspect even one attribute of a supplied object.
    # Market-data permission, account reads and broker simulation orders are
    # separate scopes. None is implemented or authorized by this local checker.
    return {'provider_connected':False,'simulation_identity_verified':False,'api_permission_verified':False,
      'market_data_permission_verified':False,'account_read_permission_verified':False,
      'simulation_order_permission_verified':False,
      'provider_method_calls':0,'account_queries':0,'order_calls':0,'cancel_calls':0,
      'market_api_status':'BLOCKED_MARKET_COMPATIBILITY_AND_PERMISSION_UNVERIFIED',
      'market_requires_broker_simulation_identity':False,
      'account_query_status':'BLOCKED_ACCOUNT_IDENTITY_AND_READ_PERMISSION_UNVERIFIED',
      'simulation_order_status':'BLOCKED_SIMULATION_ORDER_ADAPTER_NOT_IMPLEMENTED',
      'local_paper_requires_broker_execution_account':False,
      'local_paper_status':'BLOCKED_REAL_DATA_ADMISSION_NOT_IMPLEMENTED',
      'live_enabled':False,'effective_day_increment':0}


def observed_samples(values,inspection_at):
    need(type(values) is list and len(values)<=2,'MAX_TWO_OBSERVATIONS');seen=set();result=[]
    for item in values:
        need(type(item) is str and len(item)<=80 and item.count('=')==1,'OBSERVATION_FORMAT')
        symbol,when=item.split('=');need(re.fullmatch(r'(?:60[0135][0-9]{3}\.SH|00[0123][0-9]{3}\.SZ)',symbol) is not None and symbol not in seen,'OBSERVATION_SYMBOL');seen.add(symbol)
        if re.fullmatch(r'\d{8}',when):
            try:day=datetime.strptime(when,'%Y%m%d').date()
            except ValueError:raise Refused('OBSERVATION_DATE') from None
            need(day.strftime('%Y%m%d')==when,'OBSERVATION_DATE');time_status='DATE_ONLY_TIMEZONE_UNVERIFIED';age=None
        else:
            need(re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})',when) is not None,'EXPLICIT_TIMEZONE_REQUIRED')
            try:instant=datetime.fromisoformat(when.replace('Z','+00:00'))
            except ValueError:raise Refused('OBSERVATION_TIME') from None
            age=int((inspection_at-instant).total_seconds());time_status='FUTURE_RELATIVE_TO_LOCAL_CLOCK' if age < -300 else 'USER_OBSERVED_TIME_NOT_VERIFIED'
        result.append({'symbol':symbol,'observed_time':when,'time_status':time_status,'seconds_from_local_clock':age,
          'evidence':'USER_TRANSCRIBED_NOT_API_RESPONSE','security_identity_verified':False,'provider_available_at':None,'provider_received_at':None})
    return result


def inspect(client_exe,*,login_observed=False,account_label='unknown',samples=None):
    # File reads occur only after user's explicit local-login observation.
    need(login_observed is True,'LOGIN_OBSERVATION_REQUIRED')
    need(type(account_label) is str and account_label in LABELS,'ACCOUNT_LABEL_CHOICE')
    now=datetime.now(timezone.utc);data=observed_samples([] if samples is None else samples,now)
    result={'schema':'IQUANT_LOCAL_READONLY_PREFLIGHT_V1','inspection_at':now.isoformat(),'inspection_time_authority':'LOCAL_SYSTEM_CLOCK_NOT_PROVIDER_RECEIPT',
      'login_status':'USER_OBSERVED_NOT_SERVER_VERIFIED','account_label_observation':account_label,
      'account_label_is_authorization':False,'client_metadata':None,'observations':data,'provider_first_availability_verified':False,
      'data_license_verified':False,'current_api_compatibility_verified':False,**provider_gate()}
    if account_label=='live_visible':result['status']='REAL_ACCOUNT_CONTEXT_REFUSED';return result
    result['client_metadata']=local_file_metadata(client_exe)
    result['status']='LOCAL_METADATA_CHECKED_PROVIDER_ACCESS_BLOCKED';return result

ERRORS={
 'WINDOWS_NATIVE_REQUIRED':'此检查只能在用户自己的 Windows 执行；当前平台未读取客户端。',
 'LOGIN_OBSERVATION_REQUIRED':'请先自行登录国信客户端，再勾选已在本机看到登录；不要向工具输入账号、密码或令牌。',
 'LOCAL_EXE_PATH_REQUIRED':'请选择本地安装目录中的主程序 .exe；不接受快捷方式、网络/设备路径或附加数据流。',
 'LOCAL_FIXED_DRIVE_REQUIRED':'仅支持本地固定磁盘，网络映射盘不读取。',
 'REPARSE_PATH_REFUSED':'路径包含符号链接或重解析目录，未继续；请使用实际安装位置。',
 'VERSION_RESOURCE_MISSING_OR_LARGE':'未取得有界版本资源；请在客户端关于页面人工查看，不推断版本。',
 'MAX_TWO_OBSERVATIONS':'本轮最多检查两只证券的人工记录。',
 'EXPLICIT_TIMEZONE_REQUIRED':'时间须明确时区，例如 2026-01-05T15:00:00+08:00；若只看到日期，填 20260105，工具不会补时点。',
}

def summary(result):
    info=result['client_metadata'];version=info['file_version'] if info else '未读取'
    return ('本机程序文件版本：'+version+'\n账户标签：仅用户观察，未认证仿真身份。\n'
      '行情记录：人工填写，未调用行情 API；检查时间不是原行情接收时间。\n'
      '行情读取仍阻断：接口兼容与行情许可未核验，不以券商仿真身份为通用前提。\n'
      '账户查询仍阻断：账户身份和只读权限未核验；券商模拟报单未实现。\n'
      '本地虚拟资金模拟不要求券商执行账户；当前真实数据准入链尚未接通。\n'
      '本工具未读取账户、未下单/撤单、未写文件；真实观察增加 0 天。\n\n'+json.dumps(result,ensure_ascii=False,indent=2))


def gui_callback_error(display):
    # Ignore Tk's exception object/traceback; never print or interpolate it.
    text='LOCAL_CHECK_FAILED：本机窗口操作未完成；未接入客户端，请重试或查看中文说明。'
    try:display(text)
    except Exception:print('LOCAL_CHECK_FAILED')


def choose_executable(ask,apply_path,on_error):
    try:
        chosen=ask()
        if chosen:apply_path(chosen)
        return bool(chosen)
    except Exception:
        on_error();return False


def gui():
    need(sys.platform=='win32','WINDOWS_NATIVE_REQUIRED')
    import tkinter as tk
    from tkinter import ttk,filedialog,messagebox
    root=tk.Tk();root.title('国信 iQuant 本机只读准备（未接通 API）');root.geometry('820x640')
    path=tk.StringVar();logged=tk.BooleanVar(value=False);label=tk.StringVar(value='未知')
    root.report_callback_exception=lambda *_:gui_callback_error(lambda text:messagebox.showerror('检查未完成',text,parent=root))
    def choose():
        choose_executable(lambda:filedialog.askopenfilename(title='选择本地 iQuant 主程序，不选择快捷方式',filetypes=[('应用程序','*.exe')],parent=root),path.set,lambda:root.report_callback_exception(None,None,None))
    ttk.Label(root,text='先在客户端自行登录；工具不接收账号、密码、token，不认证仿真权限。',wraplength=780).pack(anchor='w',padx=12,pady=8)
    line=ttk.Frame(root);line.pack(fill='x',padx=12);ttk.Entry(line,textvariable=path,width=75).pack(side='left',fill='x',expand=True);ttk.Button(line,text='选择主程序',command=choose).pack(side='right')
    ttk.Checkbutton(root,text='我已在本机客户端看到登录状态（仅人工观察）',variable=logged).pack(anchor='w',padx=12,pady=8)
    ttk.Label(root,text='界面账户标签（无需账号号码）：').pack(anchor='w',padx=12)
    ttk.Combobox(root,textvariable=label,values=['未知','明确显示仿真/模拟','显示真实账户'],state='readonly').pack(anchor='w',padx=12)
    ttk.Label(root,text='可选：人工观察最多两只股票，各一行“代码=日期/带时区时间”。\n例如 600000.SH=20260105；示例不是本次真实数据。不填则只查版本。',wraplength=780).pack(anchor='w',padx=12,pady=8)
    sample=tk.Text(root,height=3,width=90);sample.pack(fill='x',padx=12)
    output=tk.Text(root,height=18,width=90,wrap='word');output.pack(fill='both',expand=True,padx=12,pady=8);output.configure(state='disabled')
    def run():
        try:
            need(len(sample.get('1.0','end-1c'))<=162,'MAX_TWO_OBSERVATIONS')
            values=[x.strip() for x in sample.get('1.0','end-1c').splitlines() if x.strip()]
            result=inspect(path.get(),login_observed=logged.get(),account_label={'未知':'unknown','明确显示仿真/模拟':'simulation_visible','显示真实账户':'live_visible'}[label.get()],samples=values)
            text=summary(result)
        except Exception:
            code=sys.exc_info()[1].args[0] if isinstance(sys.exc_info()[1],Refused) else 'LOCAL_CHECK_FAILED'
            text='未完成：'+ERRORS.get(code,'输入或本机检查不符合要求；未接入客户端，请核对中文说明。')+'\n错误码：'+str(code)
        output.configure(state='normal');output.delete('1.0','end');output.insert('1.0',text);output.configure(state='disabled')
    ttk.Button(root,text='只读检查本机材料（不会接入 API）',command=run).pack(pady=6)
    root.mainloop();return 3

class SafeParser(argparse.ArgumentParser):
    def error(self,message):raise Refused('INPUT_ARGUMENTS_INVALID')

def main(argv=None):
    parser=SafeParser(description='本机只读准备；无账户/行情连接、无凭据、无写文件。')
    parser.add_argument('--gui',action='store_true');parser.add_argument('--client-exe');parser.add_argument('--login-observed',action='store_true')
    parser.add_argument('--account-label',choices=LABELS,default='unknown');parser.add_argument('--sample',action='append',default=[])
    try:
        args=parser.parse_args(argv)
        if args.gui:return gui()
        result=inspect(args.client_exe,login_observed=args.login_observed,account_label=args.account_label,samples=args.sample)
        print(summary(result));return 4 if result['status']=='REAL_ACCOUNT_CONTEXT_REFUSED' else 3
    except Exception as exc:
        code=exc.args[0] if isinstance(exc,Refused) else 'LOCAL_CHECK_FAILED'
        print(json.dumps({'status':'BLOCKED','code':code,'message':ERRORS.get(code,'请核对中文操作说明；未接入客户端。'),'provider_connected':False,'live_enabled':False},ensure_ascii=False));return 2

if __name__=='__main__':raise SystemExit(main())
