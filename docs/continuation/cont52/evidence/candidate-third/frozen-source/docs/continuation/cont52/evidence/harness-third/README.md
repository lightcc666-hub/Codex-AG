# CONT52 第三个环境最终验收 harness

从同仓库旧 harness 复制；原现场不修改。本目录和所有输入在最终执行前冻结，不安装、不删除、不自动重试。Python 固定 `/workspace/cont52-venv/bin/python`；仓库定位仍为 `parents[5]`。

## 调用

以下路径相对仓库，H 为 `docs/continuation/cont52/evidence/harness-third`，B 为 `docs/continuation/cont52/planning/third-environment-budget.json`。预算必须为独审后的 `GO`。

1. `python $H/freeze.py --budget $B --attempt third-final-1 --output docs/continuation/cont52/planning/third-final-1-freeze.json --metadata <发布说明> --execute`。先更新 RELEASE 源码身份；冻结产品、测试、包输入、新 harness、预算以及显式元数据，保存 copy2 快照并逐项核验。
2. `python $H/runner.py backend --budget $B --freeze <freeze> --execute`。frontend/build/browser 同样调用。后端始终完整 pytest tests；不接受命令覆盖。已有相位现场或任何收据均拒绝重复。
3. `python $H/runner.py package --budget $B --freeze <freeze> --execute -- <独审通过的完整隔离包命令>`。浏览器和包要求同一冻结身份的构建 dist；命令输入同样冻结。其他包流程见 PACKAGE-WORKFLOW.md，以本目录作为 harness 路径。
4. 停止全部来源进程后分别保全非重叠目录：`python $H/preserve.py --budget $B --source <本轮静止目录> --output /workspace/cont52-third-preserved/<唯一名称> --archive-budget-bytes <审查压缩上限> --execute`。原件、失败归档和完整恢复副本全部保留。

## 约束与证据

预算读取实际 initial_workspace_free_bytes / initial_tmp_free_bytes；累计 workspace 写入上限为 total_budget_bytes 减 workspace_reserve_bytes，额外要求 workspace/tmp 保留量与 tmp_increment_limit_bytes。所有阶段起步要求本阶段 remaining_required_bytes 完整余量。工作目录由预算 runtime_root 指定。

phase_limits 中 timeout_seconds 强制墙钟期限，log_bytes 限制主命令合并 stdout/stderr（保留上限内前缀，超限失败并停止进程组），runtime_bytes 检查相位目录普通文件 logical 和全目录 allocated 最大值。容量采样间隔和 JSONL 总字节量来自预算；日志本身严格限长，超限停止。stdout 经有界64KiB管道读取，不无限累计内存。正常结束仍复查容量、现场大小、全部冻结输入以及构建身份；任一超限或身份变化都不得 PASS。容量和现场监测是尽力采样而非文件系统硬配额；采样间隙、文件遍历时间和10秒退出宽限可产生超调。

保全继承完整内容、mode、uid/gid、mtime_ns、symlink target 校验和非空恢复证明；socket IPC 不能恢复，ACL/xattr/atime/ctime不在 portable tar 合同中。文件恢复不等于完整应用恢复。保留插件维持正常测试清理语义前复制 TemporaryDirectory 内容；不声称捕获子进程或产品自行删除的所有文件。

## 冻结前自测建议

由 root 在独审允许后执行：静态编译、错误/非GO预算拒绝、既存输出拒绝、错误冻结身份拒绝；使用独立小型临时脚本验证超时、stdout超限、runtime超限、临时原子重命名不误报和完整成功尾日志；对非空小样本（含链接）验证归档/恢复。自测独立证据不计入产品最终全集，不改最终断言。当前代理只执行静态编译，不运行产品测试或服务。
