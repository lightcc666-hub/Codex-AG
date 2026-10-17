# CONT52 第三环境容量独审

审查身份：capacity_review（独立子 Agent）；日期：2026-10-17 UTC。仅访问本次新环境，未访问、唤醒或修改旧环境，未安装依赖、运行测试或删除现场。允许修改仅本审查文件。

结论：**容量算术支持有条件 GO；昂贵全集须先落实下列执行约束。** 这不是最终产品验收或发布批准，也不是无限重试保障。

## 输入与实际逐盘观测

已读取 AGENTS.md、PRD.md、Plan.md、docs/PROJECT-DELIVERY-PLAN.md、agents 三份协作文件、234-baseline.json、CONT52 task/new-environment 合同、CHECKPOINT、acceptance、candidate-2-capacity、resume-capacity、preservation-coverage-plan，以及当前 harness/common.py、runner.py、preserve.py、README。PRD 与计划沿现有五臂七场景范围，234 条状态仍 19/185/26/4；本容量审查不更新需求完成度。

| 挂载 | device | 可用字节 | 可用 inode |
|---|---:|---:|---:|
| /workspace | 27 | 31,706,374,144 | 2,095,383 |
| /tmp | 33 | 9,439,002,624 | 2,304,980 |
| /dev/shm | 36 | 9,441,337,344 | 2,304,999 |

前一观测 workspace 31,706,390,528 B；16 KiB 差额来自并行小型文档写入。各挂载分别核算，不能相加作为 workspace 预算。/usr/bin/chromium 存在；requirements.lock 有29条精确版本约束。依赖实际安装、pip check、浏览器启动与兼容性由执行方另行举证，存在文件不等于运行成功。

## 本轮预算审计

root 提议增量：依赖 1、预检 0.5、单次后端 6、全部前端/构建/浏览器/隔离包 1.5、冻结/导出/证据/Git 1、归档 2、完整恢复 8、失败增长缓冲 5.5、不可用保留量 2，单位均 GiB；合计 **27.5 GiB = 29,527,900,160 B**。相对最新观测还有 2,178,473,984 B 未分配；预算中的2 GiB保留量也不能作为正常产物写入额度。正常可写规划合计25.5 GiB，不能在27.5 GiB都写满后再声称仍保留2 GiB预算。

旧实测单后端分配 5,779,365,888 B，6 GiB 比该观测多约11.5%；旧单恢复分配 5,785,407,488 B。旧后端压缩约750 MB，以本轮后端1 GiB压缩cap及其他归档合计1 GiB为初始切分合理，但压缩率非保证。旧14,785,998,848 B只是后端与其保全下限，已明确不作为本轮放行门槛。

8 GiB恢复不是所有其他条目同时达到上限时的足够保证：预检0.5 + 后端6 + 前端/浏览器/包1.5已用满8，证据/冻结快照以及新增失败目录的恢复还需空间。必须按不重叠来源实际 allocated/logical 内容重新分配5.5 GiB缓冲；失败原件、归档和恢复的新增量一起记账，不能仅记录失败运行体积。该缓冲不保证再跑一次完整6 GiB后端并归档恢复。超预算应停止，不删除、不自动重跑。

## 启动前须落实的执行约束

1. 新增本第三环境预算与完整覆盖清单，保留历史预算/19组旧收据原文。现有 planning/preservation-coverage-plan.json 是旧环境结果，不是新轮覆盖计划。新计划需列本轮所有预检/失败/正式运行目录、依赖位置、冻结快照与证据、包输入/输出及收尾元数据的覆盖或明确保留方式；避免嵌套重复归档、档案归档自身。安装依赖保留原件与锁/版本核验，不要求复制旧环境依赖。
2. runner/preserve 仍硬编码旧基准32,034,643,968 B，README仍引用candidate2。该数值比当前free高328,269,824 B，当前累计监控会更早停止，不能将其描述为新环境实测基准。冻结前将新预算/监控口径明确统一；监控累计写入上限应扣除2 GiB保留量，或证明free阈值等价更严格。
3. 每一正式相位显式提供 --remaining-budget-gib，并按已占用与尚待归档/恢复完整峰值更新，不能使用默认21代替计算；容量检查包括/tmp至少1 GiB、workspace至少2 GiB。TMPDIR/TMP/TEMP指向持久workspace；临时下载/cache增量上限2 GiB且避免重复安装。
4. 监督器每秒监控为尽力采样，非配额；大写入可能跨限。阶段产物达到子预算即停下一动作并重新核算，不把总包络当单一测试可消耗额度；失败跨限尾部保留。每次归档须满足 logical + 显式archive cap + 2 GiB，恢复前再次检查，并额外留意allocated/文件系统元数据增长。
5. 所有现场静止后，preserve.py可对普通内容SHA256、mode、uid/gid、mtime_ns及symlink目标逐成员核验；要求非空文件，完整恢复，保留原件。socket仅记录不可恢复；ACL/xattr/atime/ctime不属此便携合同，文件恢复不等于完整应用运行恢复。日志/收尾元数据截止时间必须显式记录，不能将较晚文件冒称纳入早先归档。

上述约束落实并重新逐盘测量后可启动受控依赖与预检，再由完整执行前预算读回放行全集。未发现必须清理旧文件或访问旧环境的理由。Windows、真实数据/接口与至少60交易日前向观察仍独立待验，实盘关闭。

## 第三环境预算文件复核补充

已回读 planning/third-environment-budget.json（at 2026-10-17T15:23:42.038086+00:00）。环境ID、精确源SHA、新runtime/preservation路径、逐盘初始free、27.5 GiB分类总和及8 GiB恢复越界需独审再划拨一致；phase runtime分配0.125+0.25+0.75+0.375=1.5 GiB，后端6 GiB。超时/日志限额和观测文件上限已明确。

当前审查状态：**DEPENDENCIES_GO_FINAL_SUITE_PENDING_REVIEW**。允许在1 GiB持久依赖、2 GiB tmp下载增量及逐盘保留量内准备可信锁定依赖并核验；未发现阻碍此低风险准备的其他容量问题。依赖不重复下载浏览器；安装前后记录实际占用，依赖预算超出即停，不以缓冲自动豁免。此为预算审核，不新增用户授权。

昂贵全集仍待harness新基准/phase限额实现独审，以及新轮保全覆盖明细、真实封存前提与迁移预检和最终冻结。每阶段remaining_required_bytes必须不小于执行时完整剩余包络；应在启动前按实际已发生占用读回核算，不凭静态值自动通过。

## 9 GiB恢复与新轮覆盖计划补审

已再次读取 third-environment-budget.json 和 third-environment-preservation-plan.json。批准将原失败增长缓冲的1 GiB明确划拨到完整恢复：恢复9 GiB、剩余缓冲4.5 GiB、总27.5 GiB不变。9 GiB现可覆盖0.5 GiB预检+6 GiB后端+1.5 GiB其他运行+1 GiB冻结/导出/证据分类上限；额外文件系统分配及失败增长仍须逐项实测计入4.5 GiB缓冲。max_increment_bytes=27,380,416,512（25.5 GiB）已正确扣除2 GiB不可写保留量。

新覆盖计划包含全部新runtime子树、预检与冻结证据、harness副本、收尾metadata快照、可能新增pytest cache/var，依赖原件与锁/版本收据保留，旧19组仅引用历史结果，符合互不重叠及旧环境不触碰要求。运行结束须把这些分类计划展开为真实逐根清单，并核对没有未覆盖的新路径；目前PLAN_NOT_EXECUTED准确。backend1 GiB+其他合计1 GiB archive cap与2 GiB归档预算一致；9 GiB恢复与4.5 GiB缓冲字段一致。

预算文件仍有旧notes字符串“Restore over 8GiB...”应更正为“超过新9 GiB需另行独审”，避免误读；这不阻塞依赖准备，但应在冻结前改正。budget status GO受gate_scope明确限定为依赖和预检，与本独审 **DEPENDENCIES_GO_FINAL_SUITE_PENDING_REVIEW** 一致。完整套件启动仍待harness实现审查及剩余门禁，不因本次预算划拨自动放行。
