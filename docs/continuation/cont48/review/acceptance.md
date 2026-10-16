# CONT48 v0.48.0-rc.1 候选 5 独立验收

结论：**有限工程包 PASS；私有 GitHub 同步及远端读回待 root 完成。** 本结论不等于全部 S1、234 条需求、Windows 或真实影子/实盘验收通过。独审仅读取实际证据、重算文件摘要并写本报告，没有重启测试或修改冻结源码。

最终 source：`d4acf60826949fa1cf0f92ff00e2ce8fa7e45868979008cbe5b608e50c24075a`，428 文件实际 SHA 全部匹配冻结。各最终门禁同 source；当前 root metadata/锁/辅助脚本与各 coordinator 的 payload_inputs 实际字节一致。

## 最终实际结果

| 门禁 | 实际结果及来源 |
|---|---|
| 发布名单预检 | 4 passed；candidate-5/round-3/release-preflight.json，后端前另有 release-preflight-final.json |
| 前端 | 40 passed，0 fail/skip；candidate-5/round-4/final-frontend.json/log |
| 构建 | exit 0；candidate-5/round-4/final-build.json |
| 完整浏览器 | exit 0，44 个 summary 文件；candidate-5/round-4/final-browser.json，实际管理生命周期与 LOCAL_SIM UI/下载核验 |
| I4 独立金额旅程 | candidate-5/round-4/bound-account/result.json PASS，native 与 integration 验证成功，非空账户月报/报告索引，重复成交不变、人工变动后拒新 consume |
| 隔离包修复 1 | candidate-5-package-repair1/round-4/package/package-result.json PASS，18 项/260 payload；原包首轮失败保留 |
| 最终单次后端 | **2806 passed，0 failure/error/skip，2 warnings**；candidate-5/round-4/final-backend.xml/json/log；05:55:29 UTC 完成 |

后端实际完整命令为 `.venv/bin/python -m pytest -p cont47_temp_plugin tests -q --basetemp=... --junitxml=...`，无用例筛选。本次独立解析 JUnit 2806 个 testcase，其中 CONT48 46 个、CONT47 53 个，failure/error/skipped 均为 0；与本次日志尾部 2806 passed 一致。pytest 时间 1198.20 秒，JUnit 1198.191 秒，外层执行 1200.123 秒。未另跑 collect-only，因此不声称额外 nodeids 收集清单比对；全集依据是实际完整命令、完整 JUnit 和此次单次日志，不拼接历史结果。2 个 warning 保留在日志中。

05:44 平台连接提示没有造成测试重启：connection-check-0544.json 记录同主机、既有 pytest PID 38872 与启动时间、继续推进的 CPU/fixture 状态，restarted=false。最终 coordinator exit 0，source/payload/history/helper unchanged 均 true。独立复算后端日志 SHA `5094c22ba273ea66a2fd7cbc2c199ab407c7f8f19f811088edb9c9d5210540f9` 匹配。

隔离包实际 SHA `d7ec49b2e404a989e8d11f09ba169f238071f4594daa9965a8cef26e12b872e4`，路径 `/workspace/cont48-candidate5-package-repair1.zip`。独审重算 archive、18 项结果 SHA 与原输入/浏览器保护摘要匹配。包复用已有锁定环境，未执行新依赖安装或实际升级迁移，不将其包装为完整目标机器安装验收。

## I1–I8 有限覆盖

完整逐项边界见 `candidate5-journey-scope-pending-final.md`；该记录中的“最终后端/现场保全待完成”现由本报告的实际结果更新，其历史状态不覆盖删除。

I1 普通中文入口与隔离输入；I2 固定集合/失败成员/预算历史；I3 PORTFOLIO 和固定 COMPARISON 候选的显式绑定、账户/时点/权限；I5 STOP/撤回的真实进程顺序与未知事实；I6 实际子进程提交前后丢失、事务回滚；I7 新目录一致性恢复及历史只读准入；I8 独立锚、完整离线包及恶意重 hash 反例纳入当前适用测试/浏览器/包证据。没有将不支持家族映射为可执行目标。

I4 新绑定端到端黄金实际覆盖 2900@10.78 分笔买入（费用5+4.38）、次日100@11.78部分卖出（佣金5、税0.59），FIFO1083、现金69901.03、剩余成本30188.38、NAV102885.03；重复回报不改变账户，人工退出后新 consume 被拒，报告含非空月度账户证据。CONT47 负债、权益、补偿、待撤/复杂退出黄金由本次完整适用全集覆盖；**不宣称所有复杂组合均经新绑定路径端到端执行**。单点月报收益 null，金额归因不是因果效果。

I7 只承诺新目录恢复的历史验证/查看，新准入被禁止；未托管同路径回滚不支持，managed generation 仅领域门禁测试，不冒称完整 controller 转换或自动再批准。真实行情、真实成交、Windows 和自然前向均不在本次已验范围。

## 最终运行现场保全

`/workspace/cont48-runtime-retention/candidate5-backend-final/verification.json` 于05:56:48 UTC 为 PASSED_PRESERVATION：127576 entries，99715 regular files，1158 symlinks，69 hardlink groups；完整流式成员内容/元数据/链接核验及源前后重 hash 一致，进程退出码[0,0]，输出目录已 fsync。

独审实际重算：archive 33,746,659 B，SHA `cb93b7b0a45f08fab26f991312799007b5f59e02cdfcc3b8f83090b979854721`；manifest SHA `3cef897ea134e5faaf82722d1e77b20395fc24fec5fcafe435cb2c391f62ef14`，均匹配收据。原 `/tmp/c48-final-secondary/candidate-5-backend` 仍存在，没有删除。此为 workspace 本环境副本，不是异地备份；归档保留所有 SQLite/WAL/SHM 字节，未执行解压重启或数据库健康判定。475 个 /proc 不可读条目保持可见性限制。

## 历史、元数据与原范围

独立重新核查 retained-failed-attempt1 447、retained-candidate2 476、retained-candidate3 618 项摘要全部匹配（清单可重叠）。候选1的2739通过/62失败、候选2历史2806通过、各浏览器失败与候选5首轮包 NOT_RUN 均保留。首轮包 identity 守卫正确拒绝旧输入；修复采用当前认证 API 新导出并保留18项门槛，没有篡改旧 identity 或放宽守卫。

RELEASE 与完整保留的 v47 原件比较：无旧 key 删除；10 个当期版本/源码/证据/包schema字段更新，并新增 research_simulation_binding_scope。旧治理/共同预算/账户能力历史字段保留；prior_release_metadata 指向 `planning/RELEASE-v47-before-update.json`。README 的本地模拟边界与同源发布约定未被放宽；这次新单次完整后端已满足此前同源门禁阻塞。旧 v44 完整归档在环境恢复中缺失的事实继续明示，不能以清单/日志冒称可恢复现场。

实际重新解析两个完整需求矩阵：234 条，19 implemented /185 partial /26 not_implemented /4 blocked，字节 SHA 相同 `a1b4e93be36197ced9768f2b76518b85b10876b4131799b2c313e58d848baef3`。不自动升级原条款，不缩分母。外部数据/基准资格 UNKNOWN、真实前向有效观察0天、Windows未验、实盘关闭；完整 Q19/Q20、文献链、全平台恢复、真实 adapter 与至少60交易日自然观察仍须后续有限工作包和外部条件。

本地有限工程验收完成；提交/私有远端同步、对应版本说明及远端 SHA 读回由 root 后续实际完成，此报告不预填远端成功。
