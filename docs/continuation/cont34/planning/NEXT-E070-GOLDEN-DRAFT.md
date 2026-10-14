# E070 / R45 独立黄金场景草案：早期研究样本不足后补充日期

状态：仅静态设计；未执行导入、任务、worker 或测试。以下结果均为基于当前源码的待验证预期，不是已运行证据，更不是实际市场或策略失败。本轮不修改源码、测试或发布包文件。

## 选定场景与理由

选择现有 `apps/api/research_batches.py::execute_batch` 的真实输入条件失败：

```python
prefix_count = int(len(dates) * manifest['selection_fraction'])
if prefix_count < max(3, manifest['baseline_config']['lookback'] + 2) or prefix_count >= len(dates):
    raise ValueError('RESEARCH_SAMPLE_INSUFFICIENT: 早期搜索区间样本不足')
```

这是执行器本身可由合法小输入触发的工程前置条件失败，不需要 monkeypatch `quant.simulate`、改时钟、制造坏文件或假装供应商失败。补充**有效独立日期**使同一冻结规则满足，是直接相关的新证据。增加相同日期的更多证券、改标题、换数据集 ID 或重复同字节都不能满足。

重要区别：该检查发生在 baseline 仿真之前，故不会形成 `candidates[].status=FAILED` 的批次报告。不能沿用已有 `test_individual_failure_is_recorded_with_all_other_candidates` 的故障注入并称为本场景实测；该测试靠替换 `quant.simulate` 制造错误，本场景不需要。失败实体必须支持“批次执行前失败、没有报告”的任务证据适配。

## 固定夹具和字段

全部数据标记 `synthetic=true`、来源 `synthetic-e070-sample-golden`、许可 `SELF-AUTHORED`。一个证券 `SH.600000`，每行 OHLC 都是字符串 `10.00`，volume 为整数 `1000000`，available_at 为对应日期 `T16:00:00+08:00`；其他 DailyBar 字段使用登记默认值，不带外部真实数据声明。

旧 D1 的五个日期：`2025-03-03`、`2025-03-04`、`2025-03-05`、`2025-03-06`、`2025-03-07`。新 D2 保留这五行请求中的经济与时点业务字段不变，追加 `2025-03-10`、`2025-03-11` 两行相同格式。使用 `POST /datasets/import` 分别创建两个不可变版本，不覆盖 D1 的 parquet、元数据或原 SHA。分别记录内容身份摘要、Parquet 文件 SHA 与 manifest SHA，不能预先编造或假定三者相同。未显式提供 ingested_at 时，canonical_rows 会填本次实际接收时间，两次导入的标准化旧行因而可以不同；经济/时点业务字段按固定字段投影比较，自动 ingested_at 单列为导入审计差异，不断言完整标准化行或文件字节相同。

D1/D2 固定绑定同一个合成参考版本 R：覆盖 2025-03-03 至 2025-03-11 九个自然日，SH/SZ 两个交易所各九条 calendar 共 **18 行**，3 月 8/9 日休市，其余七日开放。R 的 provenance=synthetic_fixture、synthetic=true；SH.600000 的 listed_at、name_history、status_history 覆盖全区间，状态与行情一致，calendar/name/status 的 available_at 不晚于相应行情 available_at。两次导入都显式携带同一 reference_version_id。参考数据不是当前 batch 的必填参数，此处是黄金输入明确选择，不能声称缺参考会由现有 batch 自动拒绝。R 的合成日历不是交易所真实认证；bind_rows 仅检查各自行情首末日期跨度内的开放日。

黄金使用全新隔离 runtime，并经原 research_access.read_bounds 入口证明 3 月 3–11 日不存在重叠的永久 walkforward_registrations 保护登记。不能以 manifest.protected_holdout=false 代替该核对；证据适配器必须走原数据读取/资格门禁，不得直接扫描 Parquet 绕过。

旧实验 E1：

```json
{"name":"合成样本条件基线-v1","dataset_id":"<D1实际ID>","strategy":"cash","initial_cash":"10000.00","lookback":2,"holding_days":5,"train_ratio":0.6,"commission_rate":"0.0003","minimum_commission":"5.00","stamp_tax":"0.0005","slippage_bps":"5","stop_loss":"0.08"}
```

候选批次 B1：

```json
{"name":"早期样本不足-v1","experiment_id":"<E1实际ID>","component":"exit","holding_days":[3,5],"stop_losses":["0.05"],"max_candidates":2}
```

`BatchInput` 将持有期/止损排序规范化，组合通过 itertools.product 生成：`candidate_01={holding_days:3,stop_loss:"0.05"}`、`candidate_02={holding_days:5,stop_loss:"0.05"}`。它们属于相同退出规则候选族，只有这两个白名单参数可变。`strategy=cash` 特意使后续经济结果可手工解释；它不是在验证退出规则效果，现金路径没有买卖，因此也没有理由追逐收益。

新 E2/B2 只替换 dataset_id、相应引用和版本名称，全部策略参数、候选集合、费用、选择比例、代码/依赖环境保持一致。新提案应归入与 B1 相同的规范方法族，不因 E2/B2 的新 ID 而脱离相关失败。

## 旧失败如何由已有链生成

1. `data.DatasetImport` 允许至少一行合法 DailyBar；`quant.create_experiment` 冻结数据、配置和环境；`research_batches.create_batch` 检查环境、数据 SHA 与行数上限，但**不提前验证早期日期样本数**，因此五日输入可进入 DRAFT。
2. B1 `manifest.selection_fraction=0.6`；`baseline_config.lookback=2`；五个唯一日期给出 `int(5*0.6)=3`。最低需要 `max(3,2+2)=4`，故 `3<4`。
3. 调用真实 `/research-batches/{B1}/runs` 预留两个候选尝试并排队；worker `services/worker/main.py` 调用 `execute_batch`，由上述已有分支抛出 ValueError。
4. worker 当前错误协议为 `type(exc).__name__ + ': ' + str(exc)[:1000]`，故本场景期望 `jobs.error` 为 `ValueError: RESEARCH_SAMPLE_INSUFFICIENT: 早期搜索区间样本不足`。这不是当前独立 JSON `error.code` 字段；知识适配器不能假定已存在结构化错误码。
5. API `jobs.complete` 在有效租约内收到 error 后置 `jobs.status=FAILED`、`result=NULL`，追加失败事件。不会调用 `publish_batch`；`research_batches.result` 仍为空，`get_report` 返回 `RESEARCH_REPORT_NOT_READY`。
6. `research_batches` 行自身可能仍保留 `status=QUEUED`，因为当前错误完成只更新 jobs；`_decode` 在无 result 时用 job 状态覆盖公开状态为 FAILED。黄金断言须分别核对原始状态和 API 投影，不能预期后台已经写了不存在的失败报告。

失败记录建议固定：`failure_kind=DATA_REQUIREMENT_UNMET`、`reason_code=RESEARCH_SAMPLE_INSUFFICIENT`、`execution_status=FAILED`、`research_conclusion=INCONCLUSIVE`、`stage=PRE_BASELINE_SAMPLE_CHECK`；证据引用 job ID/attempt/fence、B1 manifest/hash、E1、D1 manifest/hash及可复算日期集合。`actual_candidate_attempts` 不从失败字符串推断为已结算 0，见预算表。

## 新证据为何相关，哪些不算

D2 有七个唯一日期，`int(7*0.6)=4`，满足 `4>=4` 且 `4<7`。新 evidence delta 必须保存 D1→D2 经济/时点业务字段保留验证（接收时间差异独立记录）、增加的两日、唯一日期数 5→7、相同选择比例和 lookback、前置条件 3<4→4>=4，以及对应真实 SHA。只改配置把 lookback 调低或 train_ratio 调高不属于“补充数据”；这会改变研究设计，应另立提案并说明差异，不能作为本 golden 的通过路径。

旧数据集没有生成 excluded tail 报告；本黄金经隔离 runtime 与 read_bounds 的永久登记核对确认输入不是受保护 holdout，不能仅凭 batch 的 false 声明得到此结论。新 B2 固定规则将早期区间设为 `2025-03-03` 至 `2025-03-06`（4 日），尾段为 `2025-03-07` 至 `2025-03-11`（3 日）。旧规则假定的第 4 日如今进入早期区间，这是增加日期后固定比例自然变化，必须公开，不应隐藏为“完全同区间比较”。当前 load_rows 在切 early prefix 前读取完整快照，所以只能说尾段未参与候选仿真，不能说从未读取尾段数据。本场景未基于尾部收益调参，没有最终测试优化；若输入实际带受保护 holdout，不能套用此场景允许它进入开发区间。

审核决定只允许 B2 这一新版本的一次限定评价。结果预期为工程完成，`research_conclusion` 仍严格 INCONCLUSIVE；不允许把失败原因解除写为策略 PASS。现金基线和两个现金候选都没有订单/成交，初始现金和 NAV 为 `10000.00`、收益与费用为零，这是业务恒等式而不是投资效果。具体现有 metrics 字符串精度应在实现前与 `quant.simulate` 输出契约对照，不能用未执行的格式猜测作 golden。

## 预算账本：现有行为与拟新增门禁分别核算

这套 batch budget 的单位是**候选尝试次数**，不是人民币。baseline 仿真另在结果中记录 `baseline_attempts=1`。不调用模型、不调用供应商；不能把本地 CPU 成本说成已计费 0 元。

| 检查点 | B1 现有候选预算 | B2 预算／新增任务预期 |
|---|---|---|
| B1 创建 | limit=2,reserved=0,actual=NULL,status=UNRESERVED | 不存在 |
| B1 runs 被接受 | limit=2,reserved=2,actual=NULL,status=RESERVED | 不存在 |
| B1 样本失败完成 | **仍 reserved=2,actual=NULL,status=RESERVED**；当前 jobs.complete 无 batch 失败结算 hook | 不存在；无批次结果 |
| 相同证据再次提案被新门禁拒绝 | B1 所有字段原样保留 | 无新 job、无新增预留；若草案创建了 B2，其预算必须仍 UNRESERVED/0，不能先扣后退 |
| D2 审核通过但未 runs | B1 原记录不释放、不改 actual | B2 limit=2,reserved=0,actual=NULL,status=UNRESERVED |
| B2 明确运行 | B1 不变 | B2 reserved=2，且只有一个新 job |
| B2 正常发布 | B1 不变 | B2 actual=2,status=SETTLED；当前实现 **reserved仍为2**，不要断言归零；报告 baseline_attempts=1,external_calls=0 |

合计两个 batch 的 `reserved_attempts` 字段为 4，并不代表仍有四项活跃费用占用；必须结合各行 RESERVED/SETTLED 状态展示。旧 B1 actual NULL 不可用 SQL COALESCE 或 UI 统计自动变成 0。静态代码路径显示该特定失败在 baseline/候选仿真前触发，但当前持久完成协议不提供结构化、受核验的执行计数，所以不能顺便改历史账本声称已结算。

最小再评价链可以保留 B1 两次预留，不释放未知状态，并为明确新 B2 展示额外两次上限。若引入家族总尝试上限，黄金应预登记**至少 4**、旧 B1 保守占 2，新 B2 再占 2；不得因换新 ID 把旧额度抹掉。现有 `research_batches` 尚无跨 batch 家族预算，上述家族上限属于待实现契约，不能写成已有功能。

## 需要的最小适配与不能假装已有的能力

合适的真实条件失败已经存在，不需新增故障分支。缺口是证据和再评门禁：

- 新失败适配器从固定研究批次终态读取任务、清单和数据，通过已核验输入独立复算日期条件；只对白名单原因提取结构化字段。普通 worker 的任意 error 文本不能自行获得 SYSTEM_VERIFIED 身份。
- 没有完整批次报告的失败也要有可读不可变记录；需绑定 actual=NULL 的预算快照。最小实现不增加自动预算释放，旧失败结算可另做经独立验证的工作包。
- 新提案规范族匹配应忽略名称/ID变化，保留固定 strategy、component、candidate grid、成本和协议条件；数据 SHA 是差异轴，不应让换数据 ID 完全逃出相关失败检索。
- 把新证据批准与新 job/预算消费绑定，直接旧 runs 路由也必须执行；同决定并发最多一个 job。新批准不代替 STOP、健康时钟、租约、现有预算和数据资格门禁。
- API 成功结束无新研究事实时不能直接关闭旧 FailureRecord。追加“该失败条件在新版本解除”的链接，新结果保留 INCONCLUSIVE。

## 待实施独立断言

先独立手算 5×0.6→3<4 和 7×0.6→4≥4，固定数据与候选后才实现门禁。实际验收应走真实 worker 完成链，保留原请求、job/error、预算和数据/manifest 摘要；在单执行环境启动清理自己进程，不能降低 `/proc` 归属门禁。

必须区分：合法导入反例分别覆盖：仅改 name 通常复用原内容身份 ID；改 source 标签可形成另一合法数据集 ID，但同一经济行及日期数仍不足，新门禁应拒绝再花预算。不得手改 DB/摘要伪造“同字节换 ID”的合法 API 路径；相同日期重复也不补足样本；增加两日且旧经济/时点字段及参考版本不变才能相关；审核后换一字节数据或修改候选/费用拒绝；B2 成功后仍为 INCONCLUSIVE；旧 B1 无报告与未结算预算不消失；应答丢失和并发重放不新增预留；权限错误不形成批准；受保护测试证据不能转作下一轮开发数据。

本设计只证明“数据前提不足→相关样本补足→新的受控软件评价”可闭环。它不覆盖真实论文不可复现、真实成本吞噬收益、极端市场失效或供应商接口问题，也不宣称当前已实现 E070/R45。新批次设计可现在零外部收费实施，真实策略与外部数据结论仍需另行证据。

## 独立复核合入说明

已按 `NEXT-E070-GOLDEN-REVIEW.md` 的静态意见收紧 R18 日历、自动接收时间口径、永久保护登记和合法 source 标签反例。审查原文保留，不被本修订覆盖。若家族额度低于四次，应拒绝新增尝试，owner 批准不能自动增额；永久登记重叠或已经暴露的最终测试数据不能通过改日期、删登记或插入访问许可伪装为独立新证据。本次仍仅设计，未运行。
