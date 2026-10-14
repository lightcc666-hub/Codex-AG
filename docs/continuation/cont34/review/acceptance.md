# CONT34 独立有界工程验收：PASS

独立审查者：`/root/independent_qa`。本轮已满足用户要求的**最终代码及元数据冻结后重新一次完整后端**门禁，并完成同一冻结源码的前端、构建、浏览器与隔离工程包验证。通过范围仅为 Linux 完整健康资料库中缺失 `library_import_decision_once` 唯一索引的受控恢复。

RQ-E052仍为partial；原234条矩阵保持17 implemented、184 partial、28 unimplemented、5 blocked。没有将工程通过等同真实策略效果、真实交易许可或全PRD完成。当前无已知未关闭的本轮实质阻断。

## 最终一致证据

冻结源码296文件，SHA256：`e01fcf56d24b54232bb3bbb4214fb1be36e309c9472b907d65261f53111bf988`。

| 最终记录（evidence/round-4） | 独立读回结论 |
|---|---|
| final-backend-after-migration-fix | 单次完整2174 passed，0 failure/error/skipped；pytest838.44秒，包装执行839.81秒；35项独立测试已包含，不另加计数 |
| final-frontend-after-migration-fix | 10项通过 |
| final-build-after-migration-fix | 生产构建exit0 |
| final-browser-after-migration-fix | 31脚本全部PASS，132条记录flow，330.966秒；进程记录删除、API端口关闭 |
| final-package-all-source-facts | 隔离迁移、备份恢复、候选HTTP、worker启停及managed停机索引恢复通过；未部署用户安装 |

五份记录全部 `check_record PASS`，源码清单、依赖锁、日志和各自明确输入摘要匹配当前字节。最终后端还固定VERSION/RELEASE.json输入，防止只核源码而漏过发布元数据。机器证据为 `final-evidence-verification.json`。

最终包：`0.34.0-rc.1-engineering-catalog2-checkpoint-fixed.zip`，实读1,173,559 bytes，SHA256 `3f1462be1849cb9d341bb92d86460b0c99566f3ba6635a2e0dcf2897d80c0958`。190个payload的大小、SHA256及当前工作区对应字节逐项一致。

## 用户可操作的已验范围

完整catalog中仅目标索引缺失时显示明确诊断，裁决写入与成功幂等回放先经过完整schema/health守卫。错误定义、重复或不可信权威记录、其它必需schema缺失、物理损坏均不得按该索引恢复入口放行。只有新catalog显式bootstrap可建原始结构；启动、普通请求和catalog2迁移不能把缺失业务表重建为空来掩盖丢失。

停机恢复沿用managed writer/operation锁、legacy lifecycle锁及实际进程归属扫描，绑定预览、代际、时钟、实现/registry摘要、全库和资产事实。实际隔离恢复备份后，固定索引DDL与幂等成功收据同catalog事务提交。恢复不删除重复行，不重写原文/检查点，不重置STOP、attempt/fence、预算或未知费用，不自动启动服务或继续任务。

迁移显式提交后checkpoint并close，busy reader触发受限错误而非伪称回滚；严格候选物理摘要门禁保留。最终包演练验证business schema3/catalog2、备份与候选HTTP、STOP保留、实际worker启动停止及managed索引批准。增强源保留证据分别核业务库字节、全部数据库/资产逻辑facts和凭据；源备份目录允许新增。facts排除的WAL/SHM由已提交SQLite逻辑快照覆盖，worker_presence行明确不在facts内；不笼统宣称整个源目录所有字节不变。

## 缺陷闭合与历史保留

- QA-01：缺其它必需表仍允许目标恢复，完整registry校验修正，原反例通过。
- QA-02：catalog0/1迁移可能补建丢失检查点，迁移前完整schema校验修正，两参数反例通过。
- QA-03：运行中普通资料请求可能补建缺失research_version，请求路径改只校验，原反例通过。
- QA-04：迁移连接延迟GC checkpoint扰动candidate主库摘要，显式checkpoint/close修正；禁用GC和真实reader阻塞反例通过，实际包门禁通过。

35项独立测试、真实os._exit事务窗口及真实存活进程拒绝均纳入最终完整执行。SQLite头/B-tree物理损坏只证明拒绝及原字节保留；真实SQLITE_FULL用SQLite页额度上限触发，不是宿主磁盘耗尽。只读连接限制另核SQLITE_READONLY错误码。预注册23组黄金风险未穷尽所有组合，不把计数当作完备性证明。

浏览器定位限定实际资料索引Panel的role=status，保持12秒与原状态/STOP断言。旧全页定位失败和诊断证据保留；不能把大任务JSON认定为有完整trace证明的唯一失败根因。132是脚本记录flow总数，不等于132互异产品需求全部验收。

历史2170通过/2失败与定向2通过的六份文件SHA全部匹配 `planning/retained-validation-history.json`，没有改写。旧并集建议已被用户新门禁废弃；当前PASS依据是最终新单次2174全量，不使用并集替代。原2172通过、旧包、失败包演练、fixture修正与中断记录均保留。此前过程草案已完整另存 `acceptance-before-final.md`，最终以本文为准。

根RELEASE是当前候选元数据，原始交付副本和git历史不覆盖；当前指向CONT34清单/说明，verification_status明确仅指向最终包外验收，不提前声称通过。详见 `metadata-semantics.md`。

## 未覆盖边界

本轮不修任意SQLite页/基表损坏、其它业务索引、FTS全文索引或交易库；子串搜索语义保持。Windows、真实供应商/付费账单、真实行情/券商、策略收益及前向交易日观察仍未因本轮Linux合成工程测试得到证明。无真实交易、付费服务、新凭据或权限扩大。

允许将此结果作为CONT34工程里程碑同步依据；远端发布读回由root另行完成，不把本地包演练称为用户部署。
