# CONT52 新环境验收工具

这些工具只验证新环境当前候选，不读取旧环境运行路径、不复制历史、不安装依赖、不自动重试、不删除现场。`--execute` 才执行；只有 root 在完成产品和发布元数据并通过独审后才能启动最终套件。默认 Python 为 `/workspace/cont52-venv/bin/python`。

1. `freeze.py --attempt candidate-N --output docs/continuation/cont52/planning/final-source-candidate-N.json --metadata <release-note> --execute`。root 先将 RELEASE.json 的 source_sha256/source_files 更新到 `common.source_map()` 的身份。冻结源、测试、脚本、全部非生成发布输入、harness 与列出的元数据；新增/删除同样校验。仅清单所列文件 copy2 到 candidate-N/frozen-source，逐项核验，不复制历史运行树。需要冻结的额外验收/发布说明必须逐项 `--metadata`。
2. `runner.py backend --freeze <freeze> --execute --remaining-budget-gib <剩余完整包络>`；frontend/build/browser 同样调用。独立开发回合由 root 控制，本工具只生成 round-4。backend 固定完整 `pytest tests`，无选择性覆盖。一次候选相位已有现场/收据时拒绝重复。失败不合并通过数；若改产品，换候选并重新冻结全部最终验收。
3. package 相位用 `runner.py package --freeze <freeze> --execute -- <root审查过的隔离包命令>`。包命令及其输入应加入冻结 metadata/harness；本工具不猜测包案例或预填通过数。浏览器及包必须先有同冻结 build/dist 收据。
4. 完成并停止对应现场进程后，按不重叠的具体运行目录分别调用，例如 `preserve.py --source /workspace/cont52-runs/candidate-2/backend --output /workspace/cont52-preserved/candidate-2-backend --execute --archive-budget-bytes 1073741824`。不得将所有 cont52-runs 再归档，candidate1 已有完整保全应保留并引用其收据，不能重复计入 candidate2 峰值。对本候选其余运行、尚未保全的开发/失败现场和 evidence 独立目录逐项建清单、另行保全，不能遗漏或将档案/恢复目录嵌入来源。输出完整内容清单、tar.gz、完整恢复副本和恢复收据；不移除原件。全清单确认源码静止，按全量非空内容验证，不用空文件抽样代替恢复。

所有正式临时路径在 workspace。runner 初始可用基准 32,034,643,968 B；candidate2 经重新核预算后新增占用累计上限为 27.5 GiB（见 planning/candidate-2-capacity.json），workspace 下限 2 GiB、tmp 下限 1 GiB。剩余预算参数是监督者按阶段实际占用更新的上界，不能小于 2 GiB；每秒采样是尽力监测而非文件系统配额。不自动清理或重跑，连接断开先查 coordinator pid、日志与收据。

保全默认仍要求未压缩内容两倍加 2 GiB。经独立容量审查可显式指定 `--archive-budget-bytes 1073741824`：启动前要求 `source logical + archive cap + 2 GiB` 可用空间，每次压缩写入检查实际压缩字节数；写入跨越 cap 后停止，保留跨界尾部并在 archive-failure.json 记录实际大小、cap及未启动恢复，不能将失败压缩当通过。完整压缩关闭后再次检查 cap，并在完整解包前重新要求 `source logical + 2 GiB` 可用空间。archive-budget.json/restore-receipt.json 记录预算和实际大小，所有内容仍完整恢复核验，原件和失败文件均不删除。压缩 cap 不是压缩率保证，也不代替 filesystem metadata/allocated 增量的持续容量监控。candidate2 后端拟用 1 GiB cap（前轮约 750 MB），其余档案共享预算须由 root 另行核算。

pytest 插件拒绝已有 basetemp 并要求 retention=all。父 pytest 内显式 TemporaryDirectory.cleanup 在正常测试清理前复制内容、copy2 元数据与链接到本次临时保留目录，记录原路径；socket 记录而不复制。此步骤保留测试正常清理语义，不是腾空间清理。finalizer、子进程或产品自行删除不是全局hook范围；这些程序须按受控 TMPDIR 与本身的证据契约另行保全，不能宣称本插件捕获了其已删除文件。

保全核查全部普通内容、mode、uid/gid、mtime_ns、symlink target。socket IPC 无法恢复，ACL/xattr/atime/ctime 不属于本 portable tar 合同。全文件恢复不等于应用启动/业务恢复验收。应用恢复需对应实际启动、迁移与业务引用核查证据；离线包 CLI 成功不等于应用恢复，最终结论必须按实际执行证据限定范围。

收据兼容 scripts/check_evidence.py schema2。日志直接落盘，不累计内存；退出码、容量中断和身份变化都阻止 PASS。全过程不预填历史2978/48/23等计数，实际计数读取本轮 XML、日志与隔离包结果。

包验收调用见 [PACKAGE-WORKFLOW.md](PACKAGE-WORKFLOW.md)。CONT52包声明business.sqlite读[6,7]、写7，注册迁移`comparison-execution-progress-v1`（6→7）；保留原23个正例并新增1个压力正例及2个反例。离线包CLI校验不等于应用数据库迁移已执行。
