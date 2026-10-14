# CONT38 元数据历史语义复核

复核者 `/root/revision_ui`，范围为发布元数据与历史保存；不作为自己编写的 UI 独立代码审核。只读核对加写本review，不执行服务或测试。

根 RELEASE.json 是当前候选元数据。README 首行当前 v0.38 与 VERSION/版本说明对应；README 历史段明确原始交付另存 `docs/releases/original-delivered-RELEASE.json`。沿用 CONT37 与 v0.17 发布契约，更新当前候选身份和验证入口不是覆盖历史事实。`verification_status=SEE_FINAL_ACCEPTANCE_EVIDENCE` 本身没有提前宣告测试通过。

实际核对 `planning/RELEASE-v37-before-update.json` 与固定父提交 `5afd5521f421f3e960d2455e57d98184b9a3e2a0:RELEASE.json` JSON 一致；原始交付副本与同父提交逐字节一致。`metadata-diff.json` 保存逐字段变化：仅 version、generated_at、parent_git_commit、source_sha256、source_files、source_inventory、release_notes、checks，以及新 experiment_comparison_scope。旧能力范围、schema 5→5 / catalog 2→2、17/185/27/5 矩阵、未完成/Windows/真实观察/实盘边界均保持。

本版 checks 指向唯一 `round-4/final-backend.json` 及 CONT38 开发失败索引；先前版本证据仍由 `checks.prior_release_history` 链接 CONT37。最终readback脚本将再次核对固定根payload摘要、前述历史副本以及实际最终运行记录，不用累计或拼接通过数取代该次全量。
