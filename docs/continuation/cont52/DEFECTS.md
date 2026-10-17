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
