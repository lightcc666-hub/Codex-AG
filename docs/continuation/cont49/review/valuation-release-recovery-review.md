# CONT49 估值、迁移与恢复独审准备

只读产品，独占新增 `tests/test_cont49_release_recovery.py`；仅AST语法检查通过，没有运行任何测试、子进程或服务。以下是待root统一实际执行的验收设计，不是PASS。

## 估值源码观察

`ledger_account_valuation.derive_period_report` 从完整独立核验的账本包读取前缀，再推导现金、数量、未交付权益、现金应收与负债；不接受上传余额/NAV。INITIAL/SESSION_END强制上海15:00，估值及available_at不得晚于点时，session末使用截至该会话完整事件前缀且拒未来业务事件。新增类型检查覆盖点字段与mark字符串，资源通过point×events和mark总数界限控制。标记源真实性/市场资格UNKNOWN，SESSION级事件不冒充真实盘中顺序。

新发现的跨模块问题已即时反馈：derive以valuation_time实际滞后判stale，即便标签DECLARED_CURRENT；policy初稿只以status=STALE触发预登记限制，可能用旧价格+CURRENT标签对已登记前缀事后近似。需policy采用与derive一致的时间判定并添加反例，不能以标签自证当前。cost作者已收到且正在修，尚未由本独审读回修正后实际证据。

## 迁移/恢复测试范围

新文件包含7个展开case：

- v2/v3分别正式注册升级到v4，逐表保留原所有行，再执行迁移验证幂等；不是只比较现金。
- v2/v3分别在v4 DDL后注入异常，验证version、全sqlite_master及每张旧表完整回滚。
- 真实一致性备份到新目录，保留已入金/两版报告政策（包括未被报告引用的政策）/命令/STOP；新目录允许原请求历史回放，STOP下拒新流，验证完整lifecycle历史。
- before_commit/after_commit两种真实子进程os._exit边界，先核现金与source/event原子持久数量，再以原业务key重试只生效一次；独立子进程持久STOP后重建app，原回执仍可读、新流被拒。Windows不由POSIX测试证明。

需root/cost共同关闭的恢复完整性问题：仅遍历load_report不能验证未被任何报告引用的全部政策/政策commands。仅在报告包嵌入所选政策也不等于全政策版本历史。正式恢复facts应核完整政策链/来源命令覆盖，flat history需保留所有政策并检测删掉中间/未引用政策。该补充不应以UI只显示当前政策替代。

当前不能声明v4迁移/恢复、正式报告、最终适用全集通过；必须等待实际定向及后续最终验收证据。旧现金流39和纯数学21通过保留原范围，不借用于尚未执行的新组件。

## Stage3 原实际结果与修正审查

已独立解析 `evidence/period-stage3-attempt-1/result.json/result.xml/pytest.log`：106 testcase，105通过/1失败，无权以部分通过替代本轮FAIL；7个本独审迁移/恢复cases均通过。唯一失败为canonical文本尾空格被Input的str_strip_whitespace归一化后接受，预期409实际200。原日志/源码摘要保留。当前已在VerifyInput覆写str_strip_whitespace=False，须新实际结果验证，不能借旧105通过关闭。

当前policy源码已增每report所带policy与完整policy_map精确一致，登记head必须存在于顶层ledger，政策登记head位置不回退；恢复facts调用validate_policy_history，覆盖无report引用的政策与对应命令摘要。校验的是本地事件序及前缀，不证明真实世界登记时间或市场资格。CURRENT标签但实际旧价边界已由作者修正；报告共享顶层ledger的前缀及协议一致性正在补充。

独审仅在自有test文件新增3个实际反例定义：保留report却删其policy及commands；把第二policy登记head改成较早但单独合法的前缀并重新摘要/command；在隔离DB中破坏无报告引用的policy回执摘要并恢复原trigger，然后mode=ro验证须拒且无写入。反例分别断言精确POLICY_COVERAGE/HISTORY_ORDER/COMMAND_INTEGRITY，不依赖偶然外层hash错配。

新反例已冻结交root统一排程，未由独审执行。当前对原stage3摘要重算，仅report实现、作者report测试及本独审新增反例文件发生后续变化；其余记录文件匹配。原7通过不覆盖新增3反例，也不替代修正后集合。此时仍不能标最终阶段PASS。
