# Linux 本地研究版停机升级与回滚

本命令只在独立测试安装目录验证。Windows 整应用控制器明确拒绝执行，未在用户电脑上安装或操作。既有 PowerShell 交付能力与此控制器的 Linux 验证范围不同。实盘保持关闭。

## 信任与准备

控制器源码应固定在独立于 releases 槽的受审查 checkout，使用已有锁定虚拟环境；不能从候选包内执行安装或迁移脚本。`scripts.release_packages.build_package` 接受源码目录、输出ZIP、release_id、application_version、四库 schema_contract、config_contract 和固定迁移声明；签发前要审核构建来源及兼容契约。`inspect-package` 只证明完整性，不能自动批准程序。`controller/approved-builds.json` 必须已由有权主体登记准确版本、包/清单/源码摘要和审查来源，不能因为下载或摘要正确而自行给未知包授权。CLI不提供自动批准或依赖安装。

当前依赖必须与锁及构建时 Python 补丁/平台/架构一致；不匹配即阻断。包内实际 VERSION、RELEASE.json、API、worker、前端资源都校验。凭据延续既有研究目录的受保护侧车，既不重新生成外部密钥，也不写入版本包。不要提交运行目录或审批凭据到Git。

以下命令中的路径、版本ID、预检ID和摘要均取本安装实际输出；不要照抄测试夹具ID到其他安装。先执行 `--help` 查看参数。

```bash
.venv/bin/python scripts/release-manager.py --installation /absolute/test-install inspect-package --archive /absolute/reviewed.zip
.venv/bin/python scripts/release-manager.py --installation /absolute/test-install register --archive /absolute/reviewed.zip --release-id REVIEWED_ID
.venv/bin/python scripts/release-manager.py --installation /absolute/test-install initialize --release-id REVIEWED_ID --source-runtime /absolute/existing-test-runtime --operation-id initial-import --idempotency-key initial-import
.venv/bin/python scripts/release-manager.py --installation /absolute/test-install start
.venv/bin/python scripts/release-manager.py --installation /absolute/test-install status
```

初始化先备份并恢复到新代际，不覆盖输入研究目录；输入目录不能有活动worker/API或未结算任务费用。只能对已授权的测试目录演练。本轮没有接管生产安装。

## 升级

下一版须先完成同样的inspect、构建来源审查、既存审批目录登记与register，才能使用它的NEXT_REVIEWED_ID预检。

先停止本控制器所拥有的 API/worker；未停止、在途任务、未知费用、配置或源代际漂移会拒绝。运行 `stop` 是进程停机，不是取消或结清任务；在途事实需要先通过原业务流程处理。没有跳过门禁的强制参数。

```bash
.venv/bin/python scripts/release-manager.py --installation /absolute/test-install stop
.venv/bin/python scripts/release-manager.py --installation /absolute/test-install precheck --release-id NEXT_REVIEWED_ID
.venv/bin/python scripts/release-manager.py --installation /absolute/test-install activate --release-id NEXT_REVIEWED_ID --precheck-id ACTUAL_PRECHECK_ID --operation-id upgrade-001 --idempotency-key upgrade-001 --expected-generation ACTUAL_GENERATION
.venv/bin/python scripts/release-manager.py --installation /absolute/test-install start
```

升级固定执行预检、SQLite一致性备份、真实恢复、受控迁移、只读候选API及全部前端资源检查，最后原子提交代际指针。当前仅登记 `application-release-history-v1`，business.sqlite user_version 0→1；其他迁移或不可逆声明阻断为 `BLOCKED_REQUIRES_DECISION`，不会运行包内未知代码。候选不启动worker、不写业务库、不能通过owner请求解除门禁。同一幂等键同请求返回原结果，不重新迁移；变更请求必须新操作且通过代际检查。

## 回滚与崩溃恢复

```bash
.venv/bin/python scripts/release-manager.py --installation /absolute/test-install stop
.venv/bin/python scripts/release-manager.py --installation /absolute/test-install plan-rollback --target-activation-id upgrade-001
.venv/bin/python scripts/release-manager.py --installation /absolute/test-install rollback --plan-id ACTUAL_PLAN_ID --plan-sha256 ACTUAL_PLAN_SHA256 --operation-id rollback-001 --idempotency-key rollback-001 --expected-generation ACTUAL_GENERATION
.venv/bin/python scripts/release-manager.py --installation /absolute/test-install audit
.venv/bin/python scripts/release-manager.py --installation /absolute/test-install recover
```

`target-activation-id` 指要撤回的升级操作；回退到它的升级前备份。回滚将旧备份恢复到新目录，保留升级后整个分支并另做恢复验证；不执行虚构逆迁移，不覆盖或删除后来任务、已结算费用、未知费用预留与停止事实。回滚后始终 `RECOVERY_REQUIRED`，允许身份/健康/前端读取，禁止业务GET/POST与worker。`audit` 从各代际SQLite只读快照导出任务状态和整数分费用，未知实际费用为null，不导出payload或凭据；超过10000行明确要求保留库查询，不悄悄截断。它不自动合并分支或解锁恢复。

控制器崩溃后先 `status`，再 `recover`。恢复清理经安装、代际、环境、cwd、PID/启动时间验证的候选进程并收口操作日志，保持受限。活动启动残留先 `stop`，再恢复核验。未知进程身份或权限不足会阻断，不随意杀进程。磁盘恢复后可以重试，不删除数据来腾空间。包登记中断的注册锁当前需人工核查，不能直接删锁绕过检查。

当前没有通用“合并后来审计并恢复业务”的命令；这是明确后续功能边界，不能用普通resume充当对账审批。交易服务对账、不可逆迁移决策、生产部署、Windows真机均未验收。

## 已验证场景

A/B为明确标记的完整合成工程版本：真实本机API、worker、前端字节改变；固定schema实际迁移；旧报告/Parquet在升级后保留，真实worker再次回测成功；回滚恢复原代际资产并保留后来的任务和费用分支。没有真实行情、外部模型或券商调用。
