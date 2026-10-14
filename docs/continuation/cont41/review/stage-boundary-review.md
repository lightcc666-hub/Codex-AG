# CONT41 S1 交付边界独立复核

复核者：`/root/final_qa`。结论：**当前阶段表述有条件接受；不得据此标记全 S1 DONE。** 本次仅静态原文、矩阵、浏览器脚本和已有记录读回，没有运行测试、服务或安装，也没有更改源码、根发布文件或需求矩阵。最终完整后端在审查时尚无 final-backend.json；本文件不是最终五门验收 PASS。

## 可以核查的交付

CONTRACT、RUNBOOK、SHADOW-READINESS 和 PROJECT-DELIVERY-PLAN 均已区分合成工程旅程与原 S1 全部验收。当前矩阵 234 条，19 implemented / 185 partial / 26 not_implemented / 4 blocked；P002、P010、Q19、Q20、Q21、Q32 保持 partial。未发现将真实数据、策略有效性、Windows 或 60 日前向观察标为通过的文字。Plan 的“日线可信研究旅程”标题必须与正文限制一同引用，不可单独用作全阶段完成声明。

最终 build/frontend/package/browser 四份记录实际 exit_code=0，均绑定 337 源摘要 `8ef079ff48bb9befaf56195892267bf15985ed2446590ffca424d513a227f707`。这只支持当前工程范围；本次不替代独立 QA 的五份最终记录及产物字节终审。

`browser-comparison-test.cjs:14–32` 使用真实认证 API 准备自著合成行情、参考日历、模型训练和固定预测；随后浏览器完成版本选择、保存目标、明确预填比较、固定协议、真实 worker 五臂报告、导出、新尝试复现和刷新。源脚本及 comparison-browser-summary.json 明确 synthetic=true / actual_backend=true。这是实际后台与浏览器协作的工程旅程，不能表述为 mock 结果，也不能表述成从空白机器起用户全程点击导入和训练的无代码验收。RUNBOOK 最后一节对这一边界说明准确。

P018 原 PRD 144–149 明确允许标注替代环境，独立 p018-final-assessment 已记录安装、导入、微算、保存及新进程重读、资源和两次失败。接受其 Linux 替代小试 implemented 裁决，不把 Windows 缺失当作本条永久阻塞。该小试复制早于最终根元数据，不能声称其四根文件与最终发布逐字节相同；源/锁小试与最终包验收各有适用范围。

## 必须继续保留的内部工程缺口

| 原条款 | 当前支持 | 尚未闭合；不可全部归咎外部 |
|---|---|---|
| P002（PRD 42–47）、P010 | API 准备合成输入与 UI 目标比较链、报告刷新 | P002 完整用户现场无代码旅程和重启可查询验收仍需整体记录；P010 自然语言问题到精简字段、预览、参数回链及下一建议仍有软件引导缺口 |
| Q19（第13章） | 固定五臂 MetricsSpec、EW 相对统计、未知原因 | 其它单组合入口统计整合、预测分组稳定性/缺失诊断、持仓周期及退出归因、通用负债等内部缺口；真实容量另有外部证据要求 |
| Q20 | 保留各臂、明确事后暴露，不自动选优 | 跨计划搜索预算、多重推断、完整消融仍属工程/方法治理缺口；年份状态及真实前向证据单列 |
| Q21（PRD 892–895） | 当前环境逐臂账本/净值/协议/统计核对，有界引用索引 | 统一 experiment API、治理/门禁/日志/许可完整包及完整实验重建尚缺；P018 的微算安装不是证据包驱动完整基线重建。whole_experiment_reconstructed=false 不得消失 |
| Q32（PRD 945 起） | 既有影子 ReportPolicy 和本轮比较日/周/月观测展示 | 完整周期治理与报告口径整合、相对基准、换手/集中度变化、月度归因、税费前后配置仍未完成；无需等待真实数据才能继续相应工程 |

## 外部输入与阶段阻塞

P019/P020 仍需合法真实来源、许可用途、字段/证券/日期覆盖、公司行为/状态变化样例及 available_at 依据。真实服务端 API 的合成输入不能证明真实供应商接口、PIT 覆盖或数据真实性。P002 原文要求约定 Windows 机器用户验收，Linux 小试不替代此平台要求。

策略结果仍 INCONCLUSIVE，历史方法暴露 POST_HOC；工程计算成功不等于策略有效。影子当前有效真实观察 0 日；固定策略/输入/费用/风险协议、真实日历更新、缺数停止、恢复与账务对账门禁满足后才开始累计至少 60 有效交易日。不能用历史回放、合成日历、测试数或 Agent 数量折抵。影子不要求券商实盘账户先就绪；实盘始终关闭，不新增凭据、付费或扩权。

可交付用语：最终门禁全部通过并完成远端读回后，交付“CONT41 合成工程研究旅程及 Linux 替代安装小试”；原 S1 真实授权样本/目标机器用户验收及上述内部工程缺口仍保留。尚不能使用“完整 S1 已完成，仅等用户提供数据”作为结论。

## 本次读取版本

以下 SHA256 为本次审查快照；后续矩阵/阶段文档合法更新不应冒充同字节审查。

生成 UTC：2026-10-14T09:22:56.666259+00:00

- `PRD.md`：`28d1200e72437c73075f05fe6afbb0db192b1a19e6caa0c3e6b575d549f50e8a`
- `Plan.md`：`077a4525ef6b7416029211f9bf01360f45888332c11306156f123eeccabb069f`
- `docs/requirements-audit.json`：`d4046764c3f02b53ff00f7313611c5bea095db3cdc984a8715f3b573bc269fb7`
- `docs/PROJECT-DELIVERY-PLAN.md`：`873e6a9eb73e4946ce3048f0415bfc50171db3e0e78635067b220da2a5a979b3`
- `docs/continuation/cont41/CONTRACT.md`：`1e6e720ca425f6faa165e390b04beed937dd5c11051a1ee4b27204dd0df0d5d0`
- `docs/continuation/cont41/RUNBOOK.md`：`c4651283b39a316b321dc17ef06a7a51dde1856284070765e2b88862ad81b62e`
- `docs/continuation/cont41/SHADOW-READINESS.md`：`ccd660cb85538fb55adfbbc2b67c26d9f97be21c4f0e9acf35529a0981a06a89`
- `scripts/browser-comparison-test.cjs`：`43b53120492ef2997486bf95fdf99760f82b11d126673511aa6c186da459c8e1`

## 补充复核：真实影子模式存在内部实现门禁

再次只读核对更新后的 SHADOW-READINESS 与现行代码，确认缺口真实存在：`shadow_runtime.py` 的账户 mode 仅允许 `SYNTHETIC_SHADOW/BACKFILL`；策略登记约166/172行要求模型输入、参考日历、公司行为、资金流与规则明确合成，日观察约210行以 `SHADOW_INPUT_SCOPE` 拒绝非合成快照。`shadow_engine.py:30/38` 再次约束合成 ridge 模型及合成参考/事件输入，不能通过仅改入口标签绕过。

与之相对，`shadow_reports.py:266–271` 对有效真实观察要求 synthetic=false、mode=SHADOW、real_forward_verified=true，并继续核当日决策时点。现有模拟运行不是满足这些证据的真实影子入口；实际有效观察仍0日。

因此除了合法真实数据与许可，**还必须实现并独立验收真实影子 mode、数据/日历/规则 adapter 与版本绑定、当日可用性和真实前向来源验证、有效日计数及恢复对账**。这属于内部 WP8/S3 工程工作包，不是单纯外部输入阻塞。不能承诺用户提供数据后现版本即可启动真实影子，也不能删除合成守卫、篡改 provenance 或重标历史模拟以累计60日。本轮CONT41未扩大该能力，实盘继续关闭。

更新后的 SHADOW-READINESS 已明确列出上述内部工作包，表述接受。复核时该文件 SHA256：`4d60e7d496eca9f7fc8fd9b288b9d7c967952050cf05c5429d1204a3ae503d5d`。本次只追加本审查文件，没有执行测试/服务或更改产品代码。
