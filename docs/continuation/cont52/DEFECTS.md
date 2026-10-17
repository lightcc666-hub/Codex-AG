# CONT52 失败与修复记录

全部原现场保留，没有删除依赖、旧环境或失败记录。

- 环境首次npm查询默认缓存不可写（ENOENT）；改用workspace显式缓存后锁定pnpm安装成功。
- Playwright官方浏览器下载返回403 Domain forbidden；未反复重试或绕过域名限制，使用既有系统Chromium实际启动/DOM验证。首个smoke误用不存在的直连playwright-core路径，改用已锁@playwright/test后通过。
- 量化attempt1误把固定预测batch当WF数据读取date：6通过、2失败、4错误；修为decision_time上海日期，不修改黄金预期。后续定向最终20通过。
- 前端首次build发现progress.data可为null类型；修正可选类型后构建通过。最终定向5通过。
- 独审发现进度只验最后压缩快照、可回退已完成状态；改为逐行有界解压/hash及身份链、单调状态和已完成账本保护，并添加篡改反例。
- 独审要求发布纯重算保留只读租约/取消检查，已接入，不再写进度或重置执行预算。
- 新浏览器attempt1因多个alert导致严格定位二义失败；实际边界拒绝已生效。修复脚本精确定位并增“非法输入未发送请求”断言，attempt2真实浏览器通过。
- 发布检查发现托管安装不执行模块init_db，新进度表需正式迁移；新增business6→7注册迁移与失败封闭/事务回滚验证。旧运行目录不修改。
- 保全工具首次小自测夹具缺Git元数据而退出128；保留失败，第二次仅修自测Git HEAD注入，非空文件及元数据/链接/socket限制实测通过。

定向通过不是最终冻结验收；后续失败、修复与最终收据在CHECKPOINT及review中追加。

- 最终定向attempt1在收集前因默认repo var仍为早先开发schema（无新marker）被拒；保留该现场，改用每次新ASHARE_VAR_DIR，不自动补写标记或删除证据。这是新fail-closed守卫实际拒绝，尚无测试执行。final runner同样固定独立bootstrap runtime。

## Candidate-1 最终全集旧治理兼容回归

2026-10-17：单次完整后端3041通过、1失败（3042总数，无跳过）；旧test_cont24_governance的零参数身份provider被无压力路径新增False实参破坏，历史决定查询返回500。原失败日志/XML/冻结副本和完整现场保留。修复comparison_research统一身份选择器：无压力仍零参，新压力明确True；旧断言不变。round5-compat针对性6通过不计最终全集；必须candidate-2重新冻结和完整验收。

## Candidate-2 浏览器第一次：新环境venv路径不齐

完整浏览器在旧browser-cont34-library-index.cjs:20停止：故障注入硬编码repo/.venv/bin/python，但新锁定依赖安装在/workspace/cont52-venv，仓库.venv不存在，spawnSync无法启动。初轮已执行旅程不作为全浏览器通过；原日志、诊断、截图与managed-runtime保留，服务正常stop。仅新建repo/.venv符号链接到同一已核依赖目录，未改产品/测试/冻结harness；verify_freeze仍通过。补充协调脚本及不可变manifest见review/browser-retry-runner*，前后复核身份、原失败和构建来源；计划全47Node+1Python从头重跑到独立路径，不拼接首轮通过数。

## Candidate-2 浏览器第二次：新增脚本读取全局封存日期

修复venv路径后完整重跑通过旧CONT34及后续旧旅程，但新增CONT52在共享demo rows返回409后raw.items.map失败。真实API日志证实SEALED_HOLDOUT_ACCESS，全局封存按日期重叠跨dataset生效。已将脚本改为2018独立80会话×3证券自著输入、2017参考可用时点，并补HTTP状态错误；全部原矩阵/阈值/导出断言保留，不放宽守卫。此修改改变冻结source，candidate2的3042/53/构建通过不能移作修复后最终验收。新候选全集因完整现场保全峰值不足阻塞；原两次browser失败与两个backend现场均保留。

## 夹具修复定向attempt1监测竞态

实际API已建立共享demo读取200→真实首次试用登记→409封存前提；目标压力脚本进入worker轮询。监测器扫描artifact_staging时文件被原子发布重命名，lstat FileNotFoundError导致按保护流程中止。产品异常未被确认；ops修复只容忍扫描期间已消失路径，其余容量/时限/终止保护不变。原ops源码、日志、JSON与现场保留；attempt2用新目录，不覆盖。

夹具修复定向attempt2已PASS：共享demo封存前200、封存后409、完整新压力旅程后仍409；7×5、数值EXACT和错误锚REJECTED通过。该定向结果不替代新冻结全验收。停止后端口关闭，现场和操作源码已归档恢复。
