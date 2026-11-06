# 人工文件接收证据审计

基线 fe65245530e797adf41650332cef63b04d4aea38；独立分支 continuation/manual-receipt-audit-20261106。任务范围及真实闭环设计见 [差距清单](../../REAL_FORWARD_RECEIPT_GAP.md)。

实现复用 shadow_receipt_readiness 原件/页/规范化/来源治理绑定，只新增人工本地研究模式的只读入口与显式 CLI。原合成入口仍拒绝人工模式；未发布、完整 INITIAL、来源有效等边界未放宽。输出固定授权未确认、真实启动 BLOCKED、前向增量 0、实盘 false，无新 API、迁移、调度或真实运行开关。

实际人工构造行情经既有来源登记、页计划、接收 API 入库，再经独立进程 CLI 核验；覆盖 synthetic=true 及专门测试“用户非合成声明”的人工夹具，二者均非供应商数据。旧客户端 ingested_at 不取代首次服务端接收；重复请求保留原回执。早于接收、撤回、撤回恢复、损坏原件、请求摘要伪造、已发布、缺失目录均失败关闭；不创建缺失库。

验证记录保留在 /workspace/cont54-runs/manual-receipt-audit-20261106：
- first-tests.log：24 通过，1 既有警告，19.80 秒。
- regression.log：81 通过，2 既有警告，81.82 秒；含人工/合成回执、合成证据串接、影子准入、声明和窗口。
- owner-tests.log：9 通过、1 失败。测试错误地尝试接管已有未标记库，被 WORKBENCH_ADOPTION_REQUIRES_OFFLINE_MIGRATION 正确阻断；未修改保护。
- owner-retest.log：改为全新目录先持有 RuntimeWriter 再创建应用，独立 CLI 无所有权被结构化拒绝，1 通过，1 既有警告，1.56 秒。
- committed-tests.log：提交后同组最终回归，完整数字以该日志为准。

独立复核 /root/review_action_pit 找到 CLI 所有权错误未捕获问题，已修为 INGESTION_OWNER_UNAVAILABLE，未绕过锁。复核修复通过，并按建议明确受管目录 CLI 在停服务后仍不能取得所有权；持有同进程所有权可内部核验，但尚无用户受管 API 接线。

本轮不宣称完整真实接入。仍缺许可审核 resolver、真实参考和时点依据、受管接收审计入口、真实纸面逐日运行及可信有效日派生；Windows、浏览器、供应商和真实前向均未验收。未上传或推送，无项目备份，未触碰旧现场。
