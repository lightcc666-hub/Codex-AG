# CONT51 最终验收 harness 独立审查

结论：静态审查通过，允许 root 在预算与前置证据成立后按顺序执行；这不是最终验收 PASS。

审查者：/root/cont50_contract（非这五个 harness 作者）。时间：2026-10-17T07:37:45.596646+00:00

范围：只读检查五个脚本，AST 语法解析、固定保留清单计数与路径存在性。未启动测试、服务、安装、归档或删除；未替代执行时对大归档的完整 SHA256 复核。

## 核验结果

- freeze 明确 candidate-1、0.51.0-rc.1、最终 backend 证据位置；源文件完整枚举同时核新增/删除，元数据、依赖锁、五 harness 与非生成发布输入绑定。v50 原 RELEASE 使用独立路径和固定 SHA256 保留。
- 固定 PRIOR_PRESERVED 精确 1,548 项、EXTERNAL_ARCHIVES 精确 13 项，路径均存在。freeze 与 runner 对全部保留内容执行 hash 校验，不把历史运行通过冒称本轮通过。
- runner 先要求同源独立 release-preflight 的完整测试名集合、无失败/错误/跳过；backend 命令为全部 tests，browser 为完整 validate-release.py。每阶段有独立候选路径、既有路径拒绝覆盖、共享 c48 锁及活动验证进程拒绝。
- build 成功后建立 dist 清单并绑定完成 build coordinator；browser/package 要求完全一致的 dist 清单及首尾内容，避免将旧构建混入新元数据。源/metadata/harness/历史/辅助插件改变会使本轮 FAIL。
- backend 要求 workspace 1.25 GiB、tmp 7 GiB 及总 8.25 GiB；双挂载每秒观测，640 MiB 阈值终止本次进程树，退出至少 512 MiB。中断保留现场，不自动重跑。此为尽力轮询预算，不是文件系统硬配额。
- current export 以冻结源码真实 API fixture 重新生成 15 项，并保存独立导出锚；其余 8 项取本轮最终浏览器真实下载。prepare 强制最终浏览器记录通过及同源，生成仅表示 INPUTS_PREPARED_NOT_PACKAGE_EXECUTED。
- package 精确 23 个唯一案例身份：原 21 项不减，增加 prerun-model 与 prerun-walkforward。两个新增案例绑定本轮浏览器、独立锚、协议及评价，要求 PRE_RUN_FROZEN_NOT_HISTORICAL_BLIND / NOT_ESTABLISHED / INCONCLUSIVE / live false。提取包中实际 CLI 必须返回 EXACT；外层结果不冒称整个实验或当前权限恢复。
- package 检查完整发布允许清单、压缩包内容与当前源码逐字节一致，解包后模块导入来自隔离源码；使用既有锁定 venv，不宣称全新依赖安装、Windows、迁移执行或完整备份恢复。
- 未发现脚本自动删除、依赖安装、购买、真实交易启用或自动失败重试。package 应由 final-runner 的 reviewed package command 调用，使用其锁及容量监督，不能单独调用后冒称已具有 coordinator 保证。

## 待执行门

root 仍须取得同一最终冻结身份的 build、frontend、完整 backend、全部 browser、15 项当前导出、23 项包 CLI 及各 coordinator 的真实终态，并核对日志/保留/容量。任何新源码或元数据变化使原冻结不再适用。导出阶段256 MiB/64 MiB为阶段逻辑文件尺寸检查与600秒闹钟，不能称逐块硬配额；其 reserve 复核会失败保留现场。

## 本次审查脚本 SHA256

- `freeze.py`: `34ddf95b688925a0cc7f5e5e2e8d5ca20b9677a1f3be2fad6370b2bd081cc467`
- `final-runner.py`: `419d7a7e0182c9a32686805c7e55fd96e288368d970e188dc8d79c63159a846a`
- `package-exercise.py`: `8909538ef2fcbae5d5e684f9a25ae1c20b0d066b9827e5d9c02fb23ba320590c`
- `prepare-final-package-inputs.py`: `3bafebe909e213da50547484afa078194c9c908accd9976200d51fcca72fc12c`
- `export-current-package-inputs.py`: `59675f9c8b225450409e0fad0a2574ce9e347a45e0a68392a5e8038cbf62ffaf`
