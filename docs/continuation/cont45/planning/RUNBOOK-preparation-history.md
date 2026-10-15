# CONT45 最终验收运行方案（尚未执行）

本文件是执行准备，不是PASS证据。辅助代理仅做只读文件/容量核查和草拟 `/workspace/cont45-verify.py`，没有启动任何测试、服务、依赖安装或清理。root统一冻结源码和元数据后才调度唯一完整后端；各阶段最终状态以新的实际日志及独立验收为准。

## 容量事实与分配

本次准备时 `df`：/workspace可用约7.9GiB，/tmp为独立挂载、可用约6.9GiB。`du`：CONT44第二次最终临时根4.8GiB，第一次989MiB，fresh install目录601MiB，现有.venv252MiB。这是旧目录总占用，不是新测试峰值或容量保证。

保留旧目录/失败日志/产物，不删除历史。复用现有 `.venv`、Node与锁定node_modules；不再重复安装依赖。建议backend只用新短路径 `/workspace/c45b/final-backend`；内部TMPDIR及pytest basetemp均在该自有根。浏览器和包阶段考虑另一挂载的新 `/tmp/c45s` 根，避免backend保留物继续挤占/workspace。每阶段开始重新测两个挂载；不足时不启动，不在运行中因短时低空间自动杀任务或清理目录。

旧CONT44 `package-exercise.py` **不能直接照跑**：含workspace≥8GiB硬门槛、写死cont44临时目录/输出，并有旧version路径。当前7.9GiB会直接拒绝。需要root另写CONT45新harness，固定新包/路径/输出，复用同venv并记录实际隔离恢复；不能只降低旧门槛冒充证明容量足够。去掉重复fresh install属于验证范围变化，应明确“当前锁定环境复用”，不宣称全新安装独立验收。

## 草拟runner

`/workspace/cont45-verify.py` 默认仅打印计划，必须显式 `--execute` 才运行。尚未经实际执行验证。只调度一个阶段；无自动串跑/重试/安装/删除逻辑，使用fcntl互斥与现存pytest/verify/validate-release进程检查，已存在的阶段输出或tmp根拒绝复用。

执行前要求：`planning/final-source.json`完整files和source_sha256与当前匹配；VERSION及RELEASE都是0.45.0-rc.1；旧CONT34六份历史摘要一致。记录VERSION/RELEASE/README/Plan/依赖锁的输入hash，结束再次检查源码及这些文件未变。输出由原 `scripts/verify.py` 创建，另附每20秒进程CPU/RSS/磁盘观测，既有check_evidence读取格式保留。verify缓冲子进程stdout；日志暂未增长不能单独作为卡住判据，先看observations与进程。

示例（**计划命令，未运行**）：

```bash
# 只打印，不执行
.venv/bin/python /workspace/cont45-verify.py backend
# root完成源码、RELEASE、README、Plan冻结后才执行
.venv/bin/python /workspace/cont45-verify.py build --execute --temp-root /tmp/c45s --min-free-gib 1
.venv/bin/python /workspace/cont45-verify.py frontend --execute --temp-root /tmp/c45s --min-free-gib 1
.venv/bin/python /workspace/cont45-verify.py backend --execute --temp-root /workspace/c45b --min-free-gib 6
.venv/bin/python /workspace/cont45-verify.py browser --execute --temp-root /tmp/c45s --min-free-gib 3
# package的具体harness须先另行准备复核，不能直接套旧版本
.venv/bin/python /workspace/cont45-verify.py package --execute --temp-root /tmp/c45s --min-free-gib 3 -- .venv/bin/python NEW_CONT45_PACKAGE_HARNESS NEW_CONT45_ARCHIVE
```

默认证据目录 `docs/continuation/cont45/evidence/final/round-4/`，与旧证据分离。容量门槛仅为调度预算建议，非证明峰值；root可基于实际包范围调整并记录理由。第一次完整后端命令固定 `python -m pytest tests -q --basetemp=... --junitxml=...`，全tests且不拼接子集。若有缺陷修改，原失败保留，诊断后显式新attempt/freeze；不能以重跑次数或拼接计数取代最终全集。

所有真实进程链串行且各自同监督环境启动/停止；不要与backend中包含的真实进程测试并行。纯文档/只读独立审计可并行。当前runner为了简洁只允许单阶段互斥，不主动并行浏览器/包。包验收必须包含实际安装载荷/恢复和STOP保持，不能只用zip检查替代。

## 已实际完成的只读历史核查

以CONT44 `planning/retained-historical-evidence.json`为锚，CONT34六份log/XML/JSON逐文件SHA256一致。读取原XML：final-backend共2172例、2 failure、0 error，即原2170通过2失败；定向metadata-recheck为2例、0 failure/error。保留两项原失败与定向修复，**不把它们当CONT45结果**。CONT44及本轮其它失败也须各自留痕。

RELEASE历史语义核对：README第87行明确当前候选从首行进入，原始交付RELEASE保存在 `docs/releases/original-delivered-RELEASE.json`；原件version=0.1.0-research，当前SHA256 `ce3b0330f313bcf2e6da943c9693946edb9370785d9ad620dee821be6f9e98ac`。`scripts/release_packages.py`把根RELEASE.json与VERSION/README/Plan列为当前包载荷，并要求当前版本一致。准备时根RELEASE仍是0.44.0-rc.1，符合尚待CONT45冻结的状态；更新当前元数据不等于覆盖历史原件。辅助代理未修改这些文件。

## 验收边界

本轮研究评价/预测诊断/有限治理仍按CONTRACT执行。Windows、真实供应商、真实基准许可、策略效果与前向自然时间各自未验证；实盘关闭，不新增凭据、付费或权限。本运行方案不预填通过数量，也不将复用依赖环境称为全新安装验证。

## 已草拟的新包harness（未调用）

`evidence/package-exercise.py`现在是本轮新准备脚本，只做当前版本构建、包载荷逐字节核对、隔离解包源码及离线重建；不会启动API/worker、不会安装依赖或删除目录。它复用原`.venv`，逐项核对锁定依赖，必须明确不等于独立新venv验收或备份恢复测试。原CONT44 fresh安装/恢复证据仍仅属于CONT44。

要求独立`--inputs` JSON提供 `cases`，每项有 `name`、`kind`（UNIFIED/EVALUATION/STRATEGY）、`path`、`expected_sha256`、`anchor_origin`，UNIFIED另含family。严格要求RULE_BASELINE/MODEL/PORTFOLIO/COMPARISON/WALKFORWARD/PERIOD_REPORT全部六类，加新EVALUATION和STRATEGY；缺少则启动前拒绝，没有降级PASS模式。六家族必须由本轮冻结源码生成，不能把旧v44源码身份包当新包。

新browser计划提供 `cont45-walkforward-evaluation.json`、`cont45-period_report-evaluation.json`、`cont45-approved-rule-evaluation.json`及各自external-anchor文件；strategy为`cont45-approved-strategy-history.json`及独立anchor。这些是作者约定文件名，本文不声称已经产生。root准备输入清单时核对文件究竟为CLI所需完整envelope还是API包装；若含canonical_bundle_json，应先保存该权威JSON为另一个固定输入，不把不匹配包装传给CLI，不从待验证包自身的sha字段充当独立可信锚。

新harness固定新临时根 `/tmp/c45pkg/p-*`，启动前要求/tmp可用≥4GiB；包和输出目录已存在就拒绝覆盖。根需要提供新archive路径与新output-dir。最低230载荷门槛仅防意外缺包，实际数量、大小、全部逐字节hash由当次运行记录。结果文件诚实保留 `fresh_dependencies_installed:false`、`independent_virtualenv:false`、`api_worker_started:false`、`backup_restore_tested:false`。治理快照只核捕获历史，不恢复当前权限。只有所有要求的当前包重建通过且源文件末次hash仍一致才PASS；异常仍保存FAIL记录和各CLI日志。
