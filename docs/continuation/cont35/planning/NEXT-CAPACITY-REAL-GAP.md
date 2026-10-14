# document_parse 容量故障：真实增量核查

日期：2026-10-14 UTC。状态：只读源码与已有测试调查；未运行新测试、未启动服务、未改源码或测试，不引用当前尚在运行的完整回归为通过证据。输入包括 `cont35/NEXT-SLICE.md`、CONT32 检查点实现/测试、当前文档 UI 与 worker。

## 结论

原建议“失败后看到已存前缀，解除容量限制后核验原版本并明确 resume 补齐缺页”的主要产品流程**已经由 CONT32 实现**。不能再把它描述成当前缺少可操作恢复，更不能仅增加一次 SQLITE_FULL 演练就称为新完成了一套恢复功能。

目前可确认的小范围产品缺口是**容量错误通过 worker 传输后缺少可定位的结构化故障上下文**，以及没有容量问题特定的核对状态/下一步说明。另有实际容量边界验证不足，这是验证缺口，不等同不存在继续流程。建议下一主切片优先 E070/R45 的追加归因修订与有证据的纠正旧归因；容量定位改善可另设有界缺陷修复，不重造检查点、resume 或通用存储框架。

## 已有完整链，不应重复实施

| 位置 | 已有行为 | 精确边界 |
|---|---|---|
| `document_checkpoints._storage_error` | SQLITE_FULL 或错误文本含 full 转 `DOCUMENT_CHECKPOINT_STORAGE_FULL`、HTTP 507；其他 SQLite/OSError 转 503 | 已有中文“检查点未可靠提交”说明，不是没有容量错误码；OSError 的 ENOSPC 当前未单独分类 |
| `write_checkpoint` | 校验租约、固定任务/来源绑定、连续前缀、同键内容一致性；catalog 插入与相关业务事件失败时回滚路径已有实现 | catalog/business 独立事务，不声称跨库物理原子；源码注明崩溃可出现catalog已提交而business事件缺失，但检查点仍可查 |
| `document_jobs._parse_incremental` | PDF 按页 checkpoint，已存页不再抽取；text 已存段校验复用；错误抛出后不继续提交其余段 | 并非每次失败必须整篇重做；不存在“需要新建另一套增量解析”的缺口 |
| `services/worker/document_checkpoints.py` | API-only lease/fence 检查点传输，不盲目重试含糊请求 | worker 不直写资料库；API响应丢失后通过下一明确尝试重新读取持久状态 |
| `inspect_checkpoints` 与 GET `/jobs/{id}/document-checkpoints` | 已存 unit 数、键列表、stored_bytes、固定binding、是否可继续；翻译intent-only明确UNKNOWN | 返回状态不等于证明磁盘已恢复容量，当前可读前缀与可写能力要区分 |
| `jobs.resume_document` | owner入口，attempt/fence CAS、健康时钟、校验原任务与来源、历史尝试上限、事件保存旧错误；同job排队、fence递增 | 不清预算、不重置attempt；显式继续可清该任务已取消标记，不能误写成“取消标记永不变化” |
| `DocumentCheckpoints.tsx` 与 `Documents.tsx` | 已有“文档检查点与恢复”卡、保存单元数、详情、原因输入、明确继续按钮与错误展示；翻译未知禁止重发 | 不是没有UI入口；权限最终由API执行。UI将任务清单/意图也算单元，已有说明，不等于全是已解析页 |

CONT32 已有 `test_cont32_worker.py::test_real_worker_writes_api_checkpoints_and_publishes_without_resetting_safety` 的 retained-prefix 参数场景，预存段、使旧任务失败、owner resume 后由实际 worker 继续，核对预算、STOP、原来源及单份结果。此次只是读取测试定义和历史文件，不声称重新运行。

## 实际缺口一：错误定位信息在传输中丢失

`services/worker/main.py::post` 直接 `resp.raise_for_status()`。内层执行异常捕获只将 `type(exc).__name__ + ': ' + str(exc)[:1000]` 写入 body.error。对检查点 API 的 HTTPStatusError，这保留HTTP状态和URL，但没有显式读取响应 JSON 的 `error.code/message`，也没有把正在保存的 `unit_key` 绑定到失败结果。

因此 API 原本知道 `DOCUMENT_CHECKPOINT_STORAGE_FULL`，最终用户看到的 `job.error` 通常是通用HTTP错误。`Documents.tsx` 原样显示该错误，`DocumentCheckpoints.tsx` 可展示已存前缀，却不能可靠告诉用户“本次尝试在哪个页/段的提交失败、已持久哪些单元、下一步应核对什么”。不能把最后已存单元之后的一个序号猜作实际失败点；失败也可能发生在read初始化manifest或最终结果发布。

若做有界改善，应仅冻结一个安全错误契约：阶段（checkpoint read/write 或最终发布）、目标逻辑库/单元键、API错误码、是否确认提交、当前已验证前缀摘要、重查入口。不得把任意HTTP正文、受限原文或凭据直接写入错误日志。UNKNOWN提交结果应先读回确认，不能暗示失败必然未提交。历史错误应通过事件/新字段追加保留，不能覆盖原失败证据。

## 实际缺口二：容量分类与核对边界尚不明确

现有 `_storage_error` 对 OSError 没有按 errno.ENOSPC 明确分类；全局 SQLite OperationalError handler 仅返回 `STORAGE_UNAVAILABLE`。因此容量、只读、锁冲突和其他I/O失败在部分路径被混为存储不可用。现有 resume 只验证可读、来源、租约与尝试条件，并不探测目标路径能否完成后续写入。

不能因此推论必须新增“可写探测才准继续”的产品门禁。一次小写成功既不能保证整份结果有空间，也不能证明磁盘硬件健康；如果贸然探测还可能在满盘时制造额外写入失败。是否新增探测应先冻结用户行为和资源范围，避免把单次容量失败扩为通用存储修复系统。最小修复可只完善准确分类、明确手工补足容量后的既有继续步骤和失败次数提醒。

如果 business.sqlite 所在盘同样满，worker 的错误完成提交也可能失败；不能保证一定持久化 FAILED。当前外层HTTP失败会退出/后续租约恢复，任务可能暂时仍RUNNING。全盘场景不能用“仅catalog写满但business仍可写”的成功链代替；本次建议不得扩大为整盘耗尽已经可恢复。

## 验证缺口与重复测试的区别

`test_cont32_checkpoints.py::test_sqlite_full_before_catalog_commit_rolls_back_unit` 与独立对应用例，通过替换 `jobs.event` 抛 `sqlite3.OperationalError('database or disk is full')`，已经验证507、检查点/事件回滚。`test_cont32_independent.py` 也有 ENOSPC 回调注入。它们证明程序错误路径，不证明实际 SQLite 写入因容量限制失败。

可有价值地补一个隔离副本的真实 SQLITE_FULL 集成场景，但要明确它是加强既有能力证据：容量限制必须真正作用于 API 执行写入所使用的连接，不能只在测试的另一条 SQLite 连接设 PRAGMA 后假定服务连接受限。不得填满共享磁盘。应先查明并证明试验限制机制，再将该机制与生产控制分开，不能为了造故障给产品加入任意PRAGMA接口。

验收增量应围绕新错误上下文是否从API穿过worker到UI、旧前缀和原文保持、失败无伪成功、手工恢复后原resume复用，以及错误完结本身写不下时的诚实状态。若没有产品改动，只新增一次实际容量演练，应按验证加固记录，不包装成独立新恢复功能或升级E052整条。

## 优先级建议

1. **先做 E070 追加归因修订。** CONT35 已有不可变失败与保守再评价链，但没有更正错误归因的追加实体与明确影响判断。建立 previous_revision/hash、理由、证据、当前修订head及既有批准失效契约，会增加现在没有的业务能力；旧失败与预算不删除，人工声明不自动升级为SYSTEM_VERIFIED，也不自动解锁未知失败。
2. **容量作为小范围后续缺陷修复。** 确认用户能看到准确阶段/单元/错误类别，随后用隔离SQLite真实容量失败补证据；复用CONT32已有前缀、权限、CAS与resume，不重复实现。
3. Windows、实际供应商/网关、真实数据与策略前向观察继续按外部输入分别推进，不由Linux本地容量或修订用例替代。

本文不修改原 `NEXT-SLICE.md` 或需求矩阵，供root据真实增量调整后续排序。所有拟增字段、修订流程、实际容量实验均未实施、未运行；不升级 E052/E070/R45 状态。
