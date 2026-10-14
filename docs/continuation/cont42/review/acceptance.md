# CONT42 最终独立工程验收

**PASS：限定WALKFORWARD / DEVELOPMENT三臂的报告治理、账务金额分解及原始合成输入重训后报告重建。完整S1和234条未完成，真实影子/实盘没有启用。**

独立复核者 `/root/independent_qa` 实际执行 `review/final-readback.py`，退出0；输出 `final-readback-command.log`，机器核验 `final-evidence-verification.json`。本次只读，不启动测试/服务。347源码逐文件核验与最终冻结一致，SHA `c55ca90e54b1f379ae89b417cc090b106f20076d8b7bc660ee3b3515b762271a`；根VERSION/RELEASE/README/Plan与冻结payload一致。

## 实际最终门禁

| 门禁 | 已读回结果 |
|---|---|
| 单次完整后端 | **2496 passed，0失败/错误/跳过**；pytest1221.38秒，wrapper1222.910秒。25独立和2作者实例全部包含在总数，非另加。JUnit与2496预收集nodeids逐项匹配。 |
| 前端/构建 | 14项前端通过，wrapper0.721秒；构建5.928秒通过。 |
| 完整浏览器 | 38脚本、193流程，374.388秒。新报告脚本8流程含真实开发期worker、普通政策表单/CAS、三臂日周月生成、归因、下载、禁用留史、viewer拒写和刷新不读FINAL；生命周期完成停止、端口关闭。 |
| 隔离重建 | 新锁定venv，14.830秒；从包内原始合成输入实际拟合2fold、生成18预测批次、3臂账本并重建报告，source/policy/daily_records/total_return/attribution均MATCH。原仓库和导出库路径访问受阻，全SQLite连接禁止，未尝试访问；whole_experiment_reconstructed=false。 |
| 隔离工程包 | 98.996秒通过；**218 payload、1,313,629字节**全部与当前工作区逐字节一致，包SHA `052473c2d4e21ec8f3530aa08e397d9ba734d3d6f0d61dd584691afb83a2ff02`，manifest SHA `7e70f8a925c451f1b50aa990677293875bdceea4961ac9976d65281a8c7ee1c4`。schema5/2无迁移；报告/禁用政策历史、源库/资产/凭据事实保留、备份恢复/candidateHTTP/STOP/worker启停通过；未部署用户安装。 |

六份记录均实际check_record通过，绑定同一最终源码、锁和日志SHA。后端重跑命令绑定retry脚本与最终VERSION/RELEASE，运行完整tests且无-k筛选；使用新/workspace TMPDIR/basetemp，不修改测试门槛。已有gzip.compress参数仅一例导入时间mtime不同：严格仅gzip头第4–7字节，其余压缩数据和参数完全一致；双方原nodeid及字节在机器核验保留，其余2495逐项完全匹配。

## 独立金额与安全判定

黄金三会话NAV10000→9998→11148→11245，累计1245=外入1000+价格200+分红50−交易费5；代扣10另列负贡献，到账不重复收入。价格来自股份与标价/成交价的显式计算，不能用残差填平。100持股→100持股+100应收→200持股，首日价格−500与权益500对消，领取日权益贡献0且价格200。独立反例覆盖1分差、重复/孤立成交、明细不符、错登记数量/证券、初始合法登记与未来登记、未知/陈旧/覆盖不足。

治理核验包括旧CAS/旧preview拒绝，禁用不删旧报告，角色不扩权，可信外置SHA、跨源绑定与无数据库真重训；即使篡改报告后重新自签内外摘要并传新anchor，真实重训后仍DIFFERENT，不能以自报结果证明一致。金额贡献不等于可加TWR收益，非因子/因果归因，不提供未知成本基础的已实现/未实现盈亏。

## 失败记录与三候选链完整保留

1. 首候选source51d593...完整浏览器遇DATASET_REVOKED：新脚本误复用前序已撤回数据身份。旧包/根payload/source/log保留，后端当时未启动。到第二候选010657...唯一源变化为新浏览器自著来源/version/文档URI/显示名；独立从旧ZIP核对精确文本替换，生产守卫、断言和输入数值未改。
2. 第二候选完整后端真实2495通过/1失败：旧发布独立测试expected遗漏新增脚本。到最终c55...唯一源变化为该expected列表正确位置加一行。完整顺序、停止清理、token脱敏断言保持；旧包/根payload/完整JUnit失败与4项定向通过全部保留，不拼成最终成功。
3. 最终源码首次全集因独立/tmp分区耗尽出现2315通过/4失败/177错误。独立XML确认全部181错误message为disk is full或Errno28，原record exit1与source/log摘要一致。失败临时目录只迁移保留，没有删除：本次独立逐项重哈希 **77,480个普通文件、1,007个链接、3,312,827,327字节**，全部符合迁移清单。源码和根metadata未变，改用/workspace新临时目录后重新一次完整2496通过。前五个门禁同冻结有效，不必重复；没有拼接失败全集与重试结果。
4. 本轮7份失败记录及原CONT34 2170通过/2失败和两项定向重验六文件SHA保持。两次QA断言契约误期、依赖/浏览器标签错误及包外绝对data-input预启动错误均如实保留，见findings。空白例外精确限定9份原始失败log/XML或原下载CRLF CSV，其余git空白检查退出0；没有源码例外。

## 发布与原需求边界

RELEASE为v0.42.0-rc.1当前候选指针，父版本 `d2f32b269c5d6f53b9400e9e4b77de824e91b6a3`；原v41 RELEASE和original-delivered字节经git父对象核验不变。verification_status指向验收证据而非预填PASS。三候选旧包和根payload也分别核验。

234条唯一且CSV/JSON ID、状态、范围一致，**19 implemented /185 partial /26 not_implemented /4 blocked**，所有状态与v41相同。仅P002/Q19/Q21/Q32范围更新，保留prior_assessment_cont41；P018和R41整行不变。不能将首个报告家族升级为整个Q19/Q21/Q32完成。

本轮重建只含合成DEVELOPMENT计算与固定报告；FINAL、治理历史、研究准入不重建，不能将旧审批当新批准。其它实验家族、自足完整治理/许可/审计包、全报告口径与归因仍有内部工程缺口；真实授权数据/PIT、Windows现场验收与策略有效性分别待验。真实影子当前软件仍拒绝非合成输入，真实mode/adapter/当日可用性/计数/恢复对账须后续实现验收，不能仅供数据即启动。有效真实前向观察0日，60日不能用测试/回放折抵；实盘继续禁用，无新增付费、凭据或扩权。

本文件是本地最终工程验收。私有GitHub提交、推送与远端读回由root随后完成；不将本地PASS称为已经发布。
