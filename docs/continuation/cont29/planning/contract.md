# CONT29 冻结切片契约

依据 PRD.md 955–959 RQ-Q34、Plan P6B，继续 v0.28.0-rc.1，原始234条保持全量验收基准。父提交17f9cfa844da334c093ca7fcebcfe5d9d6da974c；完整既有246源文件逐字节核验通过。49项v28包/控制器回归在变更前快照上通过。采用互斥文件所有权替代无Git工作区的worktree。

## 数据与金融边界

独立分钟模块，不允许日线模型改频率接入。完整输入schema由 packages/quant/minute_research.py 的TapeInput/ReplayConfig/InitialAccount定义，所有extra字段拒绝。输入明确来源、授权声明、时区Asia/Shanghai、声明交易日及分段会话，不称官方历史日历核验。最多2000事件、20证券、10交易日；事件存Parquet，SQLite仅元数据。时间均带时区；一分钟区间左闭右开，禁止跨会话、午休、跨日聚合。完整OHLC仅在bar_end/finalized/received等可用时点之后使用。迟到修订和重复独立保留，不回写历史决策或重复成交。无成交、停牌、断流分别表示，不伪造正常零量Bar。

预登记MINUTE_THRESHOLD_V1规则、lookback、数量、成本、参与率、延迟与时钟容忍。原始价/整数股数/定点分账本；成交采用后续已完成可见Bar的close加不利滑点，仅使用已完成Bar已知成交量、限价及可卖/现金限制。每证券最多一个待定IOC意图，每意图最多一次成交；不是实时盘口或队列模型。既有持仓必须确认可卖，当日买入不能当日卖；跨日缺重新确认时停止撮合并显式ACCOUNT_CONFIRMATION_REQUIRED。研究报告不得宣称策略收益有效。

## API与任务

GET /minute-research/template 返回自造合成tape/config/account。
POST/GET /minute-snapshots，GET /minute-snapshots/{id}，GET /minute-snapshots/{id}/tape。
POST /minute-replays {name,snapshot_id,config,account} 固定输入、代码和依赖摘要。
GET /minute-replays，GET /minute-replays/{id} 返回全部尝试。
POST /minute-replays/{id}/runs 创建围栏任务；同幂等键只创建一次，失败/取消保留，不重置历史；同清单最多一项活跃、系统最多两项分钟活跃任务。worker只能回传结果，API独立重算后原子发表；现有租约/心跳/取消/围栏不变。
GET /minute-replays/{id}/report 与 /bundle，job_id可选选历史报告。报告不可变，导出含固定输入身份和假设，不自动导出授权行情原件。viewer只读，owner/researcher本地研究，library_worker不能使用分钟接口。全局停止阻止新工作，实盘保持关闭。

## 初始化与升级

普通本地启动创建三个元数据表；受管启动仍不得调用init_db。控制器只接受固定offline-minute-metadata-v1迁移，business.sqlite 0或1→2；真实SQLite事务，校验表/约束/索引/触发器，备份回滚恢复旧版，不提供任意SQL、逆迁移或绕过恢复门禁。实际v28数据schema兼容需单独用旧代码生成运行目录验证。

## 四轮验证与验收范围

1. 既有基线、最小输入→任务→报告链。
2. 独立信息泄漏、成本/T+1/时钟/修订及迁移故障反例。
3. 冻结全后端、前端、恢复/权限/性能工程验证。
4. 发布候选浏览器完整旅程及隔离复现、独立源码/远端核验。

Q34由未实现到部分实现需实际证据；本轮不得标整条完成。未有真实授权分钟数据、实时订阅、前向影子、真实负载持续观测或策略效果证明。Windows未操作，无新外部凭证/付费/券商/实盘授权。新版本仅同步已授权私有Codex-AG，禁止公开Codex-A-。
