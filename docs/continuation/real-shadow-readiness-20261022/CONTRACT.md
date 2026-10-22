# 真实影子受控接入：核查与第一功能切片

日期：2026-10-22（上海）。状态：前置诊断切片；不是完整接入、发布验收或启动批准。
基线 main：`7a73881109831108c8814d612a7a4662e0ecd8cb`。
开发分支：`continuation/real-shadow-readiness-20261022`。

## 实际核查

读取根PRD、Plan、AGENTS、agents角色/任务schema/工作流、ADR001、README、CONT41准备清单、CONT54检查点，以及下列固定提交源文件。PRD/Plan已有历史阶段记录，最新状态以CONT54首段和实际代码交叉核对。

| 文件/接口 | 实际行为 | 结论 |
|---|---|---|
| shadow_runtime.AccountInput | 只接受SYNTHETIC_SHADOW/BACKFILL | 不存在可直接打开的真实账户模式 |
| shadow_runtime.create_strategy | SHADOW_SYNTHETIC_ONLY，模型/日历/动作/资金流/规则均受限 | 数据源填完也不能启动 |
| shadow_runtime.register_observation | SHADOW_INPUT_SCOPE拒绝非合成、有修订及超过20000行的输入 | 不可删除守卫直接放行 |
| shadow_engine._validate | 合成ridge、参考和动作守卫 | 独立执行层同样阻断真实输入 |
| shadow_runtime.make_run | synthetic=true、real_forward_verified=false、valid_forward_observation=false | 不产生有效真实日 |
| shadow_reports.build_shadow_review | 按策略、起点、日历、当日决策、精确账本、真实来源排除；日期去重；>=60判断 | 计数逻辑存在；内部布尔标记依赖runtime认证，不是来源认证机制 |
| data_continuity.SourceVersion | 仅SYNTHETIC_PAGED/MANUAL_FILE，用途LOCAL_RESEARCH | 不含经过验收的真实供应商连接器 |
| data_continuity.source_state/eligible | qualification=UNKNOWN；校验撤回、到期、来源事件版本 | 有声明和治理，不等于合法使用权已核验 |
| reference_data | 手工来源声明，provider_verified=false；沪深自然日覆盖与available_at一致性 | 一致性校验不证明交易所来源权威性 |
| CONT54 CHECKPOINT | 真实前向0/至少60，真实授权未知，Windows/真实接口未验 | 记录确认，未读取用户运行数据库，不声称现场数据库重新统计为0 |

额外发现：DailySchedule最多60会话、engine累计批次最多60；真实模式必须支持无效日不计数且可延长观察，不能把60次运行当60有效日。当前冻结时预知全部公司行为的合成假设不能照搬；需真实公司行为按到达时点追加版本，旧决策不回写。

## 本次已实现范围

`apps/api/shadow_readiness.py`：标准库纯函数 `assess_readiness(bundle, checked_at=带时区时间)`。离线检查来源声明、许可用途与有效期、证据摘要、来源事件绑定、冻结策略/模型/费用/风险等版本、事前登记、逐交易所日历、接收与决策顺序、available_at证据、缺数、重复、质量和数据陈旧。输出输入摘要与稳定错误码。

所有输入都视为未认证声明。许可摘要与人工审查摘要只能证明引用关系；本函数不读取证据正文、不验证供应商账户或许可真实性。结构全部合格仍输出授权未核实、真实启动BLOCKED、有效日增量0、实盘false。这是安全可测的第一个功能切片，不宣称完整软件接入。

`scripts/check-shadow-readiness.py`：本地CLI，最大1MiB，重复JSON键及NaN/Infinity拒绝；用系统实际时间检查，不联网、不读取密钥、不写数据库。退出0仅指声明一致性通过，绝不表示允许运行。

已有runtime/engine/reports/来源模块未修改。无API路由、数据库迁移、供应商请求、自动日程或实盘变更。

## v1输入契约

以 `tests/test_shadow_readiness.py::fixture()` 为完整合成可运行示例。根仅允许schema_version/source/protocol/calendar/observation五项，禁止外来verified/live授权字段。

| 对象 | 必填字段与语义 |
|---|---|
| source | id/version/provider；synthetic严格布尔；state=ACTIVE；event_id绑定当前治理事件；license_evidence_sha256和review_evidence_sha256；reviewed_at/valid_from/expires_at带时区；scopes至少LOCAL_CACHE、DERIVED_RESEARCH、FORWARD_SHADOW；retention=RETAIN_AUDIT或METADATA_ONLY |
| protocol | id/frozen_at/start_date；versions含strategy/model/universe/calendar/fees/risk/corporate_actions/code/simulator的SHA256；source_id/source_version/source_event_id；symbols为唯一沪深主板代码；max_age_seconds为1—86400整数；missing_policy=STOP_NO_FILL_NO_COUNT；execution_scope=ISOLATED_PAPER_ONLY；恢复/对账证据SHA256 |
| calendar | version_sha256绑定冻结版本；evidence_sha256；synthetic；sessions逐个覆盖股票池涉及交易所，每项exchange/date/is_open/available_at，不得以工作日推断真实交易日 |
| observation | business_date/decision_at/received_at；mode=FORWARD_CANDIDATE；synthetic与source相符；source_event_id；missing_symbols必须空；rows覆盖冻结股票池 |
| row | symbol/event_time/available_at/ingested_at/availability_evidence_sha256/raw_sha256/quality；quality=PASS；同日行情且event<=available<=ingested<=received<=decision<=checked_at |

此首片仅验证同日收盘输入声明，不能验证实际OHLCV或生成成交；真正日线策略最早下一可交易时点模拟成交，不能使用当天完整bar后回填当天成交。

## 后续完整最小实现合同（尚未实现）

1. **权威来源登记**：保留CONT50声明，不把purpose从LOCAL_RESEARCH原地改成已批准影子。新增不可变许可审查记录，绑定用户主体、供应商/端点、证券/字段/频率/时间范围、缓存/衍生处理/自动更新/保留删除权、有效期、证据正文摘要、审查人及时间。凭证仅存安全引用。UNKNOWN/REVOKED/EXPIRED不得获取或新消费。
2. **受控导入适配器**：先支持用户现有合法文件通道；在线供应商实现等待接口与权限输入。服务端从原件和接收回执派生provider_verified及有效可用时间，不接受请求体verified=true。记录event_time、供应商published_at及依据、服务端received_at/ingested_at、快照摘要、版本/更正、单位。实际决策effective_available_at不得早于真实接收时点；历史导入始终不计前向。
3. **来源撤回**：接收、决策提交、每日最终确认均在写入协调锁下重查最新授权事件；撤回和恢复更换事件，旧待处理运行不能自动复活。停止新的数据消费与决策，保留已生成审计事实；按许可删除原文时保留允许留存的元数据/摘要并说明无法再现。不得假定所有许可都允许无限期保留原件。
4. **冻结协议与真实日历**：固定策略/模型/股票池/代码/费用/风险/模拟成交假设/资金/运行日程，必须早于首观察日。日历来自经核验来源，按SH/SZ完整覆盖，版本及可用时间可追踪。策略重大变化新开观察队列；公司行为按实际到达追加，影响判定不可追认旧结果。至少60有效日，不以60批次截断。
5. **每日记录与缺数**：业务唯一键(account,strategy_version,business_date)，状态WAITING_DATA→VALIDATING→DECIDED→PAPER_EXECUTED→RECONCILED→FINALIZED或INVALID。禁止客户端提供有效日字段。缺失、过期、迟到、未知停牌/公司行为、未对账及权限变化都记录原因且不计日；不填零、不补造，不将事后恢复日改为有效前向日。真实停牌需权威状态证据，不能当普通缺行情。
6. **隔离与恢复**：独立纸面账户/账本/配置，无券商密钥/报单接口。STOP跨重启保持；意图/成交幂等、租约围栏、事务收据，重启先核对来源/版本/账本再继续。提交前重查授权及STOP，暂停不重置风险额度。
7. **有效日派生**：从不可变真实来源回执、实际同日决策时间、冻结协议、权威日历、连续性、精确估值及模拟成交对账派生证明；只有受信resolver可交给build_shadow_review。复核去重按策略/业务日；历史更正追加失效引用，报告保留截止时点。合成/回放永远0增量；达到60仍不自动批准策略或实盘。

接口实施顺序：许可/来源resolver → 服务端接收回执与原件绑定 → 真实参考版本/冻结协议 → 独立真实paper engine → 持久DailyRun/恢复/对账 → shadow review可信适配。每步先合成故障验证，接入真实样本后另外验收，不能通过前置检查跳过余项。

## 验证、限制与外部输入

运行：`python -m unittest discover -s tests -p 'test_shadow_readiness*.py' -v`（仓库根目录）。标准库直接加载纯模块，不需要安装完整研究依赖。针对现有守卫的测试仅静态断言，非旧服务集成回归。完整后端/前端/浏览器/Windows/供应商验收未执行，不能沿用CONT54 3148通过数宣称本分支全量通过。

需用户提供（不在对话粘贴密钥）：现有供应商/合法文件渠道、许可条款与授权主体及用途证据、接口文档/脱敏真实样本、available_at依据、证券与日历覆盖、更新时刻和延迟；明确拟冻结策略/股票池、模拟资金、费用风险版本、运行时间与承载环境。没有这些输入仍可开发软件，但不能确认真实授权或正式启动。

| 状态 | 本次结论 |
|---|---|
| 软件接入完成 | 否：仅新增前置检查；供应商与真实runtime未接通 |
| 真实数据授权确认 | 未确认；未购买数据、未调用真实源 |
| 真实影子启动 | 未启动；既有守卫保留 |
| 60日观察达标 | 未达标；CONT54记录0日，本次新增0日 |

正式启动还需：授权及真实样本验收、完整真实paper切片定向与独立验收、冻结策略/成本/风险/真实日历、连续运行和缺数停止演练、重启恢复/对账合格。首日从实际满足条件后的真实运行产生，不能追溯至本报告日期。实盘持续硬关闭，未来任何实盘仍需独立准入及明确授权。
