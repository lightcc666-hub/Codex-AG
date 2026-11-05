# 公司行为时点版本：离线开发切片

基线：`59e51beb797bc13ddf59a54f9056dada1a3f798b`，直接父提交为旧 CONT54
`7a73881109831108c8814d612a7a4662e0ecd8cb`。不包含原线程未推送成果。
隔离分支：`continuation/offline-action-pit-20261105`。没有推送。

## 只读核对与选择理由

远端 `continuation/real-shadow-readiness-20261022` 的头提交与指定 SHA 一致。
相对 CONT54 只新增 10 文件、702 行，预检未连接真实运行时。

两项合同缺口均确认存在：

- `shadow_runtime.DailySchedule.max_sessions <= 60` 和 `shadow_engine` 的累计批次上限
  60 不能用于“累计至少 60 个有效日、无效日允许延长”的真实观察。仅提高常数不能解决
  持久每日收据、无效日、重启连续性、版本更换及真实有效日认证；本次不修改。
- 策略登记和 engine 均要求公司行为在冻结时已知。真实后续发布、更正和撤销需要按实际
  可用及接收时点追加版本，不能删除守卫后直接放行。本次先实现可隔离验证的离线选择规则。

## 新模块与契约

`apps/api/shadow_action_readiness.py::select_action_versions(bundle, decision_at=...)`
是标准库纯函数，不读写文件、网络、数据库或运行时。完整合成例见
`tests/test_shadow_action_readiness.py::fixture`。

根字段为 schema_version=`shadow-action-declarations-v1`、source_id、source_event_id、
symbols、versions。股票范围沿用预检的沪深主板符号。每个 action 版本包含：

- action_id、从 1 连续递增的 revision、previous_sha256（首版为 null）；
- symbol、source_id、source_event_id、effective_date；
- 带时区 available_at、received_at；
- status（ANNOUNCED/CANCELLED）、terms_sha256、raw_sha256、
  availability_evidence_sha256、receipt_sha256。

`version_sha256` 为规范 JSON 摘要，不是供应商签名。版本链必须完整、无分叉无重复，
接收时间严格递增，同一 action 不得更换证券身份，来源绑定必须匹配。
未知字段、缺失证据、无时区、非法日期、错误链及格式异常均关闭选择并返回错误码。

决策选择依据 `max(available_at, received_at) <= decision_at`；实际接收前不得使用
已公布信息，生效日不能冒充可用时间。允许决策时已知但尚未生效的事项，以及生效后才
收到的事项；只输出版本引用，不执行任何现金、持仓、价格或税费处理。
更正采用当时可见的最新完整版本；撤销保留 CANCELLED 墓碑，不能删掉历史事件。

`input_sha256` 绑定完整输入；`selection_sha256` 绑定来源、股票范围、决策时点与可见版本。
追加有效的未来更正会改变前者，不改变过去决策的后者。输入顺序不影响选择摘要。
不修改输入，也不返回可变输入对象引用。损坏的未来版本仍导致整个声明包检查失败，
不得把失败当成重新覆盖历史决策的指令。

## 权限与未完成边界

所有时间和摘要都是未认证声明。尚无可信接收回执存储、供应商权限/可用时间认证、
公司行为覆盖证明或防止整条历史被重写的外部可信锚点。空选择不证明没有公司行为。
未来适配器必须先完成这些校验，并对未知/缺失公司行为停止决策。

输出始终 `source_authority=UNVERIFIED_DECLARATION`、`action_coverage=UNVERIFIED`、
`software_integration=OFFLINE_ONLY`、`real_shadow_start=BLOCKED`、
`effective_day_increment=0`、`live_permission=false`。
没有接入既有 readiness v1、API、engine、runtime 或账本；不覆盖既有公司行为冻结规则。
这只是时点选择算法开发完成，不能称真实公司行为接入或真实影子缺口已整体关闭。

## 验证与衔接

执行 `python3 -m unittest discover -s tests -p 'test_shadow*readiness*.py' -v`。
首轮 32 项通过，包括 11 项新增时间线测试以及既有 21 项预检测试。
覆盖迟到、接收等号边界、未来生效、更正、撤销、旧决策摘要、UTC 等价、重排、缺链、
重复、篡改、身份更换、来源事件更换、非法输入、缺证据与持续阻断授权。
独立反例与最终结果另见 REVIEW/EVIDENCE。

未来先实现可信来源/接收回执与不可变公司行为注册表，再由 resolver 生成受信时点输入；
之后独立验收纸面账本的公司行为处理。60 有效日续期应另立持久状态工作包，不能依赖
本选择器，也不能把这里的合成测试计为任何真实观察日。
