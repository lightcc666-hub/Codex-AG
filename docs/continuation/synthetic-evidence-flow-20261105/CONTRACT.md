# 可执行合成证据流程

基于旧续作提交 da7c9f5d2ca5005b26683d625921d9163277c074，独立分支 continuation/synthetic-evidence-flow-20261105。当前待确认推送分支仍冻结84314530ec59eda018b054f82a5303d99c039e80；本次不在待推送范围，不包含原线程未推送成果。

## 实际调用链

既有本地合成分页导入 → 实际服务端回执和原件重放校验 → 点分原证券及其绑定保持原样，另生成紧凑代码 → 按每日decision_at选择公司行为修订 → 绑定每日证据摘要 → 观察窗口判断。

读取既有未发布合成INITIAL运行，重新验证当前来源治理和原件。只接受持久来源的synthetic-engineering-only许可标记以及既有桥要求的LOCAL_RESEARCH合成范围；缺失/未知许可、撤回、源摘要变化、原件损坏、未来决策均拒绝。该标记只用于自编合成夹具，不代表供应商许可已核验。

输入symbols为DOTTED_V1，证券池交易所集合必须与window.protocol.exchanges精确一致，防止缺少日历或额外开市市场扩大观察日。actions沿用现有COMPACT_V1契约，不改写行动修订链。window沿用现有窗口契约且所有记录必须synthetic=true。run_id由实际数据库解析，received_at被实际回执时间替换，receipt_sha256由原件行绑定、派生代码、公司行为输入及选择摘要共同计算。每日缺行情、重复证券或公司行为链失败将该日data_status置INVALID，不提升原有失败状态。原件和输入均不修改。

flow_completed表示诊断执行完成，不表示每日合格、目标达成或获准开始。每日错误与window理由必须查看。所有结果真实观察日=0、real_shadow_start=BLOCKED、live_permission=false。

## 运行

使用已安装锁定依赖的项目虚拟环境：

```sh
python scripts/synthetic-evidence-flow.py --var-dir /path/to/isolated/synthetic/store --input request.json --output new-result.json
```

request包含run_id、symbols、actions、window、as_of五个字段。CLI限制4MiB输入，拒绝重复JSON键和非有限数字，使用既有排他0600输出工具，不覆盖结果。退出0表示诊断完成；执行或结构失败退出2；每日不合格保留在成功导出的诊断中。测试已实际通过API创建隔离原件/来源/分页回执，然后启动独立Python进程执行此CLI。测试依赖不可用或测试失败不能标记验收通过。

## 边界

行情绑定来自本地实际接收证据；公司行为原件、许可、available_at仍是合成声明，并非供应商签名或真实服务器收件记录。日历、对账及状态链同样为声明。本次将其时点选择及摘要纳入同一日证据，不声称已补齐真实权威链。历史行情在本次收到，不能反向补算前向观察；即使今天重评并生成有效绑定，BACKFILL仍为零观察日。

未接真实paper运行时、行情或账户；不执行交易、不运行浏览器、不推送。下一步真实接口仍须分别解决权威许可、公司行为原件与接收记录、实际每日账本对账和持久观察状态。
