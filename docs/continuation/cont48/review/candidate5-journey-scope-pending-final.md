# 候选 5 I1–I8 范围独审：最终后端与现场保全待完成

本记录为最终门禁运行期间的只读范围核对，不是最终 acceptance。依据 `planning/shared-contract.md` 与 CONT47 `planning/next-s1-integration-package.md` 第 4 节；未启动测试、服务或修改冻结文件。候选 5 source 为 `d4acf60826949fa1cf0f92ff00e2ce8fa7e45868979008cbe5b608e50c24075a`。root 已安排唯一最终后端 session 62050，状态及结果须以最终退出/JUnit/收集绑定读回为准，不能从运行中的输出预判 PASS。

| 旅程 | 适用证据与有限验收边界 | 最终读回要求 |
|---|---|---|
| I1 首次使用 | 当前完整浏览器、预检/构建及隔离包覆盖普通来源、报告、账户入口；中文失败与显式重试保留。Linux 合成输入，复用锁定依赖；不是 Windows 安装或真实授权数据验收。 | 完整 browser 生命周期/入口证据与同源码后端读回。 |
| I2 固定集合研究 | 既有 campaign 全员/失败/预算测试与 CONT48 integration 中真实 COMPARISON 成功及取消成员，重 hash 删除成员反例；新包含 campaign 历史。支持固定原候选目标，不按赢家挑目标。 | 最终全集确实收集并执行相关 campaign/comparison/integration 测试，不将单个 source 成功当集合完成。 |
| I3 研究到模拟 | PORTFOLIO、COMPARISON 的明确 source/run/report/target、账户协议与 session；不可缩放/覆盖数量；注册不下单，单项显式 apply。其他家族明确 UNSUPPORTED，不能把预测冒充目标。 | bindings/独审/权限与错身份、过期、撤回测试最终结果；browser 实际 PORTFOLIO 旅程不冒称 COMPARISON UI 覆盖。 |
| I4 账户与报告 | 候选 5 bound-account 独立黄金贯穿绑定→分笔 BUY→重复回报→次日部分人工 SELL→非空月报→native/integration 验证。BUY 2900@10.78 费用9.38；SELL100@11.78 佣金5+税0.59；FIFO1083、现金69901.03、余成本30188.38、NAV102885.03。CONT47 负债/公司行为/补偿/待撤及复合旅程由既有适用测试复用。 | 必须读取最终全集内 CONT47 相关实际结果；不能宣称所有复杂黄金都经新绑定路径。单点月报收益 null，不冒充完整期间收益。 |
| I5 STOP与未知 | admission_recovery 的真实进程 STOP/withdraw 两种顺序；ledger 既有未知/迟到有效事实入账。已提交同键历史返回不新增风险，STOP 不许可新的 consume。 | 最终真实进程 cases 与未知恢复测试全部完成；不以单线程 mock 代替并发证明。 |
| I6 持久化边界 | CONT48 实际子进程 precommit/postcommit loss、事务插入失败回滚与固定键恢复；发布指针/收据及磁盘异常由既有适用工程测试承接。 | 实际全集对应 cases 与保留失败记录；不宣称在同一绑定旅程重做所有发布故障，也不人为破坏共享磁盘。 |
| I7 备份与代际 | 一致性备份→新目录→历史查看/独立重放；复制 STOP/未知/撤回不解除；runtime identity 拒新 preview/register/apply，旧无 binding preview也不复用。 | 最终 admission_recovery/runtime_identity/schema cases；managed generation 为领域门禁测试，不冒称完整 controller 集成；未托管同路径回滚不支持，显式再准入未实现。 |
| I8 独立复核 | 当前完整浏览器下载/手工独立锚、规范 JSON 传输、恶意重 hash 独审与原生语义重放；修复包 18 类/260 payload 实际 PASS。 | 最终独审测试/JUnit及源码一致性。离线核验历史完整性不恢复 authority、不证明上游数据真实性；缺锚不能自证可信。 |

## 证据保存与待完成

候选 1 全集失败、候选 2 的 2806 历史通过、浏览器失败候选及候选 5 包首轮 NOT_RUN 均保留。候选 5 包修复通过来自当前认证 API 重新导出，原身份守卫和 18 类门槛不变；详见 `candidate5-nonbackend-acceptance.md`。本包不能通过合并这些历史通过数获得最终全量结论。

05:31 专项授权仅涉及 `/tmp/c48-final-secondary/candidate-2-backend`。删除前独审核查归档、127236 成员核验收据、7 个真实恢复样本和保护清单；root 已报告实际清理及回收 4813578240 B。此授权已用尽，不授权继续删除其他目录。候选 2 现场保留于 workspace 归档，属于同环境备份，不是异地备份。

最终仍待：本次单次后端完整退出、JUnit 与实收集精确一致、最终 source/root metadata/payload 不变、当前运行现场归档完整校验、最终独立读回。随后才决定本包 acceptance；私有同步与远端读回另需实际证据。旧 v44 完整归档已因环境恢复缺失，日志/清单不能替代可恢复现场，不掩盖此限制。

## 234 条与产品边界

本次实际解析 `docs/requirements-audit.json` 与 `planning/234-requirements-snapshot.json` 的全部 requirements：两者字节 SHA 相同 `a1b4e93be36197ced9768f2b76518b85b10876b4131799b2c313e58d848baef3`，均 234 条，19 implemented / 185 partial / 26 not_implemented / 4 blocked。没有缩小分母或自动升级状态。

本包即使最终通过，也仅关闭约定 Linux LOCAL_SIM 整合范围，不关闭全部 S1、完整 Q19/Q20、全部文献链、全平台恢复或真实生产准入。真实行情/基准资格 UNKNOWN；真实影子 adapter 仍需独立工程及授权验收，前向有效观察 0 天，至少 60 交易日自然观察不可用回放替代；Windows 未验证，实盘保持关闭。
