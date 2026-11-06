# 受管进程内部只读回执审计

基线 a072333e44b3b08a901cb32f8419033b98e22ece，分支 continuation/managed-receipt-audit-api-20261106。

GET /api/v1/data/paged-runs/{run_id}/receipt-audit 复用现有分页读取权限、应用库路径与进程所有权。只接收运行 ID，拒绝查询参数，截止时间服务端生成。诊断不授予许可、不启动观察、不改变交易权限。补充共享核验函数返回前所有权检查。原 CLI 不接管库；未发布完整 INITIAL/manual/local-research 等边界保留。

实际测试：全新合成目录先取得 RuntimeWriter，再创建应用，实际 API 登记来源/接收原件后读取审计。owner/researcher/viewer 读取成功，比较所有持久 SQL 与原件哈希确认无写入。伪造令牌 401，三个后台角色 403；伪造时间、目录、授权标志或有效日 query 为 422。原件损坏、未知运行、所有者退出及读取途中退出均无绑定结果，BLOCKED/0。没有连接供应商或浏览器。

首轮 15 通过，1 既有 Starlette/AnyIO 弃用警告，18.47 秒。完整提交后关联回归详见外部 /workspace/cont54-runs/managed-receipt-audit-api-20261106/committed.log。原始日志保留。

本轮没有前端按钮：用户可通过现有 API/OpenAPI 查询，详见 docs/REAL_FORWARD_RECEIPT_GAP.md。不是多租户隔离系统；沿用单用户本地角色权限。Windows 原生、真实数据授权与真实前向观察未验收，实盘关闭，未推送。

独立只读复核 /root/review_action_pit：未发现新增越权或受保护历史绕过，建议补新 API 的已发布/父关联解码前拒绝测试，已补两例。只读比较针对业务 SQLite 逻辑内容与原件，不保证 SQLite WAL/SHM 物理文件完全不变。
