# Candidate2 有限交付最终验收待证清单

审查者 cont50_contract。只读审查原八旅程、独立黄金、实际测试代码与既有XML；没有运行测试/服务，未改源码、元数据、harness或历史证据。本角色是data_continuity作者，本文提供范围核对，最终独立产品质量批准须由非作者完成。

冻结：458源码，SHA256 `4248105afc544a5206436634089ee594e9f03a906189c6d06d0191a1e4eefa29`。读取时candidate2 build/frontend coordinator均PASS、exit0、source_unchanged=true；后端RUNNING，无终态。不能将candidate1的2950通过或早期29定向通过拼成candidate2全集通过。

## 八旅程与待证项

|原条款|精确测试/证据入口|候选2验收要求|
|---|---|---|
|1 同黄金跨格式、原件/单位及恶意解码拒绝|finite脚本test_same_golden_csv_parquet_original_and_normalized_identity；test_cont50_parquet及parquet_process|完整后端中的拒绝例＋候选2六条有限补验中的直接CSV/Parquet对照均须通过|
|2 重复业务事实、尝试保留、幂等冲突|test_pages_resume_receipts_and_exact_publication；test_independent_transport_key_cannot_change_body_or_domain|最终XML对应项通过；首次received_at及计数未重复，不以物理尝试等同新业务数据|
|3 页1/2确认、页3超时、真实重启续接|finite脚本test_two_confirmed_pages_third_seam_timeout_new_process_continues|候选2直接六条补验；此为真实子进程故障注入，不是供应商网络超时|
|4 丢响应、乱序、发布前后崩溃|data_continuity真实进程publish测试、independent双进程/撤回顺序；finite发布前crash|最终全集＋候选2发布前精确反例；不得曝光半快照|
|5 连续增量、拒绝与有限恢复|finite EXTEND例；预算/cancel/pause/CAS/权限；真实Parquet timeout WAITING→新进程resume|后端新三例及六条补验均通过；预算不重置。尚无真实供应商429/限流协议，不得声称已实现|
|6 更正/PIT、旧研究固定|independent_two_security_pit_golden；finite旧实验report/result_hash更正不变|最终全集黄金＋候选2旧报告保全直接反例|
|7 撤回/到期/不自动恢复资格|来源控制receipt/撤回/历史导出；finite source expiry|最终全集＋候选2穿越到期边界例；资格UNKNOWN|
|8 UI固定研究→报告→下载整链复核及篡改拒绝|当版全部浏览器中的cont50；data_replay攻击反例；21项包中DATA_CONTINUITY|必须真实终态：全部浏览器成功、当版下载外部锚一致、隔离包21项全通过。新UI预检不替代全部浏览器|

重要缺口：原六条补验脚本位于planning/finite-journey-verification.py，不会被pytest tests收集。实际读取finite-candidate1 XML为6项无失败跳过，但仅旧候选身份。由于本次修改data_continuity，不得默认其结论覆盖候选2；应在正在运行的后端正常终态后，以新绑定、新输出、小预算完整重验六条，不需因此再次重跑完整后端。root负责准备/审定适配harness和预算；本审查没有执行或改写它。

“无依赖研究不受影响”应结合当版浏览器完整独立研究正常链与暂停状态作用域核对；没有单条同进程并发证明时，不夸大成并发隔离压力验收。资源恢复仅明确人工pause及真实受限解码子进程timeout；真实上游限流仍外部协议未验。

## 手算golden口径复核

原A价格10→11→12.1、B20→18→19.8。每天收盘后50/50再平衡：日收益0%、10%，10000→10000→11000。将A第二日更正为10：日收益−5%、15.5%，10000→9500→10972.5；累计9.725%，回撤5%。固定持有末值仍11000。数值算式一致；该数学参考允许分数份额、无费税滑点，不能拿9.725%去要求含整手/实际成交时点的规则策略报告。

PIT四截止核对：13日08:30 historical4/replay2；14日12:00均6且A13=11；15日12:00均6、historical A13=10/replay=11；16日09:00均6且A13=10。测试直接断言这些数量/价格以及旧物理6行、新7行和coverage不推进。available_at是声明可用时间、received_at为受控服务器时钟夹具，均不能证明真实历史来源。

## 最终发布检查

- [ ] candidate2最终后端正常退出0；XML全测试数、失败/错误/跳过、warnings逐项读取；所有源/包输入/历史/辅助脚本前后身份一致。
- [ ] 六条有限旅程在candidate2身份下直接通过；保留candidate1六PASS及其范围，不拼接为一轮。
- [ ] 当版完整浏览器名单全部通过，真实后端、实际下载和外部锚可核，正常停止；任何diagnose非零分别解释。
- [ ] 当版dist hash与成功build receipt前后一致；15个当前API导出＋6个当前浏览器下载，精确21项隔离包全部完成。
- [ ] 非作者复核修复和全部适用结果；新缺陷阻塞，不降低合同。
- [ ] 最终后端现场按预算持久保全并校验；不复用candidate1目录或覆盖归档，不再删除。
- [ ] 234矩阵范围保留、原始失败证据保留；版本/中文说明/私有远端同步和读回由root完成。

本包终点是合成/人工文件八旅程可试用，不是S1或234需求全完成。真实授权/基准UNKNOWN；Windows、真实接口、自然前向观察分别未验，真实有效观察0天；实盘关闭。单环境归档不是异地备份，完整运行重启恢复未因文件样本校验而被证明。
