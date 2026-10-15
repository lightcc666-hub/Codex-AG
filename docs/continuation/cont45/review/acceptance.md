# CONT45 第四候选独立工程验收

**PASS（限定本轮工程范围），完整S1与原234条尚未全部完成。** 独立身份 `/root/independent_qa`；2026-10-15实际执行只读核验脚本exit0，未重跑测试或启动服务。命令/日志/摘要见[final-readback-command.json](final-readback-command.json)、[final-readback.log](final-readback.log)，完整机器结论见[final-evidence-verification.json](final-evidence-verification.json)。

## 当前用户可做

对六类已有合成日线研究按各自适用层级查看共享评价和显式事后预测分组；旧报告不回填，MODEL TEST/WF OOS与成熟标签截止有界，UNKNOWN不补零。登记有限研究版本、追加研究使用请求/批准/暂停/退役历史；显式选择版本的新评价受当前来源资格约束。导出时独立保存SHA，canonical运输后离线核验历史不恢复权限、不消费FINAL或新增生产批准。

## 最终同版证据

冻结384源文件：`4941c3474da4886c5fa916aed77e124074e3282a9c482d7b7ce4a13e1b3f9c86`。所有最终记录check_record通过，当前源码、依赖锁、日志、VERSION/RELEASE/README/Plan四载荷摘要一致。

| 门禁 | 独立实读结论 |
|---|---|
| 完整后端 | 单次`pytest tests -q`，2669通过，0失败/错误/跳过；36本轮独立实例包含其中；pytest1018.84秒、wrapper1020.351秒 |
| 构建/前端 | build通过6.412秒；28前端通过，wrapper1.472秒 |
| 真实浏览器 | 41脚本摘要全部PASS，wrapper405.206秒；最终process_record_removed与api_port_closed均true |
| 冻结输入/包 | 本候选生成14输入；237包载荷逐字节等当前工作区；6 unified+7 evaluation+1 strategy离线结果分别EXACT/VERIFIED |

实际最终包 `/workspace/Codex-AG-artifacts/v0.45.0-rc.1.zip`，1,437,491字节，SHA `4bc2894265f795a90038e8fc4746cca4f43a76fd101f7f5b890e2f1d7c257734`。包验证wrapper9.994秒，冻结输入17.852秒。复用锁定依赖，不是本轮fresh环境、部署用户安装或包备份恢复测试。

收集2669节点与JUnit逐项一致，唯一已有gzip参数由导入时间生成mtime，严格限定同一用例/同参数且只允许gzip头[4:8]四字节变化；其余字节和2668节点完全一致，双方原节点保存在机器结论。未忽略一般参数或跳过失败。

浏览器原有摘要208条flows；CONT45摘要没有flows计数字段，按实际场景记录，不虚加总数。新UI实际覆盖WALKFORWARD、PERIOD_REPORT和RULE；MODEL另有API预览，populated场景部分PORTFOLIO/COMPARISON源被封存或无合格已发布源，明确保留阻断。不能称六家族全部UI通过；六family离线重建由14case包证据另证。历史批准包上传、暂停阻断、canonical及大请求运输已走实际新UI。

## 缺陷与候选历史未抹除

- 候选1：浏览器Playwright大响应inspector缓存失败；另查出standalone治理快照Node数值拼写运输缺陷，canonical修复保持外部SHA严格。保留132文件，未启动完整后端。
- 候选2：实际大包导出16MiB与HTTP10MiB不一致，浏览器失败；仅3精确verify路由16MiB、导出完整请求wrapper有界，权限未扩。保留170文件及旧ZIP，未启动完整后端。
- 候选3：浏览器通过；完整后端2668通过1失败，旧发布独立测试预期清单漏cont45-browser.mjs。只补正确位置entry，全部精确顺序/清理/脱敏断言保留；保留209文件及旧ZIP。定向4通过不替代最终全集。
- 候选4：重新冻结并取得本页同版完整门禁。容量路径明确迁至`/tmp/c45b4/final-backend/py`，不删除旧workspace。原CONT34失败与定向修复六份历史SHA未变。

开发轮曾发现排序导致derived自验不一致、撤回资格误UNKNOWN等实质问题，修复及原日志保留；独立测试字段旧shape错误也明确记录，不冒充产品缺陷。36独立覆盖包括FIFO442元、共同证券迁移1/2与1/3、缺会话/迟标签、角色/CAS/撤回、治理备份恢复与孤儿历史、暂停阻断、禁SQLite离线、canonical/bool/外部SHA、完整wrapper容量。测试数量不替代完整条款验收。

## 范围及剩余工作

234全JSON与原父版本完全一致，CSV一致，**19 implemented /185 partial /26 not_implemented /4 blocked**。本轮未提升整条状态。原S1仍有内部工程：账户级成本与补偿/通用负债，净退出合并及PendingExit，跨计划搜索预算/多重比较，完整适用阶段批准撤销与旧入口治理，以及PIT/模型公平对照/容量性能/失败旅程等原矩阵缺口。完整逐条索引见[s1-gap-inventory.json](s1-gap-inventory.json)，有限顺序见[remaining-work-order.md](remaining-work-order.md)；不能藏为仅外部数据等待。

本轮治理是有限研究版本事实；旧worker并非全部纳入，月评不是晋级，离线VERIFIED不证明外部真实来源或当前准入。未知初始成本、基准资格与不完整估值保持限制；分组标签均值不是可交易净收益或统计显著性。

Windows、真实供应商/券商/行情许可与覆盖、真实基准、策略有效性未被合成工程证明。真实影子mode/adapter与有效观察证据仍有内部建设，现有守卫不移除；真实有效观察0日，至少60个有效交易日自然时间不能由测试折抵。实盘、付费服务、新凭据/扩权均未启用。本结论不含Git远端同步结果，私有发布读回由root后续独立记录。
