# BaoStock 合成响应准备与实际网络阻碍

2026-11-09，基线4e3ebce8aa5070dead486b50850dcbae2d6a85fd。本轮允许小量只读样本，但实际网络政策不允许数据端点，因此没有获取行情，已完成默认关闭的合成投影验证器。没有安装SDK/pandas、创建凭据、登录、交易、浏览器操作、修改安全设置、删除、备份或推送。

## 核验事实

当前受管环境observations_current=true、网络restricted/enforced；HTTP无BaoStock域，原始TCP域名/IP授权列表均空。没有对数据端点做DNS或socket探测，不能把政策阻断称作供应商宕机、DNS失败或登录失败。没有自动提出修改政策或绕行。

允许的PyPI元数据读取成功（实际时间2026-11-09T00:55:43.149300+00:00）。[发行元数据](https://pypi.org/pypi/baostock/json)指向官网，版本0.9.4、依赖pandas>=0.18.0。只下载52,424字节wheel到新的/tmp私有目录，完成时间2026-11-09T00:55:56.164483+00:00；SHA256 `0bf71c6069ab5890ff3596632f9c3f8f1fbc6bfcac582c2f9d6a5c11ab2cfaf8`与PyPI公布值相同。未安装/导入或执行包代码；未作发行者签名或独立软件供应链认证，也没有将第三方包加入Git或发行清单。

静态读取wheel确认：

- `common/contants.py:11-13`及`util/socketutil.py:37-41`使用`public-api.baostock.com:10030`原始TCP；另有VIP分支，本轮不使用。普通HTTPS包下载可用并不代表此TCP行情端点获准。
- `security/history.py:20-24`提供`query_history_k_data_plus(code, fields, start_date, end_date, frequency='d', adjustflag='3')`；包内官方示例说明3为未复权。本候选显式提供d和3，不继承或猜测复权。
- `metadata/stock_metadata.py:15-20`提供`query_trade_dates`及calendar_date/is_trading_day（0/1）字段。SDK还有指定day的query_all_stock，但本候选只检查用户明确选定的最多两个样例证券，未实现或证明历史完整股票池。
- `data/resultset.py:54-120`中next会继续取页，空接收分支直接False且不更新error_code；因此next=False且error_code仍0不充分证明完整响应。此为源码静态证据，不是对真实服务器故障注入结果。

父任务已转达独立研究员核对[官方API](https://www.baostock.com/mainContent?file=pythonAPI.md)及[访问规则](https://www.baostock.com/blacklist)，包括免个人凭据登录、串行与日5万次上限。本轮登记这一上游证据，不重复受阻网页；并未实测日配额，也不把5万设成默认请求授权。包软件BSD声明不等同行情用途或保存/再分发许可；用途条款、历史首次可用时间和实际质量尚未验证。

## 本次可运行范围

`apps/api/baostock_candidate.py`仅供可信测试调用，默认关闭，不导入SDK，不注册API，不写运行库。显式synthetic=True并注入内存回调后，构造1个日历及最多2个日线计划，每个计划带项目序号、明确证券/范围/字段/频率/复权。自然日范围最多7天，单响应64KiB、总192KiB、每响应最多7行；同进程非阻塞锁保证不并行调用回调，无重试。它不是跨进程供应商会话锁、每日限额持久计数或任意回调沙箱。回调自身的执行时间及分配内存不受响应字节上限约束，只能注入可信测试函数；不能把实际SDK塞进回调绕过网络政策。

输入为自制JSON投影字节，绝非供应商原始网络报文。request、source_kind、terminal_error_code和COMPLETE_SYNTHETIC等为项目测试信封；其完成声明不能证明真实SDK分页完整。字段名单和查询参数与上述已读源码一致；实际SDK到投影的获取器未接线。

包装层在得到字节后读取本机UTC，保留原字节SHA/长度/本机捕获时间；响应内received_at、ingested_at或available_at字段拒绝。摘要只对应本次投影，本机时间不是可信供应商历史回执，无持久化或防回滚保证。诊断行available_at永远None，不从业务日期、收盘时间或下载时间补造。

验证完整自然日声明、逐日行情覆盖、字段顺序、身份、参数、重复、复权标记、有限数值和OHLC内部关系；不排序掩盖错误、不补缺日。只证明合成内部一致性，不能证明真实交易所日历。成交量/额单位未知、tradestatus/isST语义和历史证券池未验证，均保留为原值和阻断项；零成交不自动判停牌，原值不得落入DailyBar的TRADING/raw/NONE默认值。没有已知单位/时点/主数据前，不调用会发布快照的raw_inputs.normalize。

即使fixture_checks_passed=true，publishable_rows始终空、provider_connected/license_authorized为false、real_shadow_start=BLOCKED、effective_day_increment=0、live_enabled=false。回调异常只返回固定错误，不回显任意路径或秘密。失败清空全部部分诊断行。

## 测试与证据

最终新候选45项与既有RQData/xtdata40项：85通过、1条Starlette BlockingPortal弃用警告，pytest耗时0.17秒，外部监控1.753秒退出0、无停止。首轮82通过的原结果保留；独立审查新增两种缺口，经反例复现3失败6通过36未选择，再修复并完成本轮85项关联回归。原代码用Python相等允许True/1.0序号匹配1，以及\d允许全角数字证券；现要求序号精确int并使用ASCII [0-9]。这些缺陷没有绕过固定关闭的发布/交易边界，但违反精确绑定要求，故予修复。覆盖默认关闭、实际本机时间和摘要、三类伪造时间、日历/行情缺失重复错序、参数串用、非零末端错误/不明完成、错误证券/复权、异常/超限/NaN/布尔数值、同进程并发拒绝及失败后释放。它是合成候选函数验证，不是实际API/SDK/行情旅程。

测试目录 `/tmp/ag-baostock-prep-x41e3o2c`；精简证据 `/workspace/cont54-runs/baostock-offline-20261109`。最终关联组最低开发盘1,158,897,664B、/tmp余4,145,758,208B、内存余3,616,604,160B。保留H股未提交文件及旧现场。

工作图：政策/依赖核查与现有架构只读审查并行 → 静态SDK契约核对 → 有界投影/时间语义 → 合成反例与关联回归 → 独立复核。/root/review_first_use_docs完成既有时间/归一化入口的只读审查；/root/review_action_pit完成独立代码复核并提出上述两项缺口，修复后确认无新增静态提交阻断。测试摘要与代码逐字节对应；这不是实际接入完成。

## 真实只读样本的精确下一条件

需要通过正常设置流程获得`public-api.baostock.com:10030`原始TCP访问能力，确认当前SDK版本/用途允许的最小只读请求，并设计有界超时和可靠完整性检查。现有SDK直接socket并不自动支持环境受管CONNECT路径；不能只加HTTP域名或改代理绕过。实际接线需核实官方支持的传输方式并再次审查。

随后才可在独立环境安装精确版本、串行请求极小沪深范围并记录真实取得时间；数据接收成功也不能补造历史首次available_at、计为60日真实观察或连接交易。原日历/ST/单位/涨跌停/公司行为与许可守卫仍须逐项满足。
