# CONT49 纯期间收益算术独审

范围：只读 `apps/api/ledger_period_returns.py`、`tests/test_cont49_period_returns.py`，对照 `planning/financial-semantics.md`。未执行测试、改产品、接入账本或HTTP。该组件始终 `UNTRUSTED_CALCULATION_INPUT`，accounting_verified/strict_drawdown_input_eligible/promotion_approved/current_authority_restored 均 false，market_qualification UNKNOWN。EXACT 只表示输入声明下的算术，不能直接发布正式报告或用作风险资格。

## 实质发现与修正复核

初版 render 用 Decimal context.prec=60，再 quantize 12 位；有理数允许65536 bit，二者范围不一致。可构造初始1分、连续三个会话每次 FLOW_PRE 达10**20分，再同点出金10**20−1到1分、SESSION_END=1。所有标量合法、NAV正、流守恒，累计单位净值10**60仅约200 bit，却超出固定展示精度，发生未定义的 Decimal InvalidOperation。已及时向 root 报告，不以初轮20通过掩盖边界缺陷；独审没有运行该反例。

root 已改为整数 divmod、余数双倍比较的精确12位 HALF_UP，负数按绝对值舍入后附符号，零不输出负零；比值运算继续用原 Fraction，不累计显示舍入。rational 上限改4096 bit，可将十进制展示长度限制在约1234位，避免Python整数字符串默认4300位上限。已加入完整 checkpoint 10**60 边界回归，不是仅直接调用格式化器。静态确认该修正关闭已指出异常机制；修正后实际定向结果已独立读回，见下节；初轮证据不覆盖当前修正。

## 会话与资金流检查

- sessions 严格升序唯一、起点必须属于日历；SESSION_END 列表须逐项等于声明区间，漏日不会填平收益。非基准checkpoint所在会话必须有end，结束点后不得追加同会话事实。
- 当前 INITIAL 位于已关闭的 baseline_session，后续 checkpoint 只能在之后会话。这是当前二层输入约定，应由后续 derive 保持一致，不应误称支持基准当日任意时间后的流。
- FLOW_PRE/POST 相邻、同业务时间、同mark摘要/估值status、非现金投影不变、sequence前进，现金与NAV增量等于F。同会话多笔流不净额化，POST资本变化不进入收益因子。
- 任一NAV≤0、缺价/缺会话使整链UNAVAILABLE且收益/单位净值/回撤为null，不跳过破产点或重建基准；此全链降级比仅局部周期降级保守，未虚报精确结果。
- 以未舍入有理数复利，跨月单位净值峰值不重置；回撤只采INITIAL和SESSION_END，未冒充流点盘中MDD。周期覆盖明确 OBSERVED_DECLARED_SESSIONS_NOT_FULL_PERIOD_CERTIFICATION。
- 股息应收与现金转换、负债结算使用 V=C+qP+A−L，不重复扣冻结或把参考成本当现金；bool金额拒绝。单行/累计持仓数、会话数、checkpoint数、整数及rational位长已有显式限额。

此静态核对未发现第二个明确会话或流算术阻断。

## 必须保留的后续限制

本层不证明事件前缀完整、FLOW_PRE/POST之间只多真实外部流事件、未知流或用户 CURRENT 标签真实可信，也不核价格 available_at/年龄。CASH之外IN_KIND明确拒绝，G4尚非本组件完成能力；模式/币种/日历hash/报告政策与真实账本绑定仍待 derive/正式入口。不能因保持UNTRUSTED就省略未来这些验收。

畸形输入类型（例如非字符串calendar项、非映射point或无效容器）可能抛TypeError/KeyError而非统一ValueError；目前纯内部函数接口可记录，接外部输入前须固定严格schema和受控错误。数学输入资源上限不等于未来完整wire≤16MiB；后者需在正式入口及离线完整包另验。

旧 `ledger_monthly_reports.py` 与 `portfolio_evaluation.py` 本次无diff；当前模块没有DB/文件/网络副作用，没有HTTP或迁移接线。新version必须独立，不得重解释历史v1报告或将当前20个纯数学用例当作全系统兼容回归。

## 实际证据状态

已读 `evidence/domain-attempt-1/result.json`：原源/测试摘要固定、exit0、1.316秒、128MiB/120秒预算，实际观察8192B新增；scope PURE_DOMAIN_ONLY_NOT_FINAL_FULL_SUITE。原20通过只覆盖初版。后续 `evidence/domain-attempt-2/result.json/xml/pytest.log` 已实际独立读回：2026-10-16 06:17:50 UTC exit0，21 passed /0 failures /0 errors /0 skipped，1 warning，pytest 0.05秒、外层1.165秒。当前产品SHA `6720f5e02efe485be9ba352a57bbc2ebe8fc43776eb14355bf8a63322ab6c099`、测试SHA `62ee0dd8b8d4cb8e6ab4b0111fc3c3b124c9b93fd1206c1266839a9b0530f674` 均重新计算匹配该收据，包含10**60边界，source_unchanged=true。原attempt1保留；这21通过是修正版单次定向结果，不将原20拼接。本报告不声明CONT49工作包、最终全集、正式资金流报告或真实市场能力完成。
