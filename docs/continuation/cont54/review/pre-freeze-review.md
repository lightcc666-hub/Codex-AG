# CONT54 冻结前独立审查

结论：GO_FREEZE_AND_FULL_ACCEPTANCE，仅允许冻结后启动授权范围内的最终完整验收；不是发布 GO。审查范围内未见尚未关闭的阻断缺陷。容量启动门禁仍由最终 runner 与独立容量审查负责，不能由本报告替代。

审查人：/root/preflight_review（非产品实现作者；独立回归与恢复专项测试作者）。
审查方式：只读源码、既有收据与日志；本次未运行测试、安装、备份或清理。仅新建本报告。

## 已读回证据与身份

- cont54-domain-1：56 passed / 4 failed，失败原件保留；不计作最终全集通过。
- cont54-domain-2：14 passed，修复后受影响领域复验。
- cont54-ui-tests-1：60 passed / 0 failed / 0 skipped；cont54-ui-build-1：exit 0。构建大 chunk 警告保留。
- cont54-browser-1：PASS；真实本地后端、合成数据；先 first-trial 后 CONT54 新链；lifecycle 关闭端口且清除进程记录，无新增备份/删除。此为定向前置浏览器，非完整浏览器验收。
- cont54-security-1：46 passed，pytest 32.11s；收据 PASS / exit 0 / inputs_unchanged=true；包括暂停后重验拒绝且整个 bundle 不变、暂停版本与 scope 自重哈希篡改拒绝、独立费用黄金及旧兼容边界。

最新 security 收据 source_sha256：`e845b5269ce1d753bb3dad980061ea10de23efd17e2b5d2a30d650fe34c8d75f`。逐项重算其 files 中当前文件 SHA256，差异 0。上述早期 frontend/browser 使用较早开发源身份，不拼接为当前最终同冻结结果。

## 实质缺陷关闭复核

1. revalidate 在写入 STARTED 之前拒绝 SUSPENDED；独立 B 场景使用未变化的来源与最新 head，避免 stale 门禁掩盖暂停保护。重复旧幂等键仅返回原收据不新增事实。
2. 离线 C 暂停检查完整治理历史、SUSPENDED 状态、同版本、原批准前缀、精确 scope 和末事件回执；A/B 无治理版本的暂停不能夹带伪造治理字段。独立两种重哈希反例已过。
3. 事件读回外层 catalog created_at 与首次 store 返回形态不同；只忽略该外层存储时间，content 内时间、完整内容、id/hash 与 publication_ref 仍精确校验。
4. 费用黄金更正的是审查人原分数约分错误：Fraction(990,1000)*Fraction(1980,1990)-1=-298/19900=-149/9950；检查真实固定账本 checkpoint 与现金流，诊断费用加回20元、收益0，官方口径不变。修复未改变产品数值或旧断言。
5. 在线资格纳入计划覆盖；离线从 raw facts 重派生依赖边，数值证据重新计算。离线全库完整性仍依赖外部可信锚，不声称凭本地自签哈希恢复当前权限。

## 唯一恢复专项：静态就绪、尚未执行

`tests/test_cont54_recovery.py` 只在最终 backend 全集执行一次，不 skip。仓库内路径 helper 在执行时要求 CONT54_RECOVERY_ROOT 位于 /workspace/cont54-runs 下且末级 specialized-recovery，逐层拒绝符号链接与逃逸；没有仓库外 import。缺环境明确失败。

final runner 独占创建 specialized-recovery-once.json 预留，失败也不释放；单独 preflight 专项入口禁用。source/restored/scratch 必须不存在。临时缓存及 TMPDIR/TMP/TEMP 指向专项 tmp，纳入同一子树容量监测。

使用两个真实合成 MODEL 完成失败与成功数值重验后，再创建展示 preview，避免未知基线与库存变化造成 stale。STOP 后产品备份，恢复至新目录；启动恢复应用前逐文件 SHA、非空和非硬链接核对；启动后完整历史、数值验证与 STOP 禁写读回。不是 socket/OS进程恢复，不恢复真实数据来源权限或实盘授权。

256MiB 为专项子分配（包含于 backend 6.5GiB），source/backup/restore 各64MiB检查及整根256MiB检查，监测为 best effort，非文件系统硬配额。未执行，不能声称最大实际用量或恢复通过。

## 最终待验及发布门禁

冻结产品/测试/工具/打包元数据后，以同一 freeze 完整 backend（含唯一专项）、frontend、build、全部 browser、隔离包与离线正反例实测。不得拼接历史通过数，冻结输入改变须另行处理；唯一恢复授权预留不得自动重复。保留失败现场。通过后再独审最终收据、容量、生命周期及交付。

P060 若最终通过建议 partial，不能 implemented：当前有界研究三类八旅程不等于全部影子序列及未来运行影响。真实数据授权、Windows/真实接口及真实前向0/至少60交易日限制仍在，实盘关闭；此报告不修改234项状态。

## 本次关键文件 SHA256

- `apps/api/change_control.py`: `12d04c939bfa9ee8c755faf3b2e0603bce2bfed3ddf4eaa947bae89293b06bd4`
- `tests/test_cont54_independent.py`: `96604ef9f288d7d8e9375f8cabf66ce044a2b9a9723d7db5a6e7d3930dd4cbf0`
- `tests/test_cont54_recovery.py`: `e0b4aa376ad94074a3d2df9b62723f71ba400cfd5c5af79c966048cf436cf081`

签署时间 UTC：2026-10-20T01:33:36.995477+00:00
