# CONT30 回滚后受控研究恢复契约

基线私有Codex-AG v0.29.0-rc.1 commit25ed9b7b052b87d4d11b93bc6f0cc431ea92fd87，254源码9927f7fea23eb07c3281237726ce2e20250c53ab9eda9ae53beb6ed6b0e42365，原ZIP保持。依据PRD Q27/Q35/E059/E058和AGENTS。所有实际恢复仅隔离夹具；不操作真实用户安装、不创建外部凭据/付费/实盘/系统权限。

## 本轮交付

本地可信release-manager增加recovery-preview及approve-recovery，恢复可用性不依赖受限API。预览只读业务事实，可创建控制器不可变审查记录。仅处理当前激活来自有完整成功rollback receipt的情形；不把任意失败安装当可恢复。

默认且本版唯一选择：当前rollback receipt明确绑定的retained_branch.restored_copy全量复制；禁止按目录mtime猜最新、逐表自动合并或选旧baseline丢弃新事实。当前受限active必须与rollback来源备份在持久业务数据库逻辑记录、完整schema和业务资产上相同；只允许明示排除worker_presence及控制器日志/sidecars等非业务状态。两个分支任何未解释新事实变化、缺失或结构不兼容都阻断并给定位摘要。所有branch/backup路径严格绑定installation，禁止符号链接。

每个数据库只读一致事务做integrity_check/foreign_key_check，完整表记录哈希与计数不导出敏感payload；持久资产逐文件摘要与backup对应。对所选保留分支列出与回滚baseline的差异和保留情况。全部现有任务/费用/原文/报告/账本保留，不删除/覆盖原目录。

强阻断：任意非终态任务(含QUEUED)、未决费用/训练执行/未知幂等结果、未闭合订单/冻结占用/受限账户/账本hash或金额数量重放不一致、非shadow账户、不兼容包或配置、未知结构、超审查预算。不能以操作者声明覆盖这些错误。活跃流程/worker/锁持有时不能批准。纯预览失败要可读明确原因，不输出凭据/用户payload。

批准必须显式绑定preview_id、preview_sha256、expected_generation、operation_id、idempotency_key、actor、reason、确认短语。再次验证当前activation、完整分支身份、目标可信package/environment/schema/config、controller凭据身份，任何变化STALE。本机actor为声明身份，记录OSuid，不宣称认证自然人。可信build目录为唯一包批准源，摘要不是代码审批。

恢复创建新generation并增加fencing，先独立实际备份恢复、核对全部业务事实/资产、候选只读健康，再切换ACTIVE_RESEARCH。目标包必须与所选分支write schema完全匹配，不在恢复中执行迁移。复制后仅增加公开声明的安全停止状态及审计、runtime版本：stopped=1，旧reason保留审计，不取消任何任务/清零费用/解除账户限制。不会启动服务，后续start后业务仍停止，用户另按既有resume前置条件操作。失败前旧受限指针不动；失败后指针已发布则明确RECOVERY_REQUIRED；日志/断电恢复不自动重试或解除门禁。

计划批准记录包括操作者理由/时间、前后activation/stop值、范围/分支/兼容性/阻断项、事实摘要、候选及复制证据。幂等同键同请求复用，异请求冲突，不重建未知结果。

## 明确边界

当前Linux可信本机控制器，不是对抗同OS用户的沙箱。任意分叉合并、真实券商对账、外部已执行未知状态的裁决不能自动完成。Windows当前控制器硬拒绝，列出可移植代码工作与必须真机验证，不能写成只有未测。全部原始234条仍需审查，不因本轮通过而虚报全目标完成。

## 四轮

1 基线与最小恢复链；2 分支/账本/费用/批准黄金；3 故障、权限、冻结全回归；4 隔离实际进程与CLI用户旅程、旧版兼容、发布静态与远端核验。实际进程验证严格串行；CLI/UI agent与独立reviewer申请独占窗口。

## 审查后的安全政策收紧

预览显示两端预算上限/已花/占用（整数分字符串）和业务STOP；配置、有效预算政策、模型/研究配置、影子策略、晋级/采用授权等选定安全表或预算category/limit不同则RECOVERY_POLICY_CHANGED，保留所有事实并等待单独裁决。本轮不自动恢复较宽政策，也不把合法历史变更称攻击。已结算费用可增加但必须可精确对账。已有全局STOP是需保留的安全事实，不是阻死恢复数据可读的理由；账户受限/未知执行继续强阻断。既有STOP门禁覆盖风险/影子调度，不声称它禁止所有新研究请求；恢复前所有非终态队列阻断确保旧工作不会自发重做。
