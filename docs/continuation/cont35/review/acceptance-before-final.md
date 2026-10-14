# CONT35 独立验收草案：PENDING

独立审查者 `/root/independent_qa`。当前相关领域65项回归已通过，完整包含23项独立测试；冻结包、前端与构建已读回，最终全集及浏览器尚待读回，不提前标记发布PASS。独立文件已冻结，本审查没有改产品或再运行服务。

## 已核验事实

`round-2/domain-final-actual-failure.json/xml/log`独立check_record PASS；XML65 testcase，0failure/error/skipped，23项独立均包含。当前302源文件SHA256 `005187941113ec6cc47d948dd5e5d5c255c71ec45a0d7ff0a7c91cfbe41fbfb3`与记录一致，机器记录见domain-verification.json。先前实际消费崩溃两窗口由root串行执行，已读回2通过、日志摘要一致；最终仍需全集包含复核。

固定合成5日/7日、相同18条SH/SZ参考日历与cash策略，实际执行器产生3<4的前置样本失败，新增七日得到4的充分前缀。B1实际尝试数NULL、reserved2持续保留；B2另预留2，新报告INCONCLUSIVE，不把现金零交易结果当作策略改善或原论文复现。同步TestClient+实际executor不是实际worker进程；真实用户链以root独立worker/UI证据为准，最终读回待完成。

## 产品与事务复核

- job完成hook在原business事务内保存失败；后续旧runs的admission在预算预留及enqueue前执行，consume在同一事务入队后绑定，异常回滚不留新job/预留/消费。已有同batch job返回原任务，保留幂等语义。
- 旧终态没有FailureRecord仍会在runs发现，不靠用户先打开列表；同族匹配不按名称或dataset ID。grid/费用/协议变化不能冒充新增样本解决旧问题。当前族为受限component/strategy范围，不承诺跨方法语义检索。
- 错误文本仅白名单选择器，样本不足必须依据固定manifest和真实数据重新计算；条件不符或证据损坏为UNVERIFIED，不能自证成功。旧记录、批准历史与消费追加保留；新失败集合或预算变化使旧批准无效。
- 家族限额32，累计旧reserved含UNKNOWN与既往消费；owner批准不能增额。独立通过并发同批准一次消费、消费后故障整事务回滚、旧未知预算保留、新失败集合变化CAS。
- 永久holdout跨dataset日期重叠仍拒绝，包含已经FINAL_ACCESS_RESERVED/EXPOSED情形；不利用旧loader可读性作为新独立证据。DATA_READ按数据及摘要去重，轮询不膨胀；拒绝准入时对应审计同事务回滚。
- 审批路由在通用researcher权限前明确owner-only，实际actor取security设置的actor；同owner可提交并审批如实记录，不冒充双人业务复核。worker只能既有围栏完成，无再试自批权限。
- legacy0初装schema与settings marker同事务；有marker即严格验证，即使三张审计表全丢也不能补空历史。非0版本仅validate。business3→4先核minute/clock和登记batch/job来源结构，再追加新审计表；缺来源预算结构拒绝，版本不前移。该校验明确不是business全业务事实认证，不能写作全库结构穷尽验证。

## 发布元数据语义

RELEASE.version/README/版本说明指向0.35及CONT35，source_inventory指向本次冻结清单。verification_status=SEE_FINAL_ACCEPTANCE_EVIDENCE并说明非提前通过，最终backend路径明确要求一次完整冻结后运行，不能用失败全集与定向结果并集替代。requirements计数注明为验收前基线，最终状态更新在包外审计/检查点，避免验证后再次改包内字节。

## E070 / R45 状态判断

现有可操作子流程已超出仅保存错误日志：服务器可核验结构化失败原因/固定版本/预算事实；新同族研究自动检索；无新增相关证据拒绝预算；有新增样本时owner明确批准一次新版本，再通过原runs消费；旧失败与新结果并存。因此，**最终工程证据通过后，支持E070由not_implemented调整为partial**，只增加“本地退出网格样本不足→新增有效合成观察日期→明确受限再评价”implemented_scope。

**R45保持partial**。E070其余失败类别、适用条件的通用修订/纠正实体、不同模型与翻译/来源入口、广义相似方法检索未完成，不能宣称全条闭合。若只更新这一状态，矩阵应为17 implemented/185 partial/27 not_implemented/5 blocked；其它条目数量不变。当前草案不代替root正式证据对应状态变更。

## 风险与保留边界

当前没有另行确认且未关闭的本切片实质产品阻断；最终验收仍PENDING。初轮actor取错字段、legacy全丢重建风险已修复并有反例；中途SQL引号失败、接口返回契约适配及不完整手填错误夹具均保留原日志，最后场景已使用真实执行器异常并通过统一65项回归。

23项独立测试不等同20组预注册风险所有组合穷尽。真实worker/浏览器闭环、两实际崩溃窗口、最终单次后端、包迁移及payload/metadata一致性须对应同一冻结版本，不能仅凭局部数目判断体验。Windows、真实收费/供应商、实际研究收益与前向观察没有本轮证据；外部调用和实盘保持禁用。

## 冻结包与前端分项读回（整体仍PENDING）

已核 `round-4/final-package`、`final-frontend`、`final-build` 三份记录的302源文件、依赖锁、声明输入与日志摘要：均匹配当前冻结版本且exit0。包演练4.666秒，业务schema3→4/catalog2，实际备份恢复、candidate HTTP、worker启动停止和既有managed索引恢复通过。仅隔离合成安装，不是部署用户环境。

实际ZIP为1,190,495字节，SHA256 `7420aef5a45f8f3c5f41637ce12b986c8c1488fcde21878538eedc9cd42f4756`；193个payload逐一与manifest及当前工作区字节一致。inspection的trusted=false保留，内容一致性检查不冒充外部签名信任。源保留范围为业务主库字节、DB/资产逻辑事实与单独凭据断言，新增备份目录；不声称所有源物理文件均不变。机器读回见 `partial-final-evidence-verification.json`。最后单次完整后端与全量浏览器仍待实际完成并独立核验。

## 首次全集失败与重新冻结门禁

首次 `round-4/final-backend.json/xml/log` 为exit1：2205项中2204通过、1失败、0error/skip，XML suite858.581秒，wrapper860.053秒。唯一失败为 `ReleaseOwnershipTests.test_success_checks_all_browser_scripts_and_redacts_token` 的显式浏览器清单漏列CONT35，而实际 `validate-release.py` 已在CONT34前调用CONT35并共32项。独立读回原failure及修改后代码，增加这一项保持完整顺序、生命周期start/diagnose/stop/diagnose、清理及token脱敏断言，属于过时测试清单修正，不是移除门禁。

原005187冻结记录与旧包保留为历史；修改测试改变源码摘要，必须重新冻结RELEASE输入和包，重新完整浏览器、包演练及一次完整后端。不得将2204通过与单项重验合并宣称最终全集通过。本审查没有运行测试，也没有修改产品/测试源码。

## 首次整套浏览器的组合夹具身份冲突

独立读回 `round-4/final-browser.log`：29个前序脚本PASS后，CONT35参考数据导入409 INSTRUMENT_IDENTITY_CONFLICT，finally停止成功。前序reference脚本将demo的SH.600000通过 `ins_`+代码点替换下划线登记为 `ins_SH_600000`；CONT35原先使用另一个永久ID却指向相同交易所/代码，正确触发身份冲突约束。把CONT35夹具ID改为既有 `ins_SH_600000` 符合不可变永久映射，不是放宽产品门禁；原数据/策略/审批断言仍需整套复验。fresh单脚本成功未覆盖此组合状态。旧失败记录保留，源码及元数据重新冻结后重建包并重新完整浏览器、包演练及一次完整后端，整体继续PENDING。
