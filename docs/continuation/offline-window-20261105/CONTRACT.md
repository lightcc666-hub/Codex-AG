# 离线观察窗口：至少60个有效日，不以60次尝试截断

基线为独立分支 `continuation/offline-action-pit-20261105` 的本地提交
`d7735d1f3b0e595dcaf4b5a419b4a676a4d42ee3`。继续保留其公司行为切片，未修改原线程
工作区，不包含原线程未推送成果。此前基线为离线预检 `59e51beb` 和旧 CONT54。

## 范围与计数语义

新增 `apps/api/shadow_window_readiness.py::assess_observation_window(bundle, as_of=...)`，
标准库纯函数，不访问运行时、数据库、网络或交易账户。它对**假设声明**计算窗口进度。
即使输入全部通过或将 synthetic 改为 false，真实有效日总数和增量仍固定为0，启动保持
BLOCKED，实盘与晋级许可均为 false。不得把 hypothetical 字段抄入正式观察日统计。

目标由事前冻结协议给出，至少60日。已通过的假设日期跨无效日继续累加，不要求连续60日；
无效、缺失和冲突日不计数，不清零以前的通过日期。达到60不会停止扫描，因此70个通过日期
输出70；60次尝试含1个无效日只输出59，并提示还差1日及需要日历扩展。

## 输入契约

完整合成示例及续接方法见 `tests/test_shadow_window_readiness.py::fixture/recover_after`。
根字段为 schema_version=`shadow-window-declarations-v1`、protocol、calendar、records。

- protocol：id、strategy_version(SHA256)、frozen_at、start_date、target_valid_days、
  exchanges(SH/SZ)、initial_state_sha256。冻结日期早于首观察日；目标60—1000。
- calendar：version_sha256、coverage_start、coverage_end、sessions。覆盖区间每个自然日、
  每个所需交易所都必须恰好有一条记录，显式给出 date/exchange/is_open/available_at。
  不以工作日猜交易日；只要其中一个相关交易所开市，该日就是待检查日。
- records：record_id、protocol_id、strategy_version、business_date、mode、synthetic、
  status、data_status、reconciliation、received_at、recorded_at、decision_at、finalized_at、
  receipt_sha256、opening_state_sha256、closing_state_sha256、recovery_evidence_sha256。
  时间必须带时区，以上海业务日判断；尚无时间/摘要允许 null，但不能据此计数。

单次纯函数容量限制：日历最多3661自然日、7322会话行；记录最多20000条。这是离线资源界限，
不是60次运行上限。更长历史需未来持久回执分页方案，本次没有实现无限容量或增量存储。

## 日期、重复、回填和断点

计数条件包括：当前协议和策略、明确开市日、FORWARD_CANDIDATE、FINALIZED、数据PASS、
对账PASS、接收回执摘要、账本状态链匹配，且
`冻结 < received_at <= recorded_at <= decision_at <= finalized_at <= as_of`。
接收、登记和决策都必须落在同一业务日；允许稍后对账，但在最终确认前不能计数。
BACKFILL、次日接收/登记/决策、缺回执等不能通过。

截止时点之后才接收或登记的记录先排除，不参与历史身份冲突或日期冲突判断。
完全相同的记录重放只算一次；同日期不同记录一律视为冲突而不择优计数；相同record_id
对应不同可见内容使整包失败关闭。异协议、异策略、窗口外记录单独列明，不填补缺日。

闭市日不计数、不消耗目标，也不制造缺数断点。但闭市信息同样必须在该业务日内、且不晚于
复核截止时点可用；否则保留“日历当时未知”的无效日与断点。开市日的日历信息还必须不晚于
该日决策。缺交易所/缺日期/重复日历属于契约错误，整包关闭，不能以闭市解释缺失。
日历覆盖不足不推断未来日期；仅核对已有覆盖并明确提示需要扩展。

每个通过日的 opening_state_sha256 必须等于上一个通过日的 closing_state_sha256；首日
绑定协议初始状态。缺失/无效日不推进锚点，后续恢复必须从该锚点接续，并提供恢复证据摘要。
没有恢复证据的重启或账本跳跃不能计日。重排/重放完整记录得到同样进度与末尾状态锚点。
此机制只是声明一致性检查，不是持久断点、真实账本核验或防篡改存储；恢复摘要真实性仍未核实。

## 验证与已修复失败

初轮主测试及既有预检49项通过。独立代理 `/root/review_action_pit` 的10项反例中2项失败：
未来同日记录改变过去去重计数，以及未来闭市声明跳过断点。已保留原始失败日志。
修复后新增覆盖同record_id未来冲突与迟到闭市信息的主回归，主测试及既有预检共51项通过。
独立复测结果与模块摘要另见 REVIEW/EVIDENCE。

命令：`python3 -m unittest discover -s tests -p 'test_shadow*readiness*.py' -v`。
数据全部为明确合成日历、回执和状态摘要。没有运行完整3148项后端回归或浏览器验证。

## 尚未接入

没有修改 `shadow_runtime.DailySchedule`、engine的60批次限制或既有`build_shadow_review`。
因此旧运行时本身的限制仍在，不能声称真实观察续期已上线。本切片供后续可信resolver与
持久每日记录集成时采用。仍需来源/许可和日历认证、不可变接收回执、实际账本对账、
恢复审查、版本变更治理和真实paper环境独立验收。至少60日也从不自动授权实盘。
