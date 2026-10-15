# CONT45 独立治理导出：浏览器 JSON 数值往返缺陷

当前候选存在实际传输缺陷，不能将独立治理离线导出/上传验收为通过。2026-10-14 使用既有 `/tmp/c45exports/3` WALKFORWARD 和 `/tmp/c45exports/2` COMPARISON 已发布源，新增诊断专用研究注册，不启动服务或 worker。直接调用当前 `export_strategy_history`，经实际 Node `JSON.parse` → `JSON.stringify` 后，保持原独立 SHA 调用当前 `verify_strategy_history`。

- WALKFORWARD：原对象 VERIFIED；浏览器等价往返后 REJECTED；3 个 float 转 int。
- COMPARISON：原对象 VERIFIED；浏览器等价往返后 REJECTED；8 个 float 转 int。
- 原始数字 `1.0` 经 JS JSON 输出为 `1`，Python canonical digest 按原序列化区分两者。UI 导出和上传均会经过 JSON，因此该边界不是合成异常攻击。
- 诊断中将原 canonical JSON 保存在字符串中，经同样 Node 往返后从文本还原对象：两个家族均保留原始 SHA，原验证函数均 VERIFIED。

完整路径、数字差异、原摘要/往返摘要、实际验证结果、源码摘要在 `../evidence/diagnostics/strategy-json-roundtrip.json`；日志与可复现脚本同目录。未修改产品源码；正在进行的浏览器测试未中断。本诊断不是新候选验收。

建议最小兼容修正，待 root 结束当前浏览器验收后协调：

1. 导出增加 `canonical_snapshot_json`，使用现有 `digest` 对应的 UTF-8、sort_keys、compact separators、ensure_ascii=False、有限数 JSON。保留原 `snapshot` 镜像和 `sha256`。
2. verify 输入保留 `snapshot` 与用户独立 `expected_sha256`，增加可选 `canonical_snapshot_json`。存在该字段时，要求文本字节 SHA、解析后 digest 均严格等于用户独立 SHA；要求镜像与权威对象通过已有 `unified_replay.transport_equivalent` 数值等价比较（不能用 Python 普通 `==` 混同 bool 与 int）。再把还原的权威对象交给原 hash/身份/完整链/状态/父链校验。
3. 缺 canonical 字段仍走原严格兼容逻辑，不改旧 hash、不重新签发锚；旧浏览器已损失 `1.0` 表示且没有权威文本的文件仍明确拒绝，不能猜测恢复。
4. UI 下载原导出 envelope；上传保留 canonical 字符串并发送，外部 SHA 必须由用户独立提供，不能自动信任包内摘要。
5. 新反例：真实 Node 往返通过；权威字符串内容/锚/镜像任一篡改拒绝；bool-number、不有限数、超预算拒绝。链验证和外部锚强度不得降低。

边界保持：历史核验不授予当前资格、实盘或晋级权限。此修正须形成新候选并重新完成相关最终验证；不能沿用旧版本浏览器结果替代。
