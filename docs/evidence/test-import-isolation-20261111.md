# 共享测试辅助的导入隔离修复

基线：`c28a868a436f0edd90c1f988056f6bd08bac88db`。本轮仅修改测试装配；生产 `apps/api/main.py`、队列恢复、许可、策略、费用与账本不变。无关 H 股未跟踪文件保留。

## 已复现与修复

`test_raw_preview → test_reference_data → test_integration → apps.api.main` 及原 `conftest` 的顶层导入会执行 `main.app = create_app()`，在未提前设置环境时初始化默认 `var`。本轮在全新子进程、私有 cwd、禁止全部写入/SQLite/网络的审计钩子下复现三个入口的 `os.mkdir`；没有再次拿默认目录做复现。

将两个共享 fixture 的 `create_app` 导入移到 fixture 内，并在导入前将 `ASHARE_VAR_DIR` 指向各自的临时目录。生产显式启动行为保持：首次导入 `main` 仍初始化全局 app，再由 fixture 创建实例，不能称只初始化一次。其他直接导入 `main` 的测试仍需在收集前设置隔离环境；这不是任意模块导入的通用保护或安全沙箱。

## 有界验证

证据目录：`/workspace/cont54-runs/test-import-isolation-20261111`。所有新测试数据位于 `/tmp/ag-test-import-x4r2g51n`，保留失败及最终现场。没有复制默认库或项目备份。

| 证据子目录 | 结果 | 范围 |
| --- | --- | --- |
| baseline-guarded | 3 failed，退出 1，1.46 秒 | 修复前三个辅助入口的副作用被审计钩子拒绝 |
| import-fixed | 5 passed，退出 0，1.72 秒 | 三个纯导入；两个 fixture 在 import 前绑定路径 |
| api-private-cwd | 5 passed，退出 0，5.86 秒，1 warning | 实际 FastAPI TestClient 原件/预检、缺项、错误脱敏、拒绝真实标签进入旧合成账本 |

命令入口：`.venv/bin/python -B /tmp/ag-test-import-x4r2g51n/monitor.py <label> <pytest节点>`。每组 `process.json` 保留展开的精确命令、cwd 和临时路径；`result.json` 保留退出、耗时及监控。最终 API 节点为 `tests/test_raw_preview.py` 的 `test_preview_exists_before_units_reference_or_publication`、`test_no_defaults_for_status_adjustment_and_action`、`test_csv_missing_fields_encoding_duplicate_and_error_redaction`、`test_partial_units_rejected_without_guessing`、`test_manual_label_preview_pass_is_not_permission_or_virtual_admission`。

另保留两次装配失败：`before-fix` 的 pytest `/dev/null` 日志写入被拦截（退出 3，未运行测试）；`api-regression` 的内存 SQLite 被过严路径检查拒绝（5 setup errors）。最终显式指定临时日志，允许无文件的 `:memory:`，并在私有 cwd 运行。没有更改产品校验或降低默认库保护。唯一现存 warning 为 Starlette 使用弃用的 AnyIO BlockingPortal 别名。

API 测试未启动网络服务或 worker；`running_system` 只验证了绑定顺序。未跑完整后端、前端构建、Windows、浏览器、真实供应商或默认目录服务。

最终监控最低开发盘余量 1,144,483,840 字节，内存余量 16,693,501,952 字节，临时盘增长峰值 11,702,272 字节，未触发停止。`verification.json` 对固定默认 DB/sidecar/锁的摘要及元数据前后比较无变化；令牌仅 stat 无变化，未读取秘密，未单独证明内容相同。生产 main 的摘要与基线相同。这不证明默认目录历史未变化或全部进程已退出。

## 默认队列仍未恢复

上一轮 OS 可见性 EACCES 本轮未重试。`scripts/manage.py:diagnose_services` 明确 `tree_exit_proven=False`；`scripts/application_releases.py:_offline` 仍要求 OS 核验；`release_runtime` 的共享写入锁只覆盖已绑定受管安装。默认旧目录没有该绑定，零任务、旧心跳、稳定摘要均不能排除隐藏写入者。没有正式支持的历史记录替代，故未执行 preview/approve，未创建或更改恢复锁、epoch、令牌或队列状态。

最小外部协助仍是由有权环境管理者提供可验证的相关进程生命周期与禁止后续写入的控制，使正式离线前提可以成立；普通“继续”授权或忽略 EACCES 不足。之后仍须重新审查正式预览，不得直接 SQL 清状态。

## 真实日线路径与下一输入

`raw_inputs.upload_raw` → `raw_preview.preview` → `raw_normalization.normalize_bytes` / `raw_inputs.normalize` 是同步路径，不直接依赖默认任务队列。可在安全启动的独立工作目录分析原件，无须为只读预检先恢复旧队列；本轮实际 API 验证仅使用自制夹具。

实际 iQuant CSV 尚未取得。需原文件的编码、分隔符、表头、证券标识、日期/时区、K线单位、精度和复权参数；参考日历、证券状态与公司行为及接收/可用时点不能补造。平台外用途许可未知，既未认定允许也未认定禁止；`get_full_tick` 单位不证明 K线/CSV 单位。用户五行证据未再次导入。BaoStock 仅父任务待确认研究，本轮无联网或 SDK 操作。

普通标准化快照还不能直接成为 paper 暖机输入：`paper_forward.resolve` 要求同一来源首次分页接收血缘与回执，现有 DataContinuity 已有入口。生产 `paper_review_contract.resolve_current_review` 仍返回 UNAVAILABLE；`paper_real_admission.BLOCKERS` 保留可信许可审核、参考规则/公司行为权威未确认与真实纸面账本未接通。旧 `paper_virtual.synthetic_materials` / `_compute` 的合成守卫不变。故最短下一步是取得可依法提供的实际 CSV 及字段依据进行离线预检；正式真实纸面还需可信审核事实和通过准入的独立计算/提交接线，不能仅去掉合成守卫。

真实观察仍 0 日。`paper_forward.BOUNDARIES` 的 live_enabled=False、broker_calls=0 保持，本轮不新增任何报单接口。测试通过不代表券商、生产或真实前向验收。

独立复核：`review_action_pit` 未参与实现、装配或执行，只读审阅最终代码与日志，限定接受；强调审计钩子非通用沙箱、生产 import 仍有初始化、默认恢复阻断及未运行项必须保留。
