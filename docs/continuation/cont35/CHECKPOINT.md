# CONT35 / v0.35.0-rc.1：失败条件与显式重新评价

状态：冻结版本的完整后端、完整浏览器、前端、实际工程包及独立终审通过。本切片工程验收和远端源码逐文件读回完成，全PRD未完成。不能以开发阶段通过替代交付验收。

## 本轮用户成果及原文对应

原PRD RQ-R45（第741行）要求保存失败适用版本、相似提案先检索、无新证据默认不重复花预算；RQ-E070（第1366行）要求结构化失败条件、后续修订和新版本重新评估。本轮限定实现本地退出网格的样本不足：同页看原失败和UNKNOWN，补数据新建版本，核对增加日期与保留旧行，owner明确批准一次评价，再单独启动，查看旧失败和新结果。不是增加一个仅供记录的框架。

方法族按策略与组件宽匹配；参数网格、费用、比例等须与旧协议一致才可通过本子流程，不因微调参数逃检。固定家族最多32次历史候选预留，已结算尝试也计入历史；未知旧占用保持，不把actual=NULL变零。批准与消费分离，消费、新job和预留同业务事务；现有job返回原身份不重跑。永久保留集即使已暴露也不能用作新增开发证据。非白名单失败为UNVERIFIED并阻断，无自动解锁。

这不是完整E070/R45。一般失败类别、跨执行族和语义相似匹配、一般性修订纠错仍未闭合。原234条验收前基线17/184/28/5保留；独立证据支持仅E070由not_implemented更新为partial，R45保持partial。现矩阵17 implemented/185 partial/27 not_implemented/5 blocked，未增加整条implemented。

## 原工作区和冻结版本

原工作区 `/workspace/Codex-AG`；父提交 `370e8b60d1bfd6032f8a421335150b95174da174`，版本分支 `versions/v0.35.0-rc.1`。没有重建或覆盖工作区，v34远端证据和所有失败日志保留。

冻结源码302文件，SHA256 `49e9bb059711683513e65adbc7d232bbe1e466c9c247f6fe687b69fcb7933bb6`。清单见 planning/final-source.json；VERSION/RELEASE/README/Plan固定摘要见 planning/final-payload-inputs.json。RELEASE表示当前候选，verification_status引用外部最终验收，不提前声称通过；requirements明确为验收前基线。原始交付副本和全部旧版本历史未改。

## 四种目的的验证

1. 最小链：API开发组合48通过；实际浏览器/API/worker新流程5组通过，五日3<4失败、同数据换来源拒绝、七日4>=4明确批准后单独运行成功、旧UNKNOWN保留、重新加载历史可查。
2. 领域与权限：最终组合65通过，含独立23项；真实输入条件、旧入口、微调参数、保留集SEALED/EXPOSED、预算32累计、审批后新增失败/消费、审计去重/回滚、来源schema和legacy全丢审计表重启拒绝。两次失败用例的输入修正与错误测试路径保留，详见DEFECTS。
3. 事务与进程：两个真实子进程分别在消费后提交前和业务提交后退出。前者无半个任务/预留/收据，后者唯一job和消费可查，原UNKNOWN不变。HTTP缓存与业务提交不同事务，原幂等键仍UNKNOWN/PENDING，不伪称同键自动成功；先查询再处理。
4. 最终冻结：下表均须对应同一源码。集合有重叠，不能相加为覆盖数。

| 门禁 | 当前实际结果 | 证据 |
|---|---|---|
| 最终单次完整后端 | 2205项通过，0失败/错误 | evidence/round-4/final-backend-after-fixture-fix.json/log/xml |
| 最终前端 | 10通过 | evidence/round-4/final-frontend-canonical.json |
| 最终生产构建 | 通过，保留589.42kB bundle提醒 | evidence/round-4/final-build-canonical.json |
| 实际工程包 | 通过，实际隔离包演练 | evidence/round-4/final-package-canonical.json |
| 最终完整浏览器 | 完整通过 | evidence/round-4/final-browser-canonical.json |
| 独立终审 | 通过，限定本切片 | review/acceptance.md |

首次完整后端实际2204通过/1失败，唯一失败为旧发布清单断言未包括新增CONT35脚本。原精确顺序中补该脚本，隔离/停止/脱敏断言不变；独立确认修正合理，定向4通过。失败全集与定向六份JSON/log/XML以planning/retained-failed-full.json锁定，**不能作为并集替代最终单次完整后端**。旧包与旧冻结清单保留，新RELEASE和包另存。

## 包和迁移

本地工程包 `/workspace/Codex-AG-artifacts/0.35.0-rc.1-engineering-failure-review-canonical.zip`，1,190,573字节，193 payload文件；archive SHA256 `6f73d83ec262b1c87cb3f34297903a8550d084340e5270fdc3657413da554f29`，manifest SHA256 `4f3c0d815aabf37f135c47979d1ffb65f2b73b40a56494111b24e2742a0110a7`。

在隔离的合成旧v34结构上，登记business3→4迁移，catalog2保持；核验相关batch/job表、原不可变触发器及minute/queue-clock结构，不宣称认证任意整库数据。备份真实恢复、候选只读HTTP、worker启停、原业务字节/逻辑事实/凭据保留、STOP不变均通过；另实际演练上一版受管索引恢复。facts比较的worker_presence排除与凭据单独比较明确列在证据内。没有部署用户安装。

legacy0首次建立审计结构与settings标记同事务；标记存在后即使三审计表全丢也拒绝补空。business4已有结构必须完整。操作说明见RUNBOOK。

## 限制与后续

真实行情/供应商/券商/模型接口、真实策略效果、Windows与真实前向观察分别未验，真实观察0；工程现金恒等式不是策略收益证据。实盘关闭，无付费服务、新凭据或扩权。DATA_READ只证明已提交复核访问，拒绝事务可回滚读取审计，永久holdout始终读前拒绝；不提供OS隔离或用户从未见过文件的证明。

本轮保留全部历史失败与审计证据。下一阶段应从能核验的其他失败来源与追加修订中选一个用户流程，避免把跨领域任意解锁塞入本切片；并继续E052容量故障。全PRD尚未完成。

工程提交 `ec4b2de56067ee4860c6b1b58d0cc3435eada967` 已原子同步私有仓库 main 与 versions/v0.35.0-rc.1。实际 ls-remote、fetch 后对302源码及193包payload和关键文档去重336文件逐一SHA读回一致，见 evidence/remote-readback.json。该证明随后以纯文档提交保存；最终分支头读回另存 `/workspace/Codex-AG-artifacts/v0.35-final-remote-readback.json`，不修改已验证源码或包。
