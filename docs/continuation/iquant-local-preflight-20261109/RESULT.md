# 国信 Windows 本机只读准备：交付记录

本轮基于 `41fd3826c630b20c87c9f0e88de9ab88561c05a3` 实现本机检查工具和[中文操作说明](../../USER_IQUANT_READONLY.md)。它读取选定本地 EXE 的数字版本，并检查最多两个用户抄录的行情时间格式；没有连接国信、SDK、行情或账户。真实有效观察日增量为 0，实盘保持关闭。

## 实际交付与边界

- `scripts/check-iquant-local.cmd` 使用已有项目 Python 启动中文 Tk 窗口；已有普通 Python 3.12 也可按说明运行单文件工具，无新增依赖。
- 仅读取 Windows 系统版本资源，不加载或执行目标程序；拒绝网络/设备路径、重解析路径、超限文件及资源。数字版本不是厂商签名、正在运行版本或 API 兼容证明；元数据前后检查不能保证对抗恶意本机路径替换。
- 用户先在本机登录，再勾选人工观察。未知或“仿真”标签都不会授权 API；“真实账户”标签会在文件读取前拒绝。供应商对象完全不访问，账户、行情、下单和撤单调用为 0。
- 行情时间是人工抄录，日期不补时区/收盘时间。检查时间来自本机时钟，不能冒充接收回执或历史首次可用时间。工具无凭据输入、文件保存或上传功能。
- 本轮修复了独立复审发现的 Tk 文件选择/回调异常可能输出原始路径和 traceback 的缺口；改为固定错误码，新增取消、重试、显示自身失败测试。

## 官方资料与缺失事实

2026-11-09 重新核查[国信 2019 年 V1.0 手册](https://www3.guosen.com.cn/guosen/newxwfiles/20190902/1567416998056.pdf)。`ContextInfo.do_back_test` 是回测标志，`STOCK` 是资产类型；本轮所读手册未提供足以认证当前会话仿真身份的契约。它们不能被改造为权限证明。公开[账户页面](https://www.guosen.com.cn/gs/iquant/account.html)的协议和申请说明也不能证明用户权限。

历史行情方法的显式日期范围、未复权及不填充停牌参数仅保留为将来探测计划，本工具不执行它。尚缺实际客户端版本的兼容证据、可信仿真会话/只读权限接口、行情单位与时间语义和用途许可。若只读行情独立于账户，仍须先核验官方通道契约，不能编造 SDK 接口。

本地实现依据微软 [GetFileVersionInfoSizeW](https://learn.microsoft.com/en-us/windows/win32/api/winver/nf-winver-getfileversioninfosizew)、[GetFileVersionInfoW](https://learn.microsoft.com/en-us/windows/win32/api/winver/nf-winver-getfileversioninfow)、[VerQueryValueW](https://learn.microsoft.com/en-us/windows/win32/api/winver/nf-winver-verqueryvaluew) 和 [VS_FIXEDFILEINFO](https://learn.microsoft.com/en-us/windows/win32/api/verrsrc/ns-verrsrc-vs_fixedfileinfo)。仅取固定数字版本，不回显任意文件资源字符串。

## 验证与保留现场

最终针对源码摘要记录于 [evidence.json](evidence.json)：**36 passed，0 failed，0 skipped，0 warnings，0.16 秒**。Linux 上执行假 Win32 函数/文件和拒绝任何访问的假供应商对象测试，未执行 Windows、原生 Tk、浏览器、国信客户端或 SDK。独立复审见 [review.json](review.json)。未改前后端业务运行时，因此没有重复前端构建或长程模拟回归。

最终命令使用 `--noconftest -p no:cacheprovider`；隔离目录为 `/tmp/ag-iquant-local-_bv4mgxf/checks-isolated`。覆盖数字版本、中文/空格路径、网络及重解析拒绝、资源大小/指针/签名/文件变化、身份未知与真实账户拒绝、零供应商调用、时间/证券格式、敏感异常不回显、取消和重试。并不证明 Windows 原生行为。

前两轮分别 33 / 34 项通过，均保留一条 Starlette BlockingPortal 弃用警告。仓库 conftest 在各自新 `/tmp` 目录生成了纯合成 bootstrap SQLite 和本地应用 `auth_tokens.json`；未读取令牌内容，未使用任何用户/供应商凭据。它们来自测试夹具而非交付工具，全部保留未删除。最终独立运行没有加载该夹具，没有生成应用数据库或凭据。

完整小日志、资源监测和旧证据均在 `/workspace/cont54-runs/iquant-local-preflight-20261109`；`final-evidence.json` 为最终索引，原 `evidence.json` 保留为早期中间结果，不能引用为最终验收。最终 JUnit 为 `checks-isolated-junit.xml`。工作区内索引已更新为最终结果，源码摘要和保护文件摘要可复核。

所有监测均未触发停止；任务测试的最低内存余量约 2.74 GiB，临时文件全局峰值增长约 3.06 MiB。证据收尾时开发盘约 1.075 GiB 可用，开发盘增长约 0.15 MiB，低于 8 MiB 预算。提交后的精确资源和 SHA 另记外部 `final-state.json`。

## 交接

用户可以依中文说明在本机运行检查；所需非敏感事实仅为实际版本、界面是否明确仿真，以及该版本的官方身份/只读接口说明。不需要密码、token、账号、持仓、截图或完整日志。本候选尚未推送，旧远端分支没有本轮文件；也未将它加入已有发行清单或声称已交付安装包。

下一步是 Windows 原生检查及上述官方权限事实；在此之前自动接入持续阻断。没有解除任何既有真实数据/交易守卫，没有删除、备份或推送，H 股未提交文件未改动或纳入提交。
