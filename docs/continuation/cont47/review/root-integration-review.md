# CONT47 root 集成独审（实现中，只读）

结论：暂不可冻结验收。未运行任何测试，未修改产品；下述依据当前源码静态检查，不把此前8项定向通过当本版证据。审阅 core.py、platform.py、ledger_monthly_reports.py、security/main相关路由、replay-account-bundle.py、application_releases.py、release_recovery_facts.py，并交叉读取 lifecycle/schema 接口实现。

## 必须关闭

**R1：月报离线 verifier 缺完整语义校验。** `verify_monthly_report`仅校顶层字段集合、摘要、账户关联、估值结果及authority；没有校验month/as_of/period/valuation模型。将合法报告period.monthly_return改为1、daily_return_series_complete改true、end改未来，并重新声明外部anchor，即可能得到 VERIFIED_HISTORICAL_ACCOUNT_REPORT。hash保护用户给定字节不等于验证这些字节的语义；纯verify入口应拒绝自洽hash下的虚假统计声明。建议复用严格输入模型核验月份、时区、唯一证券/合法价格和状态；独立重算完整period精确比对，并校验as_of在固定session且不早于历史快照的有效事实边界。未知或多余字段不应悄接受。

**R2：截止事实边界不完整。** create_report只用accounts.last_trade_date阻止倒填报告，但新费用确认/结算/参考补偿未提供独立业务会话，事件trade_date也可能为空。必须事前固定这些事件继承哪个有效业务会话，并在报告/重放共同验证；不能用今日追加到当前状态的事实声称任意过去截止。若只有当前快照可用，明确截止语义并保守拒绝无法证明的历史日期。离线验收还须重复这些判断。

**R3：J8功能闭合不能用纯金额测试替代。** 目前报告诚实标 POINT_IN_TIME_MONTH_TO_DATE_ACCOUNT_EVIDENCE，monthly_return=null、无完整流序列；这是正确限制，但不是有资金流的月度收益报告。冻结黄金J8的+10%/−10%/外部流入500→−1%须通过明确支持的既有报告入口或受支持适配验收；若本次未接入则保持未闭合，不能把calculate_valuation定向测试当TWR验收。不得为了完成把unknown改零。

## 已见合理防线

- account_coordinator增加同目录DB-first反向嵌套拒绝，保持storage mutex→文件锁→DB顺序；STOP/resume共用外层协调，未宣称跨库原子提交。最终仍须确认所有ledger写入口覆盖；Windows文件锁未经本次验证。
- 估值现金包含冻结现金，未重复扣冻结；应收股份与已交付股统一按明确价格计值，现金A和L分别加减；STALE只保留估计NAV、qualified NAV为null。该公式与J6零成本bonus政策兼容。
- 报告/观察表append-only、持久business_key及报告head/观察head CAS；观察不授批准。完整历史bundle绑定报告摘要，CLI强制独立expected SHA，输出文件用x保护历史。
- 16MiB入口在security和纯验证侧均有限制；未知估值保持null，不凭成本补市场价。
- 0→1正式migration在caller事务内执行并foreign_key_check；迁移连接的context负责continue后的commit/checkpoint，未发现continue跳过提交问题。
- 恢复事实分流调用完整lifecycle replay和月报history验证，并将活动限制、未完PendingExit、未结算义务保守列为阻断。这些结论仍依赖正在实现的replay确实独立重算，当前不作终验PASS。

## 后续精确检查

月报schema validate目前只验列名及trigger存在，未验证trigger正文、唯一约束/外键，弱于lifecycle结构验证；建议匹配规范定义并加失效保护反例。历史report的id/created_by/period需严格绑定，观察列表读取也应使用完整history语义验证，不能只看链hash。恢复只读连接需确认构建bundle绝不执行懒DDL/写表。CLI保留历史SHA不代表包自动完整，遗漏必须由预先独立anchor或事件尾部完整性判定。

最终需在修复后增加针对R1/R2的独立反例，再由root统一排程运行；本次未启动pytest、服务、包或迁移。

## 相邻会话月度链补充设计复核

接受 root 提出的有限实现：同账户不可变 previous_report_id 链，双端有效正NAV、相邻声明会话且事件区间无外部流时计算收益；否则UNKNOWN/明确拒绝，不跳样本。独立黄金见 `monthly-chain-goldens.json`，未运行。该功能可以闭合本包**无外部资金流的声明会话月度收益**；原J8有500外部流的−1%数学黄金保留，本地链应给UNKNOWN，不得把它改为PASS。完整资金流TWR仍通过既有支持入口验证或明确剩余范围。

精确口径：

- predecessor必须同账户、同固定协议和日历，as_of为当前as_of的紧邻前会话；报告事件head必须是当前head的祖先。不得接受同日多个快照替代跨日序列，不能换账户/换日历拼链。
- 收益使用未作展示舍入的比值进行Decimal运算，再在末端按冻结精度显示；NAV为零或负、任一点STALE/缺价、转入或其它未支持外部流均降UNKNOWN。费用确认是真实经济损益，结算不得再次扣收益；纯参考补偿无收益。
- 外部流检测使用前后快照事件序号/head之间的全部新增事件，不仅按trade_date筛选，避免倒填业务日期漏检。无显式day的事实继承固定有效会话应写入权威事件，离线重算核验该规则；收到时间不冒充历史业务时间。
- MONTH_TO_DATE_COMPLETE须有上月最后声明会话基点与本月截至日全部声明会话。完整月还需固定日历覆盖下一月且截止为本月最后声明会话。只可称声明日历完整，不能把手工删掉的交易日当真实交易所完整月；toy黄金明确二月仅三个合成会话。
- 缺日后重设baseline不恢复月完整；任何无效中间点不能略过。跨月避免无限累积历史，可使用独立核验的上月末基点作为新月根，但基点经济snapshot与来源head必须完整验证，不能把其旧月收益复制成新月收益。
- 上限32层、16MiB必须显式拒绝超限，不截断证据；完整递归验证应限制深度后再下降，防恶意离线包导致递归资源耗尽。避免同一前驱完整包在多处分支指数复制。
- 验证器必须重新计算period、日收益、累计收益、完整性及UNKNOWN理由，并精确比对声明，不能只核摘要。追加新月报告不得改变旧报告SHA或自动产生批准。

小黄金：C1000、q100，前月末价10→NAV2000；次月三声明会话价12/9.8/9.8→NAV2200/1980/1980，日收益+10%/−10%/0，复合月收益−1%，不是0。费用100从NAV2000到1900为−5%，随后现金结算NAV1900不变为0。R1/R2需以修复源码和独立反例实际关闭，当前仍是设计接受而非实现验收。

## 第三轮实际独立反例：未通过

root授权后唯一执行 `tests/test_cont47_independent.py`，隔离 `/workspace/cont47-independent-r3-attempt1`，实际 **8 passed / 1 failed / 1 warning，4.64s，exit1**。原始日志/XML和执行摘要见 `evidence/round-3/independent-attempt1.*`；执行摘要源码SHA为运行后采集，不伪称独占冻结源码。未运行全量。

**R4 critical已实证：第二次开户可凭空增加现金而获离线验收。** 对合法账户历史追加第二ACCOUNT_OPENED（cash_delta=100分），同步导出cash/available/risk现金为20001，保持initial_cash=20000，重算链和外部声明SHA；公开 `/accounts/lifecycle/verify` 实际返回200、VERIFIED_HISTORICAL_ACCOUNTING。独立测试正确预期为409/422并失败。必须强制唯一首条开户与初始现金绑定，后续资金流不得伪为开户；未改变拒绝断言。已通知root及backend作者，待修复实际复验。

其余8项实际通过：未知事件、每lot成本总和不变的错分摊、部分700目标600+100后仅剩300不全退、撤销确认后拒新成交并保留旧重复、未交付权益重复估值/错税两个反例、跨账户月报前驱、参考补偿后旧报告不变。此结果不代表剩余全部月报边界已覆盖，也不能与后续定向结果拼接为最终全集。

## 恢复后的限定续审（未启动测试）

R1/R2主路径代码现已落实：verify_monthly_report重建严格MonthlyInput、重算period、检查所有event最大business day；lifecycle.event为无显式day的补偿/负债等继承last_trade_date或协议首会话，并把day写入事件。可进入反例验证，尚不以静态核对代最终通过。R3限定范围仍为无外部流声明会话收益，真实日历/有外部流TWR不随之闭合。

仍须关闭两个有限完整性问题，已在独有test追加3cases（仅编写，未执行）：

- **R5 schema真实性：** monthly.validate_schema只验列名集合及触发器同名存在。替换为同名SELECT 1空触发器，或重建commands去掉复合PK但保留列名和有效append-only触发器，当前都不会被识别。正式迁移/恢复依赖该校验，需核验列类型/NOT NULL/PK、唯一索引、外键及对应操作与表的触发器完整规范定义，不仅搜名字或RAISE字符串。
- **R6在线观察语义：** list_observations读取仅检查hash链接和原报告存在，未校payload账户/报告ID及SHA/actor/outcome/authority。将一条观察payload改为EXECUTION_APPROVED、actor researcher后重hash（恢复原append-only触发器以模拟已损坏快照），在线GET仍可能展示该错误权限语义，而离线history会拒。在线与离线应共用严格验证。此处不宣称该文本能执行实盘；问题是历史治理证据的可信表达。

原8pass1fail完整保留；新增测试未运行，不与旧运行结果合并。独审未改产品。已提醒root统一排程并等待R4作者修复。

## attempt2运行期间修复静态复核

仅只读复核，未更改源码或测试，未启动进程；root正在统一运行attempt2，真实结果尚待root通知。

- R4修复入口在摘要身份通过后立即调用 `_validate_account_opening`：账户事件首条必须为开户且全历史仅一次，金额绑定initial_cash；零数量/冻结、无订单/证券/业务日、shadow/rules/name身份严格校验。逐账户sequence只要求正向递增而不要求从1开始，允许全库多账户的序号间隔；修复没有误拒正常第二账户的明显问题。原反例的第二开户会在经济计算前拒绝。静态认可，实际关闭待重测。
- R5月报schema现在从同apply_schema生成独立内存规范，逐表和trigger精确比较仅压缩空白后的完整SQL。覆盖丢PK/FK、列约束与同名no-op trigger的已报缺口；非规范等价DDL可能保守拒绝，这是正式迁移契约的明确限制。未放宽到只搜RAISE片段。
- R6在线observations改为完整build_monthly_history路径，数据库account/report/previous列先与payload绑定，再执行完整报告与观察authority/actor/outcome/SHA链验证。已报在线弱于离线的问题静态关闭。
- `_report`新增id由摘要派生、账户、month、created_at列绑定；离线history也校每项report id派生，覆盖新增两个反例。

这些静态结论仅说明补丁对应已报问题；原8pass1fail继续保留，不更新为通过或合成最终全集。monthly-reports列表仍是索引摘要读取，完整证据保证位于detail/history读取；若后续展示索引需宣称已核验，应复用对应校验而不是把列表存在当验证通过。

## attempt2真实读回与runner审查

独立读回合并JUnit：98 testcase、0failure/error/skip，其中test_cont47_independent为14case全部通过；日志98 passed/1 warning、27.33秒，verify封套28.484秒、exit0。R4二次开户、R5两项schema冒充、R6在线观察假权限与两项报告绑定的实际反例已关闭。原8pass1fail仍保留。此为合并定向，不是最终全集。

新增3case只写未跑：NAV为0和−100时保留有效负/零估值但收益UNKNOWN/NONPOSITIVE_NAV；实际公开API构造32个相邻会话报告成功，第33层明确拒绝且列表仍完整32份旧证据。新增后独审预期17case，不把新增计入98通过。

只读审final-runner.py：默认无execute不运行；全程flock串行，固定后端命令单次pytest tests无-k/-m筛选，禁止覆盖已有work/log/xml；预后源/payload/锁/历史SHA与6GiB总容量门槛明确，不删除不自动重试。进程扫描仅辅助特定命令模式，不能当全机排他保证；所有授权验证应统一使用同锁。

需在最终使用前收口：target-browser.py虽原子认领runtime，但OUT使用exist_ok=True并最终write_text生命周期文件，直接复用OUT可覆盖历史；独立运行亦未取得c47-verify.lock。建议新OUT原子认领并统一锁（由父runner持锁调用时明确继承契约防自锁）。final-runner历史清单当前只有CONT34/45，需将CONT46完整候选保留和CONT47已发生失败证据加入冻结清单；两个docs下runner不在产品source scope，须单独记录前后helper SHA。这些是验收证据保护问题，不涉及改金融断言。

## 最终冻结前检查

当前预冻结意见：无新产品critical；可在当前源与根元数据冻结、保留清单生成后进入最终适用全集，尚未写最终PASS。

复核replay变量冲突修复：持仓计算函数统一held_quantity，撤单局部整数cancelled_remaining_qty，后续公司行为、退出登记与残量重放不再调用被遮蔽的整数；不改变原算式或容错吞异常。root报告目标浏览器attempt2真实通过15流程并关闭进程，独立最终读回仍待所有门禁完成。

元数据实际核对：planning/RELEASE-v46-before-update.json与当前HEAD旧RELEASE逐字节相同；新RELEASE未删除任何旧顶层key，当前版本/引用更新与新增account_lifecycle_scope合理。ledger read0/1/write1与正式迁移及README一致，other_databases0仍保留历史其他库语义；234数量与真实前向0/livefalse未提升。读取时source_sha256/source_files仍为旧v46待填，必须在最终测试前更新到本次freeze，不使用旧哈希。README/Plan/中文说明明确候选与有限无外部流收益，不预写PASS。

runner复核：target-browser已同锁排他且OUT原子新建，不覆盖旧生命周期文件；final-runner固定单次pytest tests，日志/temp新路径守卫、源/根payload/helpers前后SHA、历史保留比对。保留manifest读取时尚未生成，root计划纳入CONT46全目录及CONT47 round1–3；最终读回须核其真实完整性。target-browser用于单独定向，最终browser由validate-release在父runner锁下执行，勿把两个需取同锁的runner相互嵌套。

外部temp helper仅重路由TempPathFactory.mktemp，保留原numbered与basename稳定绑定，两mount目录必须不存在，retention all、不改收集或选择；仍需最终collection与JUnit精确一致验证，不能靠helper声明代替。

package harness保持原15命名案例及新增ACCOUNT/MONTH_HISTORY至少17例，原始浏览器download与独立AUTHENTICATED_EXPORT_RESPONSE摘要绑定，提取包逐文件SHA及源码隔离import。复用原venv锁定依赖，明确fresh_dependencies_installed=false、backup_restore_tested=false，不冒充全新安装或独立恢复。实际升级恢复须由对应测试/证据另行覆盖。所有结果仍以冻结后真实执行为准。
