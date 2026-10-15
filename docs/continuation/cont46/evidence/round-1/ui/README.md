# UI 首轮实际验证记录

本轮由 campaign_ui 执行，未启动浏览器、API 或 worker；真实 UI 用户旅程待 root 统一执行。

| 日志 | 实际 cwd / 命令 | 结果 |
|---|---|---|
| cont46-ui-build-1.log | /workspace/Codex-AG；npm run build | ENOENT：错误 cwd 无 package.json，未编译 |
| cont46-ui-build-2.log | /workspace/Codex-AG/apps/web；npm run build | TS2657 / TS1005：新表单 JSX map 缺闭合 |
| cont46-ui-build-3.log | 同上 | 修正 JSX 后构建通过；chunk 大小警告保留 |
| cont46-ui-test-1.log | /workspace/Codex-AG；npm test | ENOENT：错误 cwd，未运行测试 |
| cont46-ui-test-2.log | /workspace/Codex-AG/apps/web；npm test | 32 passed，0 failed/cancelled/skipped；包含新增4项 |
| cont46-ui-build-4.log | /workspace/Codex-AG/apps/web；npm run build | 精确绑定 protocol.sha256 与完整 verify wire 上限修正后构建通过 |

执行 shell 以日志重定向后 tail 输出，build-1/2 的 shell 最后 tail 返回0不能替代 npm失败事实；原日志已全部保留。test-1 工具实际退出254。build-3/4 日志明确完成 Vite 构建。test-2 日志明确测试计数。

当前负责源码 SHA256 见 source-sha256.json。test-2 运行时已包含4项新测试及完整 wire helper；随后仅将 CampaignBinding 的猜测摘要fallback收敛为合同明确的 protocol.sha256，build-4覆盖该改动。本轮测试不等于最终发布同源全集，最终由 root 统一冻结验证。

新增测试覆盖：缺失预算不变成0/无限、失败撤回状态可见、外部SHA锚点与canonical数字字节保留、完整wire 16MiB而非单一字段。尚未声称真实浏览器交互、真实接口、Windows或策略有效性通过。
