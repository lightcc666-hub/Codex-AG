# CONT38 有界工程验收：PASS

用户现在可对既有日线规则实验核对服务端控制口径与方法差异，保留 FAILED/DRAFT/UNKNOWN 列，明确预览并创建成对统一口径的新草稿，再分别经原入口启动真实 worker。旧配置、清单、报告及失败仍保留；不会自动运行、选赢家、批准策略或开启实盘。

本次 `/root/revision_ui` 实际执行 `final-readback.py` 成功，完整结果见 `final-evidence-verification.json`。之前 PENDING 记录保存在 `acceptance-before-final.md`；没有通过删除待验状态伪造提前通过。

## 最终证据

所有五项最终记录均通过完整性核对且对应同一最终源码：323 文件，SHA256 `2399d3a84e01270226a99346b4cd1be4bf6dbd702caf69e75caabbf50dfacd8c`。根 VERSION/RELEASE/README/Plan 的冻结摘要及实际 ZIP payload 同时核对，无测试后产品或元数据修改。

| 最终门 | 实际结果 |
| --- | --- |
| 单次完整后端 | 2359 passed，0 failure/error/skipped；pytest 917.56 秒，记录总时长 918.916 秒 |
| 前端 | 10 passed，0.675 秒 |
| 构建 | PASS，5.905 秒 |
| 完整浏览器 | 36 套 / 166 流程 PASS，350.277 秒 |
| 隔离工程包 | PASS，95.944 秒；205 payload 逐文件字节/大小/SHA256 与工作区匹配 |

最终 JUnit 实际包含 25 个 CONT38 独立用例（含 helper 源码身份变化拒绝旧预览），并保留 2 个实际 SQLite 容量场景。没有把开发轮次通过数相加。两条 pytest warning 分别是既有依赖弃用提示和故意重复 ZIP 条目的反例提示，不是测试失败。

浏览器新增 11 项实际场景完整：真实 worker 原基线与负成本候选、不同费用不可直接比较、真实失败/无报告草稿保留、完整参数预览、选择/重读清确认、viewer 拒写、成对草稿不自动入队、两个原入口分别明确启动、完成后控制 MATCH 而方法 DIFFERENT/负结果与 INCONCLUSIVE 保留、旧事实不改、STOP 与实盘关闭。历史事实保存采用已执行冻结浏览器的完整相等断言及记录摘要，未将未另存的完整原正文声称为读回时再次独立重算。

同时读回既有容量诊断、UNKNOWN 预算、前缀保存与 API/worker/端口清理证据；巨大任务详情展开深度相等/关闭卸载/重开重新读取的证据仍通过。包实测保存旧错误和未知计数、数据与凭据、STOP、诊断前缀、成对父谱系；无迁移、无自动 backtest。包为明确批准的隔离工程包，inspection.trusted=false，不宣称密码学可信签名、用户现场安装或生产部署。

## 独立性、历史与环境

`/root/revision_ui` 生成前端，但只对其未生成的 API/权限/事务代码进行补充独立代码复核，见 `api-secondary-review.md`；root 审 UI 与集成。`/root/final_qa` 编写 25 个独立反例后遇模型容量工具中断。本文件的实际证据读回由 revision_ui 执行，不代签该代理最终验收，也不把自己的 UI 自检称作独立 UI 审核。

8 份 CONT38 开发失败/修复证据按 `planning/retained-development-failures.json` 原摘要保留。RELEASE 前版副本与固定父提交一致，原始交付副本逐字节不变；见 `metadata-semantics.md`。旧版失败诊断继续链接 `../cont37/CHECKPOINT.md`，未借新通过改写旧时钟超时根因。

环境断开通知后 root 保留实际终端重查 `planning/environment-recheck.json`：终端可用、原后端已正常退出 0，没有重建环境或重启测试。其中 process_exit_code=1 是 PID 查询未找到已退出进程的查询状态，后端真实状态来自已完成记录 COMPLETED_EXIT_0；不能解读为后端失败。

## 验收边界

RQ-P038、RQ-Q20、RQ-P036 保持 partial；全矩阵 17 implemented / 185 partial / 27 not_implemented / 5 blocked。本轮父谱系只覆盖成对重评，不扩称通用复制完成。Windows、真实供应商/授权市场数据、策略效果与真实前向观察另验；合成数据只验证工程行为，实盘关闭。此 PASS 允许继续对应私有版本提交与远端读回；本文件尚不声称该推送已经完成。

发布前再核：已实际读取 root 更新的 CHECKPOINT 与 requirements-audit，并与固定 v37 父提交矩阵逐项比较：234 条需求无状态变化，实际计数仍 17/185/27/5。P038/Q20/P036 新增范围限定旧日线规则比较/成对重评；明确保留通用复制、跨研究族结果契约、全指标与多重推断等缺口。CHECKPOINT 将前三轮子集与最终单次 2359 分开，并标远端待完成，未发现扩大验收范围的表述。
