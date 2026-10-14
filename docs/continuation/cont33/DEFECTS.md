# CONT33 实际发现与处理记录

所有故障输入均为合成时间或隔离测试目录；未修改宿主系统时钟，未调用真实提供商。

| 发现 | 处理 | 验证证据 |
|---|---|---|
| 当前 Linux 不暴露 time namespace，原采样全部拒绝 | 三个 timens 入口均明确 ENOENT 才采用更保守的机器/boot/PID 域，EACCES/部分暴露仍阻断 | 作者与独立核心反例；最终全集 |
| 恢复扫描漏掉默认 var 或相对 ASHARE_VAR_DIR | 专用恢复额外解析进程 cwd/env；无法确认归属拒绝，不修改普通发布 _offline 门禁 | round-3/clock-real-process-recovery：23 passed，含真实 default/relative worker |
| 末尾再次要求 worker 租约未到期，使 API 同步发布超过45秒必失败 | 在有效租约内接管并持有协调写事务，末尾校验时域健康；不续租、不允许并发领取换围栏 | 独立正常双钟+60秒成功与单墙钟跳变拒绝两项 |
| 时钟受限后启动脚本等待 worker 心跳失败，连诊断 API 一起关闭 | 两启动器保留 API-only 诊断，不启动 worker；managed activation 不变 | round-3/clock-diagnostic-lifecycle-fixture-fixed：7 passed |
| 已存在时钟 schema 的缺失触发器会被初始化自动补齐 | 任一时钟对象已存在就先严格校验；缺历史状态亦不自动重建 | 核心39项与 integration restart 验证 |
| 两处 CONT32 测试仅修改 attempt/fence，没有对应新租约证明 | 在明确测试夹具中登记新尝试证明，保持原成功/旧worker拒绝断言 | round-2/clock-business-fixtures-adapted：66 passed |
| 旧健康诊断夹具仅建 worker_presence | 建立真实空 jobs 与时钟 schema 后检查健康，不用 mock 绕过时钟 | test_diagnostics 及最终全集 |
| managed 生命周期测试直接用未引导 context 写时钟，正确触发 RELEASE_BOOTSTRAP_REQUIRED | 仅离线合成夹具使用明确 SQLite 事务注入；生产事务守卫不变 | 原失败与后续通过日志均在 round-3 |
| 首次 round-2 命令把既有文件名写成 test_cont32_execution.py | 核对实际文件后改为 test_cont32_document_execution.py | 原 exit4 日志及 corrected-command 均保留 |

开发中间记录的 source hash 会早于最终冻结源码，不用它们冒充最终版本全部通过。最终交付必须用 CHECKPOINT 列出的最终回归记录与 source manifest 核验。低层作者测试和独立测试是全集子集，不累计重复统计。

发布收尾的逐文件核验发现最初工程包README仍指向v0.32，代码与测试未变化。保留原包及before-readme检查/演练记录，重建final包并再次实际隔离迁移启动通过（final-package-migration-readme.json，4.047秒）。最终包185项逐文件重新核验；不复用旧包摘要。
