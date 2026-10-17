# CONT51 有限工程独立验收：PASS

范围仅MODEL TEST与WALKFORWARD DEVELOPMENT OOS的运行前预测诊断协议、评价与统一复核链，以及本次发现的MODEL双产物依赖恢复修复。允许交付本地研究版本；不是整个S1/234条PRD完成、真实策略有效、历史盲测、Windows验收或实盘许可。私有GitHub同步及远端读回尚由主代理随后完成，本报告不提前宣称已发布。

## 同源最终验收

唯一最终身份为planning/final-source-r2.json：466源码文件，SHA256 0a79e3ee1417da70457cfd5df508dfb0637db4deb4357514723fdcdb3c328800。最终独立逐文件重核466源码、8元数据、5harness、2044历史记录及dist三文件size/hash，全部一致。原r1冻结及H2启动前失败保留，未拼接两套最终身份。

- 后端单次完整JUnit：2978 tests，0failures/errors/skips；原日志2978 passed、4 warnings、1316.60秒，coordinator PASS。
- build PASS；frontend48passed、0fail/cancel/skip。
- 全部浏览器终态PASS，477.487秒；名单口径46 Node脚本+1 Python存储诊断，不把PASS文字行数当测试数。CONT51两实际下载正确锚均EXACT、错锚均REJECTED，编辑/迟到预览失效事实均true。
- 隔离发行包23案例：16 EXACT及7对应历史VERIFIED状态，原21例保留，新增两个协议实际浏览器下载。逐项核实际输入、独立anchor、日志及结果hash、终态与manifest对应。ZIP SHA256 1b4ce0056ac856b771fa492573cb96f6d89954be3b72aae29b11dc1eed57a59b，278 payload文件。范围为隔离包字节及离线CLI，复用锁定依赖，不冒称fresh install、独立venv、迁移/备份恢复或包内API-worker启动。

各最终coordinator的source/payload/dist/history/helper unchanged均true，原日志hash独立读回相符。本次独审没有重复运行测试或模型，仅核已有证据及归档流。

## 八旅程有限闭合

1. 双入口实际preview→创建冻结→原任务→预测评价→认证下载，protocol绑定输入、配置、预算、subject/run及代码；UI正常和失败路径均有实际证据。
2. 五日固定整数黄金包含并列rank、不等截面、空日期；实际MODEL导出另以独立Decimal公式验证五会话，最终现场文件SHA dfcdc7f424d63291978def6d37c4d20bdbe8c0760842910790abdb0fa50fcf96。本审再次按中心化协方差式及平均并列rank从原行计算，五日IC/rank IC均在1e-26内相符，原件纳入secondary归档。非伪造模型整数输出。
3. 改方向/窗口/截止形成新身份，旧对象不改；旧preview冲突拒绝，迟到响应/编辑预览作废。
4. 旧完成任务不能补贴事前资格；POST_HOC及重复暴露保持，NOT_ESTABLISHED不洗成历史盲测。
5. 成熟/不足/全成熟常量/缺失分开测试；expected sessions和label-stage排除事实保留，窗口不缩总体。总体仅已声明预测/feature-ready候选，不扩称全市场证券。
6. 撤回、封存、角色和worker错配链通过后端；owner浏览器旅程不代替权限验证。
7. 真实子进程journal发表后owner激活前退出、启动恢复唯一评价、取消/原键重放/旧worker围栏通过。D1真实原失败和修复补验完整保留，最终全集覆盖修复版本；失败及预算记录没有归零。
8. 两普通UI真实正常/失败→实际文件下载→隔离重算/外部锚；删日期、换协议、改结果再自重hash拒绝，旧包保持原语义。23包通过不意味着所有历史或现实研究可复现。

## 八组保全独立实查

依据planning/runtime-preservation-receipts/index.json及八原收据副本，逐项对workspace实际归档、manifest、receipt重新算SHA；副本与原收据字节一致。另对**八个实际zstd归档全流解压读取而不落盘**：所有可归档成员类型、mode/uid/gid/纳秒mtime、常规文件size与内容SHA、软链目标、硬链inode内容关联及完整成员集合均通过；zstd尾部校验退出0。不是只相信receipt布尔值，也没有大型解包或新应用测试。

| 组 | 实际流成员 | hardlink成员 | 已恢复文件样本 |
|---|---:|---:|---:|
| secondary | 134090 | 69 | 8 |
| primary | 5467 | 0 | 8 |
| round1 | 134 | 0 | 8 |
| round2 | 1853 | 0 | 8 |
| round3 | 12801 | 16 | 8 |
| exports | 481 | 0 | 8 |
| package | 319 | 0 | 8 |
| bootstrap | 9 | 0 | 5 |

61恢复样本在暂存与workspace副本均重新验证bytes/hash/mode/uid/gid/mtime；所有源根仍存在，未删除原现场。round1使用精确r2成功helper 0e8ee712eb581a403ef8461b8f05b82368cdbe7799145e6547c2f00c768fca11和固定收据；其余七组使用r3 helper 7b213f95e9efcd13b31520965551243c40ca7024ed1f07c92b264e15a31743fe。r3对旧round1只接受精确helper+收据兼容，不是放开任意旧版本。最后bootstrap配对VERIFIED_EIGHT_ROOT_FILE_EVIDENCE，七peer与自身构成八根。

唯一例外：round3/browser-preflight/temp/org.chromium.Chromium.phGwgb/SingletonSocket。完整manifest有该socket lstat元数据，归档明确排除这一非可归档节点；本审读取原节点仍为socket且dev/ino对应。round3 manifest12802项而tar12801项差额恰为该节点。通信状态未捕获，不能声称所有运行对象完整恢复、数据库WAL可重启或完整进程重启已验证；常规数据库/main/WAL/SHM文件字节证据保全不等于数据库健康验证。

实际lstat allocated按dev/ino去重并含全部目录及旧失败输出重算：workspace125235200B、tmp125124608B，均低于每盘256MiB预算。原首次收据超限失败输出继续保留，后续manifest预算阻断及r3重分配没有扩大总256MiB或删除已成功peer。归档在workspace是真实完整文件副本，但仍是同环境单机保全，不是异地备份；tmp失效风险和整环境丢失风险仍须明确。

## 历史、需求与限制

原v50 RELEASE完整副本SHA0add5d515ef38ae04276502de3fd199338cf70bc26adec997acb43562d47b538，旧scope及候选链保留，新metadata只指外部验收不改写为自称PASS。r2冻结修正独立留史。原D1/T1/T2/H1/B1/T3/H2失败日志与现场保留，各轮不相加冒称单次最终通过。

234基线再次逐字段对应原audit，19 implemented/185 partial/26 not_implemented/4 blocked，无升级整条需求。当前诊断是描述性，非净交易收益、因果效果、统计显著性或晋级；MODEL不新增跨家族搜索账本，外部搜索历史UNKNOWN。真实来源资格/基准、Windows、真实接口、Qlib及前向分别未验，真实前向0天，实盘关闭。

结论：本包有限工程验收通过；后续私有版本提交、远端同步与读回必须另交事实证据。既往清理授权已耗尽，本验收不授权新增删除、付费、凭据或权限扩展。
