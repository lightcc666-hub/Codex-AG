# CONT50 WAITING 可达性修复提案（未应用）

状态：REVIEW / RELEASE BLOCKER。仅新增本提案和 `waiting-fix-proposal.patch`；没有修改产品、测试源码、冻结元数据或现有 harness，没有启动测试。candidate-1 正常全集继续运行；其结果只能证明旧冻结身份，不能证明此修复。

## 已确认缺口

当前 `accept_page` 仅在 `processing_attempts >= max_attempts` 时写 WAITING；`control(...,resume)` 又在同一条件下拒绝。因而通过公开API不存在“有剩余额度的 WAITING → RECEIVING”。已有预算耗尽拒绝行为正确，错误是将该拒绝测试当作有限续作已完成。不得删除预算守卫，也不得直接改数据库制造一个可恢复状态来冒充用户旅程。

## 最小方案与替代方案评估

建议增加明确的 owner 主动暂停 `POST /api/v1/data/paged-runs/{run_id}/pause`，复用现有 RunControl、page_controls、admission 锁、传输指纹登记。仅接收中的运行可进入 `WAITING/error_code=PAGE_OPERATOR_PAUSED`。它是人工文件/合成分页用户的本地流程控制，不是供应商限流或网络恢复能力。

独审后补充一个已有明确错误码的真实本地资源等待路径：`raw_parquet.decode_parquet` 捕获实际子进程 `subprocess.TimeoutExpired` 并返回 `PARQUET_TIMEOUT`；正常生产 wall timeout 固定15秒，subprocess.run 会杀死并回收超时子进程。仅该错误可自动暂停，不能把任意异常自动改 WAITING。本包没有真实供应商429或可信retry-after；Parquet格式/完整性/解码限额错误继续确定性拒绝，不伪装可恢复网络故障。磁盘满也不在白名单，因为不能保证持久提交WAITING。真实供应商限流仍未实现/未验。

## 状态与不变量

| 动作 | 准入 | 提交结果 |
| --- | --- | --- |
| pause | owner；run.status=RECEIVING；原处理尝试额度仍有余额；expected_state 和完整 run SHA CAS匹配 | WAITING/PAGE_OPERATOR_PAUSED；追加不可变控制收据 |
| 本地解码超时 | format=parquet、error code严格为PARQUET_TIMEOUT、该页无已提交receipt、当前仍RECEIVING且next_sequence仍对应失败页、原处理尝试仍有余额 | 同次business事务记attempt=REJECTED/PARQUET_TIMEOUT及run=WAITING/PARQUET_TIMEOUT；不推进cursor、不退还已预留尝试额度 |
| resume | owner；先查历史控制收据；否则原因必须是主动暂停或已知Parquet子进程超时；source 当前仍有效且事件版本未变、父快照仍可用；原 attempts/raw bytes 尚有余额、仍有未收页；CAS匹配 | RECEIVING，清除暂停错误；追加不可变控制收据 |
| cancel | 沿现有规则，主动暂停后也允许取消 | CANCELLED，不允许续作 |
| 额度耗尽 WAITING | 继续保持 PAGE_ATTEMPT_BUDGET | 不允许 resume 或通过 pause 改写为可恢复 |

上述控制不改变 spec、request_hash、plan hash、页清单、确认游标、接受行/字节计数、processing_attempts、max_attempts、max_raw_bytes、source event identity或已存收据；不重新执行标准化。控制请求不消耗页处理额，但仍受 HTTP 大小限制、鉴权、审计和持久命令指纹管理。没有新增自动重试。

暂停与页接收都在现有 `.account-write.lock` 准入序列内：已在执行的页先到安全提交点，暂停随后记录；暂停先提交则新页请求拒绝。暂停不强杀处理进程，也不回滚已提交页。WAITING 时查询/重放已接受 receipt 仍成立，重放不推进 cursor、不扣新处理额。

同一控制请求先读不可变 page_controls。原 pause 响应丢失、之后已 resume，再重放旧 pause 仅返回旧收据，不能再次暂停；resume 同理。相同传输幂等键异 body/path 继续由既有 actor/key 指纹拒绝。新动作使用新 key 和最新完整 run SHA，不允许客户端伪造状态。source 撤回/到期/恢复事件变化会阻止新 resume，不抹去旧收据；取消/发布终态不能恢复。

## 补丁范围

1. `apps/api/data_continuity.py`：明确 pause/resume 分支，不用任意 unknown action 走resume；增加暂停路由；resume 仅允许 PAGE_OPERATOR_PAUSED 且剩余额度完整。
2. `apps/api/security.py`：pause owner-only，并加入现有精准域幂等路由白名单，保留认证/请求大小/审计/actor key指纹。
3. `apps/web/src/DataContinuity.tsx`：显示“暂停接收并保留进度”；暂停/续作都要求说明；预算耗尽时禁用续作并解释；仅控制记录后刷新服务器状态，不根据旧receipt本地猜状态。
4. `tests/test_cont50_data_continuity.py`：三条待运行旅程，覆盖确认页前缀→暂停→新页拒绝→旧页receipt可读→有限续作→剩页→发布，以及角色/CAS/撤回/终态拒绝。现有耗尽预算拒绝测试保留。第三条使用实际受控sleep子进程和仅测试期0.25秒超时替身，验证实际杀死/回收、WAITING持久化；随后新Python进程重新读取WAITING并调用同域resume控制，再以真实受限Parquet解码完成最后一次原预算处理与发布。不直接写DB或手工注入WAITING。生产解码器仍15秒，不加入生产fault入口。

没有 schema 变更，不修改迁移版本。WAITING/controls表已有；`PAGE_OPERATOR_PAUSED` 和已有 `PARQUET_TIMEOUT` 是两个明确可达、可区分的等待原因。超时若已用尽原次数，不标为可恢复等待；沿既有耗尽规则拒绝续作。已提交页之后发生错误不会修改成功receipt或将运行回退为WAITING。

补丁基于以下读取时身份；应用前逐项比对，不匹配先重审，禁止强行套入：

| 文件 | SHA256 |
| --- | --- |
| apps/api/data_continuity.py | c498e294e18203c963badea1e8bf0173f510ebd9d8ea6f3b53885f5105af8b7c |
| apps/api/security.py | 1db1ee054596d20a228fd04d960c2a32aa1574e4e4b9b7aca70f23cdf11a3664 |
| apps/web/src/DataContinuity.tsx | 2d3c9965a5b72bb6ac208136b13574d73baa6c594bd9e578e7e998b617ed6685 |
| tests/test_cont50_data_continuity.py | b4045b6ada44f6b36ad43c2f7e95076279e48a6efd18ba912b6b3e8ebc175938 |

## 验收顺序和当前限制

先由非作者复核本提案和补丁；等待当前全集自然终态并保留原结果/运行现场。应用需 root 明确调度，不能在测试运行期间修改冻结源。之后先运行有界领域/权限/幂等反例，再执行浏览器实际暂停/刷新/续作旅程及并发安全点/进程重启保留 WAITING 的独立反例。当前补丁只完成 Python AST 静态解析；未进行产品运行、TypeScript检查或测试，不声称通过。

若应用，这属于后端控制及权限行为改变，必须重新生成候选源码/元数据身份，再按原标准完成该身份的单次完整适用验收；candidate-1 的全集不能拼接为新候选通过。先重新核双挂载预算，不删除任何原现场或追加清理。没有真实行情权限、Windows、前向观察或实盘能力的升级。


## 补充复核说明

修订patch仅内存生成，未应用，目标源码四项SHA保持与上表相同。新的超时恢复测试已完成Python AST静态解析，但未执行；真实进程/杀回收结论只是待验预期，不是本轮运行结果。独审和应用后还应补/确认最后一次处理额度超时不允许续作、非timeout Parquet错误不进入可恢复WAITING两个负例，不能由正常用例替代边界验收。
