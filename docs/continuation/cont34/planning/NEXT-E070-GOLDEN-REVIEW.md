# E070 黄金草案独立静态复核

日期：2026-10-14 UTC。复核人：cost_settlement 子 Agent。输入：`NEXT-E070-CONTRACT-DRAFT.md`、`NEXT-E070-GOLDEN-DRAFT.md` 与当前 `research_batches.py`、`quant.py`、`data.py`、`reference_data.py`、`research_access.py`、`jobs.py`、`services/worker/main.py`。性质：**设计复核，未运行**。没有创建应用、导入数据、调用 worker、运行测试或修改源码；不干扰 root 正在执行的 v34 冻结回归。

## 结论

“五日期失败→七日期 cash 基线与两个退出候选完成”与现有执行路径相符，可作为下一切片的真实软件输入场景。仍需下面三项明确化后再冻结实施输入：**参考数据绑定范围、旧行比较中的接收时间口径、与已有受保护日期登记隔离**。预算表正确保留旧 RESERVED，不应为使新研究通过而结清或删除旧记录。

这不是证明策略失败后改善，也不是执行结果。新 batch 即使成功仍为 INCONCLUSIVE；两个 cash 候选不能支持“退出参数有效”的结论。

## 已核对相符的设计

1. `BatchInput` 接受 `[3,5] × ["0.05"]`，候选为两项；`max_candidates=2` 满足组合限制。`ExperimentInput` 接受 `lookback=2`、`train_ratio=0.6`、cash 与给定十进制费用。未发现至少七日期的额外导入限制。
2. `execute_batch` 按实际加载 rows 的唯一日期计算前缀。五日 `int(5×0.6)=3 < max(3,2+2)=4`，在 baseline 仿真和 candidate 循环前抛出 `RESEARCH_SAMPLE_INSUFFICIENT`。七日得到四日，随后 `quant.simulate` 对非空四日 cash 输入没有另一个“至少五/十日”要求。cash 将 ranked 清空，不生成买卖，持有期 3/5 不会造成交易失败。
3. 此分支是 job FAILED、无 batch report，不是 `candidates[].FAILED`。worker 使用 `type(exc).__name__ + ': ' + str(exc)[:1000]`，`jobs.complete` 对 error 置 FAILED/NULL；`publish_batch` 不被调用。失败适配必须独立复算条件，不能只信任 worker 任意字符串。
4. `run_batch` 预留的是 manifest `max_candidates`，此例恰好等于 2，不是按 baseline+候选共三次扣候选预算。`publish_batch` 仅更新 actual/status，保留 reserved=2；错误完成没有 research_batch 预算结算。草案 B1 RESERVED/actual NULL、B2 SETTLED/actual 2 的表格准确。baseline 执行次数另计，不冒称旧 actual=0。
5. 原 API 已存在 job 的重放直接返回旧 job。新增门禁要保留这一幂等语义；同一个旧 FAILED batch 的 runs 不是启动新研究的正确入口。新一次需要 E2/B2 和一次性决定消费。

## 需要在实施前补进黄金输入的事项

### A. 参考数据不是当前 batch 的强制前提，但草案必须声明选择

`DatasetImport.reference_version_id` 当前可空。`quant.create_experiment` / `research_batches.create_batch` 没有 walkforward/portfolio 那样的强制参考版本校验。因此草案只给 DailyBar 也可能合法发布，不能报告“缺 reference 导致当前必然失败”。与此同时，裸导入只证明格式和导入者声明，无法证明证券历史及交易日完整性；两日增量只能称为**新增有效合成观察日期**。

建议黄金采用一个固定的合成 reference R，覆盖 **2025-03-03 至 2025-03-11 全部九个自然日**，D1、D2 均绑定同一 R，避免 reference 变化成为额外证据轴。`reference_data.ReferenceInput.consistency` 要求沪深 **两个交易所每个自然日** 均有 calendar 行，所以应有 18 行，包含 3 月 8/9 日休市；不能仅列 SH 或七个交易日。证券 SH.600000 的 listed_at、name_history、status_history 覆盖全区间，trade_status 与行一致，calendar/name/status 的 available_at 不晚于各行情的 available_at。synthetic=true 必须与 provenance=synthetic_fixture 对应，不能把周一至周五规则当真实交易所认证。

`bind_rows` 的缺开放日检查按本次 rows 的首末日期扫描，因此 R 覆盖七交易日、D1 只到 3 月 7 日并不会要求 D1 提前含未来 3 月 10/11 日。D2 必须包含自身跨度的全部开放日期。若最终有意不绑定 reference，也需在验收输出保留 `CALENDAR_NOT_VERIFIED/UNIVERSE_NOT_VERIFIED` 类警示，只证明观察样本数，不宣称严格历史主数据门禁通过。

### B. “旧行完全不变”不能直接比较默认标准化行的全部键

`canonical_rows` 在未给 ingested_at 时填每次导入的当前时间，因此分两次导入 D1、D2，五条旧行的标准化 ingested_at 会不同。草案同时要求“旧行原始字段不变”和“标准化行摘要”，需要明确：

- 可以固定两次请求的原始 DailyBar 输入，比较经济/时点业务字段与同一 reference，**把新增接收时间单列为导入审计差异**，不能对整个标准化 dict 直接断言相等。
- 或显式给一致的合成 ingested_at，并始终标为导入者声明而非真实历史接收证据；不要为合成例子伪造实际抓取时间。
- `publish_dataset` 的 content identity 通常排除自动生成 ingested_at，却保留用户显式提交的 ingested_at；Parquet 文件摘要包含实际标准化字段。必须区分内容身份摘要、文件 SHA、manifest SHA，不能预先假设这几个值相同。

同名称以外字段完全一致的重复导入通常返回相同 content-derived dataset ID；所以“同字节换 ID”不是这个 API 天然允许的行为。反例应分别覆盖改 name 仍映射旧 ID、改 source 标签形成另一身份但经济行未新增两种情况。不要为了制造反例直接改 DB 中合法 ID/摘要而称为正常用户路径。

### C. 保护集应通过永久访问登记证明无交叉，不能只看 batch 的 false 字段

草案公开说明新前缀把原第 4 日纳入早期区间，且不声称完全同区间比较，这一点正确。但 `manifest.protected_holdout=False` 只是该 batch 的声明，不证明运行目录中没有别的封存计划。

`load_rows` 会调用 `research_access.read_bounds`，按**跨 dataset/名称的日期重叠**检查永久 `walkforward_registrations`。有重叠且未正式开放的区间，执行会先抛 SEALED_HOLDOUT_ACCESS，根本到不了预期样本失败。应使用全新隔离黄金 runtime，或者先只读证明 3 月 3–11 日无其他受保护登记；不得删除登记、插入 FINAL_ACCESS_RESERVED、扩大 final 访问或改日期绕开同一已知研究问题的保护条件。

对“已暴露”的最终数据，即使旧 API 可能允许读取，也不能据此批准其成为新独立证据。黄金正向链仅使用独立自制输入；反向例单列登记保护集拒绝，而且新的证据差异适配器必须调用原数据访问/资格入口，不直接用 Parquet 文件扫描绕过保护。

## 预算与契约的额外明确点

原 B1 未知候选计数继续占用 2，B2 新运行额外 2；合计 reserved 数字 4 不是实际费用，更不是仍有四个运行中 worker。若实现家族额度，预登记至少四次，旧两次按保守占用处理。若家族额度小于四次，预期结果应是新尝试因预算不足被拒，不能自动增额。不能把“operator 审批一次”解释成增加额度或解除未知外部执行。

契约“失败次数继续累计”目前不是 research_batches 跨 batch 的既有能力。首轮若承诺该门禁，就必须有可查的家族累计账本/上限，而不是在文档中保留这一说法、代码仍只按新 B2 独立两次计数。与此同时，B1 本例是可复算的本地前置失败，不代表任意 OUTCOME_UNKNOWN 训练或翻译都能另开 B2 绕过原占用。

当前 `load_rows` 在提取 early prefix 前读完整快照。故“excluded tail 不参与候选仿真”正确，不能扩大为“从未读取尾段文件或其数据”。新功能也不能以尾段指标筛选参数；本 golden cash 结果一致仅用于验证工程条件变化。

## 后续可执行验收清单（未运行）

先锁定参考版本选择与时间字段口径，然后保留以下独立断言：D1/D2 原文件与来源可读且不可覆盖；D1 确实到达样本错误而非数据/保护集错误；B1 无报告且预算未知保留；同义新身份不准入；D2 唯一日期七、同参考/费用/配置/两个候选；批准消费一次；B2 两候选完成、无交易且 INCONCLUSIVE；B1 不被改为成功；源撤回/摘要变化/保护集/新旧预算不足均保持拒绝。

建议评审结果：**设计有条件可实施，尚无运行证据**。A/B/C 补入冻结夹具后开始下一轮工程，不需要改 CONT34 源码，也不能用此复核升级 E070/R45 的矩阵状态。
