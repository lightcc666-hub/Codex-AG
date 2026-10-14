# CONT34 独立预注册黄金用例

状态：PRE_REGISTERED，尚未实现或执行本轮故障测试。独立负责人 `/root/independent_qa`。基线 `37517f3b1fdeaa394640af78816ec48ebd8c3a66`（CONT33 已发布）。本文件冻结验收语义；接口名称可与作者协调，禁止因实现困难降低期望。

## 来源与范围

已读 AGENTS.md、PRD.md 的 RQ-E052（1280 行）、RQ-E007/RQ-E057、Plan.md CONT32/33 后续、agents/roles.yaml、task_contract.schema.json、workflow.yaml，以及 cont33/NEXT-SLICE.md；并核对 library_identity.py、library.py 的当前 schema 与裁决路径。仓库 `.agents/skills` 未找到，未虚称应用技能。

原 E052 要求启动先核对 schema、迁移、租约、发布与停止状态，时钟、磁盘满、关键索引损坏分别有明确恢复流程。本轮仅验收：**完整、健康 research_catalog.sqlite 中缺失 library_import_decision_once 显式 UNIQUE 索引的受控恢复**。E052 仍 partial。FTS、其它索引、物理 B-tree 损坏修复、基表修复、Windows、交易账本均不在修复范围。

固定目标定义为既有业务约束：`CREATE UNIQUE INDEX library_import_decision_once ON library_import_decisions(json_extract(data,'$.receipt_id'))`。允许规范化无语义差异的空白/IF NOT EXISTS；不可将 partial、非唯一、其他表达式、collation 或错误所属表当作等价定义。

## 合成黄金数据与不变量

建立两篇作品、固定旧文献版本、不同来源、一次有效导入裁决和另一待决冲突；保存裁决/来源/回执摘要、任务 attempt/fence、检查点、STOP 理由、预算预留与 NULL 未知费用。仅精确 DROP 指定索引构造可恢复故障。重复/损坏场景另外在隔离夹具注入，保留全部行。

业务裁决现路径总是产生非空字符串 receipt_id，并绑定真实回执与来源。NULL、缺失、空白、非字符串引用均不视为合法空引用；不能利用 SQLite UNIQUE 对 NULL 的例外通过恢复。重复检查必须从基表独立扫描，不依赖目标索引自证正确。恢复不得重新下载、翻译、解析、合并身份或结算费用。

## 黄金反例（冻结）

| ID | 场景 | 必须观察的结果 |
|---|---|---|
| G01 | 新安装与既有完整库 | 新安装显式创建正常 schema；旧库目标缺失重启仍缺失并显示故障，不被 init 或迁移自动修复 |
| G02 | 正常目标 | 诊断健康；修复预览不生成可重复的多余 DDL；已有索引不能冒充待修对象 |
| G03 | 唯一目标缺失 | 可核验读取保留；相关裁决写入阻断，且不能从成功幂等缓存绕过当前故障门禁 |
| G04 | 同名错误定义 | 非 UNIQUE、partial、不同表达式/表/排序定义均明确阻断，不 DROP/REPLACE/REINDEX |
| G05 | 相同 receipt_id 两条裁决 | 拒绝恢复；前后行数、内容和标识完全一致，不删除、不合并、不挑“最新” |
| G06 | 非法 JSON/无 receipt_id/NULL/空白/数组数字布尔键 | 分类为不可信业务数据并拒绝，不能创建一个允许 NULL 逃逸的索引后宣称成功 |
| G07 | 记录摘要、item_id、receipt/source 引用不匹配 | 即使 SQLite integrity_check=ok，依旧拒绝恢复不可信裁决事实 |
| G08 | 其它必需表/触发器/索引缺失、未知 schema 或 user_version | 不能缩成唯一允许目标缺失；保留现场，不隐式补齐其它对象 |
| G09 | integrity/FK失败、损坏库、库不可读 | 拒绝 DDL，给明确受限原因与备份恢复方向，不把部分可读视为健康 |
| G10 | 只读诊断/预览 | 不输出正文或凭据、不改变索引或业务行；预览创建的专用证据允许写入，但不能混作业务变化 |
| G11 | 备份损坏/缺失/摘要不符/不可恢复 | 审批前失败；备份必须实际隔离恢复校验且准确标为目标约束缺失快照 |
| G12 | 预览后裁决、资产、STOP、预算、任务、检查点或安装代际变化 | 每一项 CAS 拒绝；原索引仍缺失；不得跳过变化字段或刷新旧批准 |
| G13 | 预览摘要/目标路径/实现版本被替换 | 拒绝审批；任意 SQL、对象名、跨目录和符号链接不能扩大唯一白名单 |
| G14 | API/worker存活、默认/相对 runtime、进程归属不可读 | 维持 CONT33 停机证据与锁规则，拒绝恢复；不以旧心跳超时替代 OS 停止证明 |
| G15 | 队列时钟阻断或采样异常 | 索引恢复不得清除时钟故障；先走独立时钟恢复，保持 STOP/费用不变 |
| G16 | 正常批准 | 只创建固定索引并同 catalog 事务写唯一审计/成功收据；恢复前后全部权威事实与资产摘要一致 |
| G17 | 同 operation 同请求重放/换请求 | 原回执重放；不同请求冲突；不重复DDL、重复审计或掩盖已经变化的目标身份 |
| G18 | DDL前、DDL后提交前、提交后响应前崩溃 | 真实新进程读回只有“旧缺失状态+无成功回执”或“目标完整+唯一成功回执”；没有半提交 |
| G19 | SQLite FULL、只读、锁冲突、回执写入失败 | 失败不留下成功索引/失败回执混合状态；不吞错、不清理冲突业务行 |
| G20 | 恢复后独立重复 INSERT | 真正 UNIQUE 约束拒绝第二次相同裁决，并保留首次完整内容；不能仅依赖API业务if检查 |
| G21 | 权限角色 | owner/受控本机操作只在明确审批后恢复；researcher/worker/viewer/evaluator不能DDL或扩大权限；actor仅本地声明 |
| G22 | 恢复后的运行状态 | STOP、clock epoch、attempt/fence、预算预留、NULL未知费用、固定文献版本/检查点保持；服务和任务均不自动继续 |
| G23 | 工程发布迁移兼容 | 健康旧 schema 显式迁移可行；缺目标索引的旧库不能借升级自动修复；包定义/实际索引/恢复收据schema契约一致 |

## 建议接口与审批契约

- 只读核心 `diagnose(var_dir)` 返回目标名、固定定义摘要、状态/原因、可恢复布尔、重复数量、完整性结果和能力范围；不得携带业务正文。故障应分 HEALTHY、TARGET_MISSING_RECOVERABLE、DEFINITION_MISMATCH、DUPLICATE_REFERENCE、CATALOG_UNTRUSTED 等，名称由契约协调后固定。
- API 只读入口建议 `/library-index`；root 决定路由命名。既有裁决 POST 进入业务变更前调用健康守卫，且相关幂等缓存重放也须先守卫。
- 本地控制器建议 `preview_recovery(runtime)`、`approve_recovery(runtime, preview_id, preview_sha256, operation_id, actor, reason, confirmation)`；与 CONT33 同样明确声明本地操作者，不新增凭据或网络权限。
- 预览绑定固定目标、schema 与逻辑事实摘要、安装代际/运行目录、实现摘要、验证备份证据、STOP/预算/任务/检查点和时间域。core 与恢复共用唯一DDL常量，不能从输入拼接 SQL。
- 索引 DDL、审计、幂等成功回执必须同 catalog 事务；业务库如需投影另行明确恢复，不能伪称跨库原子。恢复表 schema 初始化必须属于显式新安装/迁移流程，不能为修复方便隐式建表抹掉缺损证据。
- 必须明确规模限制：行数/JSON字节/备份大小与读锁等待有界；超限拒绝可审查，而非截断扫描后宣称无重复。

## 执行计划和边界

四轮按目的分开：分类/业务约束；证据/权限/CAS；事务崩溃/磁盘故障；真实CLI与用户操作闭环及冻结全回归。独立文件 `tests/test_library_index_independent.py`，review目录由独立QA维护，不改作者产品实现。API纯测试可协调运行；所有真实进程测试由root统一串行窗口执行。

当前只有预注册与源码调查，以上全部测试尚未执行。使用合成缺索引案例不等于任意数据库物理损坏修复，不能把该切片通过升级为全PRD或E052整体完成。
