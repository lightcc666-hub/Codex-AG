# 桌面启动跨平台故障修正

在已推送18a46bb9基础独立分支 continuation/windows-desktop-startup-20261106。
客观重现：实际运行python -S scripts/history-research-gui.py --check，在中文指引出现之前因pydantic不可用抛ModuleNotFoundError traceback。-S只用于模拟未配置依赖的解释器，不改变已安装环境。原日志before.log保留。

修正：
- 导入业务引擎缺少依赖/原生库时受控阻断。
- 复用既有offline-research只读检查，在创建窗口前核对项目.venv、Python版本、锁定依赖、样例和Tk导入。
- 增加--check，不创建Tk窗口，不读取用户材料/初始化运行库/启动服务/联网安装。
- 预检代码缺失/读取异常、Tk创建失败、窗口初始化和传播出mainloop的异常均返回2并给脱敏中文指引。Tk内部处理的普通回调异常不一定传播到mainloop，本轮不声称全面覆盖事件错误。
- CMD保存Python退出码，pause后明确返回；切换目录失败不继续。CMD仅静态合同测试，不能视为真实cmd.exe执行证据。

最终6个相关文件63测试通过、1条既有Starlette/AnyIO弃用警告、4.57秒。包含实际Python子进程缺依赖与无显示预检、Tk缺失/创建失败/预检异常替身、桌面核心报告/取消/重试、CSV/模板入口和Windows工作台阻断。
没有开启Windows虚拟机、PowerShell或Tk窗口/浏览器，没有重复全套/前端构建。

独立审查首次指出预检脚本缺失会绕过异常处理，已补DESKTOP_CHECK_FAILED与敏感路径反例；原测试日志与最终日志均保留，未弱化守卫。
Windows完整工作台仍由start.ps1/manage硬阻断；普通队列时钟仍依赖Linux，候选会话路径只接受测试后端。Job/ACL/受限句柄/后代退出/恢复持久化/存储防回滚仍缺原生证据，未启用候选生产路径。
用户本机最小验收见docs/WINDOWS_RESEARCH_ACCEPTANCE.md：全新目录安装、只读桌面检查、CLI合成报告及拒绝覆盖、窗口/文件选择/取消、CSV转换/许可拒绝。明确缺原生GUI完整成功链。
本轮未改费用或研究计算；真实行情、账户和实盘均未接入，历史回填前向日0。源18a已推送分支不变，本轮不推送，不覆盖旧安装/生成项目备份。精确提交后检查记录在外部final.json。

最终独立只读复核：/root/review_action_pit确认预检异常缺口已关闭、验收文档边界清晰，无剩余阻断；没有重测或运行窗口。
