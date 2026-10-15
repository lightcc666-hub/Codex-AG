# 最终选择身份纠正：独立复核

独立审查者 `/root/campaign_review`。本次仅读取源码差异、冻结清单和真实红绿证据，未启动测试、构建或服务。

旧红 `evidence/final-correction/red/browser/cont46-list-dom-identity.json` 精确记录：实际 API 列表插入 B 于 A 之前；原 A 按钮节点在刷新后仍 connected，但文本成为 B，passed=false。红验证记录 exit 1，记录中的 WalkForwardResearch.tsx SHA 与 candidate-1 保存的旧 TSX 相同。

绿记录显示同样真实列表插入条件下，原 A 节点 disconnected，保留文本 A，passed=true；完整十条旅程通过，随后真正点击 A 并验证 A 的开发 POST、成功任务及 B 的跨计划额度拒绝。绿验证 exit 0，生命周期确认进程记录移除、API 端口关闭。脚本通过 route.fetch 获取真实列表，仅延迟包含 B 的 GET 响应，不伪造列表或创建响应，不使用固定 sleep/force click，不放宽原 HTTP409 精确错误码与身份断言。

实际 SequenceMatcher 差异核对：产品 TSX 相对 candidate-1 只有一次插入 ` key={v.id}`。共享 Table 未改；该修复让位置复用时按钮身份不能从 A 改成 B。新浏览器保护允许原 A 稳定存在或正常卸载，拒绝原 A 节点变为另一计划；随后仍必须普通点击及核对实际请求。

**红源码副本的时序限制保留。** `red/frozen-source/.../WalkForwardResearch.tsx` 是红测试后、补丁已落地时复制的新源码，不能当旧源码证据。snapshot-timing-note 已明确此事实。旧源码依据是 candidate-1 原字节和红 verify.py 开始时的源码哈希；红运行的已保存 dist 文件名 `index-7wzBiTfU.js` 与旧最终构建日志匹配，红 DOM 观测直接证明实际服务仍有旧行为。未将文件名匹配夸大为早先独立逐字节 dist 签证，也没有把复制的新 TSX 改称旧版。

候选 2 源码已实际重算：395 文件、SHA `75f4ab56d290f8de508affe57e7bff15ffe297b7dafb4f367225e0b6be8c081a`，相对候选 1 仅 TSX 按钮身份与浏览器确定性反例两文件变化。638 份 candidate-1-preservation 文件逐 SHA 全部一致。相对 v45 的 metadata 仍恰 10 个当前字段变化和 shared_campaign_scope 一个新增；后端验收指针已转 candidate-2，其余历史语义未覆盖。

按已记录的一次预算例外，纠正的技术红绿前置已满足；不能据此替代候选 2 的完整最终后端、42 脚本浏览器及隔离包验收。final-readback 已增加十条旅程、红绿真实 DOM、记录源码身份、单行产品差异和服务清理核查。尚未执行最终验收。
