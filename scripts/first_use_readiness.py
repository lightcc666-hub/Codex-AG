"""Read-only checkout readiness before installing or starting any service.

No network, process spawn, credentials, database initialization or permission
changes. A successful probe is not Windows, browser or real-data acceptance.
"""
from importlib import metadata
from pathlib import Path
import re
import sys


def inspect_checkout(root, mode="workbench"):
    if mode not in ("workbench", "offline-research"):raise ValueError("UNKNOWN_CHECK_MODE")
    root=Path(root)
    checks=[]
    def add(name,ok,detail,next_step):
        checks.append({'check':name,'status':'PASS' if ok else 'BLOCKED',
                       'detail':detail,'next_step':None if ok else next_step})
    windows=sys.platform=='win32'
    install=r'.\scripts\install.ps1' if windows else 'bash scripts/install.sh'
    venv=root/'.venv'
    executable=venv/('Scripts/python.exe' if windows else 'bin/python')
    add('project_venv',executable.is_file() and Path(sys.prefix).resolve()==venv.resolve(),
        '检查必须使用启动脚本实际调用的项目 .venv',
        '先运行 '+install+'，然后用 .venv 中的 Python 执行 scripts/manage.py check。')
    add('python',sys.version_info[:2]==(3,12),'.'.join(map(str,sys.version_info[:3])),
        '请使用 Python 3.12；安装依赖后用项目 .venv 的 Python 重新运行检查。')
    missing=[]
    try:
        requirements=[]
        locks=[root/'requirements.lock']
        if windows:locks.append(root/'scripts/requirements-windows.lock')
        seen=set()
        for lock in locks:
            lock_count=0
            for line in lock.read_text(encoding='utf-8').splitlines():
                line=line.strip()
                if not line or line.startswith('#'):continue
                match=re.fullmatch(r'([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+-]+)',line)
                if not match:raise ValueError('LOCK_FORMAT')
                name=re.sub(r'[-_.]+','-',match.group(1)).lower()
                if name in seen:raise ValueError('LOCK_DUPLICATE')
                seen.add(name);lock_count+=1
                requirements.append(match.groups())
            if not lock_count:raise ValueError('LOCK_EMPTY')
        if not requirements:raise ValueError('LOCK_EMPTY')
        for name,wanted in requirements:
            try:actual=metadata.version(name)
            except metadata.PackageNotFoundError:actual=None
            if actual!=wanted:missing.append({'package':name,'required':wanted,'installed':actual})
        add('python_dependencies',not missing,missing or '锁定依赖版本一致',
            '在项目虚拟环境中运行安装脚本：'+install+'；不要覆盖现有用户数据。')
    except (OSError,ValueError):
        missing=['lock_unreadable']
        add('python_dependencies',False,'依赖锁缺失或格式不支持','恢复完整源码与 requirements.lock，不跳过锁文件。')
    if mode=='offline-research':
        expected=['scripts/offline-research.py','apps/api/offline_research.py']+[
            'examples/offline-research/'+name for name in ('sample.json','reference.json','license.txt','declaration.json','config.json')]
        add('offline_inputs',all((root/name).is_file() for name in expected),
            '离线入口及附带文件存在；原件摘要与许可仍在实际计算时核验', '恢复完整候选源码和附带样本，不跳过原件校验。')
        blocked=any(c['status']=='BLOCKED' for c in checks)
        return {'status':'BLOCKED' if blocked else 'OFFLINE_RESEARCH_PREREQUISITES_PRESENT',
            'checks':checks,'platform':sys.platform,'mode':mode,
            'next_steps':[] if blocked else ['使用 offline-research.py --example --output 新报告.json --confirm-self-authored-research；不启动工作台'],
            'limits':['此检查核对离线依赖与附带合成样例；自供历史研究还须独立许可声明和主数据，不需要Node或队列','Windows原生执行未验收；检查通过不是平台验收',
                '不创建账户、不迁移旧数据、不接真实行情或实盘'],
            'windows_native_verified':False,'real_observation_days':0,'live_enabled':False}
    if windows:
        add('windows_workbench',False,'WINDOWS_WORKBENCH_NOT_VALIDATED',
            '完整工作台保持关闭；可用 check --mode offline-research 检查独立离线候选。')
    index=root/'apps/web/dist/index.html'
    assets=root/'apps/web/dist/assets'
    built=index.is_file() and assets.is_dir() and any(p.is_file() for p in assets.glob('*.js'))
    add('frontend_build',built,'发现构建入口和JS资源（未做浏览器验收）' if built else '前端构建产物缺失',
        '使用 Node 24 与 packageManager 锁定的 pnpm 11.19.0 运行 '+install+'。')
    # Probe the real platform adapter only with the locked environment available.
    # sample() reads kernel identity; do not expose machine/boot identifiers.
    if missing or sys.version_info[:2]!=(3,12):
        add('queue_clock',False,'依赖未就绪，未执行平台时钟探测',
            '先完成上面的环境项，再重跑 check；本旧基线的 Windows 时钟适配尚未合入。')
    else:
        try:
            from apps.api.queue_clock import sample
            sample()
            add('queue_clock',True,'本机队列时钟探测通过；未启动任务或恢复时钟',None)
        except Exception as exc:
            code=getattr(exc,'reason',type(exc).__name__)
            # Only stable reason codes; never serialize arbitrary exception data.
            if not isinstance(code,str) or not re.fullmatch(r'[A-Z_]{1,100}',code):code='QUEUE_CLOCK_PROBE_FAILED'
            add('queue_clock',False,code,
                '等待原线程跨平台时钟适配接回并通过 Windows 真机验收；不要关闭时钟守卫。'
                if code=='QUEUE_CLOCK_UNSUPPORTED_PLATFORM' else
                '保留此错误并使用既有时钟诊断/恢复流程；不要修改数据库或自动清除状态。')
    blocked=any(c['status']=='BLOCKED' for c in checks)
    return {'status':'BLOCKED' if blocked else 'LOCAL_PREREQUISITES_PRESENT',
        'checks':checks,'platform':sys.platform,
        'next_steps':[] if blocked else [
            r'.\scripts\start.ps1' if windows else 'bash scripts/start.sh',
            ('启动后运行 .venv\\Scripts\\python.exe scripts/manage.py diagnose' if windows else '启动后运行 .venv/bin/python scripts/manage.py diagnose')+'，确认 API 与 worker 均健康。',
            '在已授权的本机浏览器打开 http://127.0.0.1:8000，使用启动控制台令牌登录，进入“首次试用”。'],
        'limits':['未验证 Windows 真机或浏览器','未核验已有运行库恢复状态；启动后仍须 diagnose',
                  '未接入原线程未推送成果','真实行情、真实观察与实盘未获准'],
        'real_observation_days':0,'live_enabled':False}


def display(report):
    print('首次使用检查：'+report['status'])
    for item in report['checks']:
        print(f'[{item["status"]}] {item["check"]}: {item["detail"]}')
        if item['next_step']:print('  下一步：'+item['next_step'])
    for step in report['next_steps']:print('下一步：'+step)
    for limit in report['limits']:print('边界：'+limit)
