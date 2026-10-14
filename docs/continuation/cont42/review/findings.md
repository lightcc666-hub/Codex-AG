# CONT42 独立复核日志（未最终验收）

- `independent-attribution-initial`：15 passed。三会话金额桥、毛分红/代扣、到账零增益、1分/成交/资金流/未知反例真实运行。
- 静审发现合法初始权益登记在engine INITIAL checkpoint之后，因此下一会话区间可能含初始日ACTION_RECORD；root已限定首INITIAL区间例外，未放宽经济事件日期。登记必须绑定当时实际股份数量与证券，EX不得冒用另一证券登记。
- `independent-attribution-entitlement`：3 passed /15 deselected，覆盖上述初始登记与100应收股领取、错证券/数量。股数100→100+应收100→实持200；价格10→5→6，首日价格−500与权益500抵消，次日价格200、领取权益0，不重复收益。
- 后续未来日期登记反例通过：2030登记不能授权2024除权。所有日期规范化，只有初始日零资产登记可跨首会话。
- `independent-governance-and-date`：6 passed /1 failed /18 deselected。唯一失败为独立测试误用HTTP detail字段；实际API既有全局error.code且409正确。不是产品失败，原日志保留。
- `independent-governance-envelope-corrected`：1 failed /5 deselected。独立测试误将create返回与GET完整外层元数据当作字节相同；GET新增存储created_at。改为核对不变id/content/content_sha256；不忽略内容或改变历史一致性要求。原日志保留。

独立重建测试禁止sqlite3.connect，观测真实run_walkforward调用；原包能EXACT，内外SHA伪造不能绕过可信摘要，跨源plan引用拒绝。后续新反例即使调用者为篡改报告提供新可信摘要，也须重新训练后报告DIFFERENT而非自证EXACT。此为进程内独立安全反例，不替代root安排的隔离解释器/无原repo目录验收。

所有测试实例当前25项：19归因+6治理。最终全集、真实浏览器和隔离进程尚待root串行验证，不能把子集通过拼接为最终验收。Q19/Q21/Q32仍须保持有界范围；只覆盖walkforward DEVELOPMENT三臂，FINAL/治理历史/准入不重建。真实影子守卫和实盘禁用不变。

`independent-governance-immutable-readback` 实际2 passed /4 deselected（5.90秒pytest），覆盖修正的不可变历史/CAS/禁用保留与新增自签伪造报告反例：真实重训后DIFFERENT，原包EXACT。以上失败是测试契约修正，不登记为产品缺陷；产品权益问题为静审发现并在首次新增反例执行前修复，不能虚构旧版实测失败。

## 第二候选完整后端失败：新增浏览器顺序清单遗漏

实际最终候选2单次完整后端2495 passed /1 failed（979.13秒），唯一 `test_cont17_release_independent.py::ReleaseOwnershipTests::test_success_checks_all_browser_scripts_and_redacts_token`。独立读取真实validate-release.py：新增CONT42脚本处于walkforward-portfolio之后、metrics之前；旧expected列表漏此项，第一次差异索引16。经root明确授权，仅在该既有独立测试expected列表同位置添加一行。没有改完整列表比较、停止清理或token脱敏断言。

`round-2/independent-release-browser-list` 实际该文件4 passed，0.06秒pytest，wrapper1.088秒。该结果不能与2495拼接为2496全通过；第二候选freeze/根元数据/包/完整失败记录必须保留，并按最后源码再做一次完整回归。修正后测试源码已停止写入。

## 第三候选临时分区耗尽

独立终端读取原final-backend XML确认2496实例，2315通过、4失败、177错误、0跳过；全部181失败/错误message明确包含SQLite disk is full或Errno28。原record exit1，source=c55ca90...且日志SHA相符。第一次独立核验工具也曾因sandbox临时挂载No space left on device而exit101，恢复后才完成上述实际读回，未将root报告冒充独立核验。

/tmp独立分区耗尽；root将pytest-114完整目录迁移保留至/workspace/cont42-retained-disk-full-pytest-114并写逐文件/链接摘要清单，没有删除旧证据。最终readback将重新核对全部保留字节和链接，仅输出汇总。新版完整backend在相同source/rootpayload下使用显式TMPDIR及新的/workspace basetemp，前后代码/元数据断言保留；仍必须2496单次全部通过，不能拼接2315与任何重试结果。之前五个成功门禁绑定同一冻结无需重跑。最后只增加两份原始失败log/XML的精确空白例外，总9路径，不允许产品或一般文档例外。
