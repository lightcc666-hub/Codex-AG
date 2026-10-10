# CONT28 控制器作者验证记录

开发阶段，仅本地合成夹具。候选 HTTP 探针在本文件所述作者测试中显式替换为 `CONTROLLER_UNIT_PROBE_STUB_NOT_HTTP_VALIDATION`；不代表完整应用已启动、健康或已完成升级验收。root/独立 reviewer 另行执行实际受管应用与权限验证。

## 开发执行 1

命令：`.venv/bin/python -m pytest tests/test_cont28_releases.py -q`

实际结果：退出 0，6 passed，1 warning，1.44s。警告为现存 starlette anyio BlockingPortal 弃用提醒。

覆盖：实际注册完整形状合成包；实际 SQLite 0→1 迁移；新版本本地写入后实际备份/恢复及较新分支保留；迁移后 probe 失败旧指针不变；配置漂移、幂等键冲突；回滚计划后新写入拒绝；缺凭据不重建；真实另进程 SH 锁阻止控制器 EX。

## 开发执行 2

相同命令，扩充未知/不可逆迁移拒绝、目标备份损坏拒绝、binding 真实配置摘要与 epoch。

实际结果：退出 0，9 passed，1 warning，2.03s。未发生失败用例，不虚构修复轮。

对应执行时文件 SHA256：

- scripts/application_releases.py：`c98bb916b3857569a1fde7e164b88fa11dbfbbe41789154f558da70f47926da3`
- tests/test_cont28_releases.py：`eb9e2e38ec439acbff682e7f87f87026d1a8afb5f699b5a0f585f97bf731ff4e`

尚待：root 实际 candidate/process bootstrap；独立对抗审查；冻结源全量回归；真实完整 A/B API/前端/worker 身份演练。Windows与用户设备未操作，实盘禁用。

## 后续实际应用与审查整合执行

实际候选测试命令：`.venv/bin/python -m pytest tests/test_cont28_releases.py::test_actual_candidate_http_migration_and_restricted_rollback -q`。

首次默认 sandbox：退出 1，1 failed，0.88s；失败栈位于 scripts/release_processes.py `_port()` → `socket.socket`，`PermissionError: [Errno 1] Operation not permitted`。未发生候选启动成功，不把它删除或计为通过。按已有本地验证授权，使用 additional_permissions.network.enabled=true 原命令重跑：退出 0，1 passed，5.26s。此次调用实际 `probe_candidate`，没有单元 stub；真实复制应用 A/B 的 API 代码摘要和前端响应字节不同，迁移后回滚对应 A，候选数据库字节不变且无 worker。版本差异为明确本地合成研究演练，不是已发布版本。

随后组合命令：`.venv/bin/python -m pytest tests/test_cont28_releases.py tests/test_cont28_independent.py -q`，均带上述本地网络权限。

- 加入独立审查早期测试时：18 passed，9.13s，退出 0。
- 补充 root 合同要求：recover 清理候选后处理无 pointer 的初始化中断；关闭不完整 journal 为 RECOVERY_REQUIRED；新操作拒绝旧未完成操作；保留 fencing_epoch，使受限启动仍匹配 binding。实际 B fixture 的 VERSION/RELEASE 另改为 `0.28.0-synthetic`，root 原始版本不改。
- 最后组合执行：20 passed，9.46s，退出 0；其中作者文件 12 项、独立文件当时 8 项。所有运行仍有相同既有 starlette 弃用警告。

该最后组合执行时 SHA256：

- scripts/application_releases.py：`5dfa7f7815940da36c270af0ffede3a714c1c6553eceaefc532ee206c1031462`
- tests/test_cont28_releases.py：`f423d9060d638f809843029ac71d758f1e1b6003353d1b6c69a601bd65e0b31e`

root 的 active worker 全流程、最终冻结全量及后续独立新增用例仍以各自实际证据为准。不得以本次测试数量代替 E059 全条验收。
