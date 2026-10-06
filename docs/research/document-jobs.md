# 文档异步解析与翻译：实现和验证

实现文件为 `apps/api/document_jobs.py`，测试文件为 `tests/test_document_jobs.py`。本模块补充原有手工文献流程，派生产物独立保存，不修改 `research_version` 原文或已有译文。长计算通过统一租约队列运行，API 接收后返回 202。

## 可运行能力

`POST /research-versions/{version_id}/assets/pdf` 接收 `content_base64` 与固定的 `content_type=application/pdf`。最大 5 MiB，验证 base64、PDF 文件头尾，并按 SHA256 原子保存。用户文件名不能决定本地路径。上传只表示 `MAGIC_VALIDATED`，结构有效性由异步解析确认；HTML 登录页和错误网页不能冒充 PDF。必须具有该原文版本的保存许可。

`POST /document-jobs/parse` 接收 `version_id`、可选 `asset_id` 和 `max_pages`（1—100）。没有 PDF 资产时读取原有授权手工文本，有 PDF 时读取独立资产。任务检查许可与原件摘要，PDF 在专门子进程内由固定 `pypdf==5.9.0` 提取文本；超时 20 秒，POSIX 子进程有 384 MiB 地址空间与 15 秒 CPU 上限。Windows 仍有进程超时，但未实现等价的内存配额。子进程移除翻译凭证等无关环境变量，不执行 PDF 的脚本、宏或链接。

解析返回页号、稳定段落 ID、原文、摘要和 `formula_uncertain`。文本层缺失返回 `NEEDS_OCR` 或 `PARTIAL`；普通提取结果为 `NEEDS_REVIEW`，不假定阅读顺序、公式或表格已经人工核验。加密文档拒绝解析，不尝试解密。OCR、多栏版面重建、公式识别和跨页表格尚未实现。

`GET /document-jobs/parses/{parse_id}` 读取已成功任务的解析产物。解析 ID 在成功任务的 `result.id` 中。`POST /document-jobs/translate` 接收 `parse_id`、可选 `segment_ids`、`max_cost` 和 `max_output_tokens`；每次限 1—50 段，输出限 128—4096 tokens，输入有保守字节上限。必须同时具备本地解析、制作译文和第三方处理许可。

翻译适配器使用 OpenAI-compatible JSON 接口，默认关闭。请求仅提供无工具的固定系统提示和结构化不可信原文，禁止从资料内容提升权限。响应必须包含每个段落且仅一次，逐项匹配 ID 和源摘要；响应顺序可变，但入库时还原原文顺序。额外字段、缺段、重复段、改源摘要、工具调用或截断响应都会被拒绝。金融数字、公式、否定、成本和条件语义复用确定性检查，结果为 `NEEDS_REVIEW` 或 `QA_FAILED`，不能自动晋级研究证据或策略。

`GET /document-jobs/translations/{translation_id}` 读取派生译文，ID 同样来自完成任务的 `result.id`。`GET /document-jobs/capabilities` 显示实现、默认关闭、OCR 缺失和真实端点未验收状态。

## 供应商、网络与费用边界

需要在后端配置以下环境变量；浏览器和任务数据只保存专用凭证引用，不保存 key：

- `ASHARE_TRANSLATION_ENABLED=true`
- `ASHARE_TRANSLATION_MODEL`：固定模型标识。
- `ASHARE_TRANSLATION_ENDPOINT`：兼容端点，默认 `https://api.openai.com/v1/chat/completions`。
- `ASHARE_TRANSLATION_API_KEY_REF`：专用环境变量名称，必须匹配 `ASHARE_TRANSLATION_KEY_[A-Z0-9_]+`。
- 被引用的 `ASHARE_TRANSLATION_KEY_...`：实际凭证，仅后端读取。
- `ASHARE_TRANSLATION_INPUT_CNY_PER_MILLION`、`ASHARE_TRANSLATION_OUTPUT_CNY_PER_MILLION`：当前计费的人民币保守上限。计价不能可靠换算时应保持未配置。

本次没有启用真实供应商，没有实际付费模型调用。网络发送复用 `connectors.SafeHTTP.post_json`：对已配置域名解析得到的公网 IP 建立连接，保留原 Host 与 TLS SNI，拒绝跳转和压缩响应，限制响应字节、请求次数及总时长，不自动重试。运行时按根环境策略保留平台要求的代理与 CA；直接固定 IP 的逻辑通过离线 wire 断言，真实代理链与供应商证书链尚未验收。

创建任务前计算保守 token 费用上限并预留全部 `max_cost`；预算、时点许可和凭证不满足时不排队调用。任务 payload 绑定 `budget_reservation_id`。开始调用时重新核对预留仍有效，任务必须是对应的 `RUNNING`、第一次尝试。租约失联不自动再发付费请求；成功、超时、取消或响应失败后，未得到实际账单的费用仍为 `actual_cost=null`，保留预留供核对，不能记成零或擅自退款。根平台禁止活跃关联任务提前结算释放预算。

## 发布一致性

研究目录与业务队列位于不同 SQLite 库，不能假称跨库事务。publisher 按唯一 `task_id/job_id` 幂等写入 `STAGED` 派生产物；公开读取必须检查业务库内关联 job 为 `SUCCEEDED`。如果目录写入后业务提交失败，产物继续不可见。旧租约不能绕过根队列的围栏校验。同任务重复发布相同摘要返回已有产物，不同摘要拒绝覆盖。原件摘要、许可、段落配对和译文 QA 在发布时再次检查。

## 实际测试与剩余条件

已运行：`.venv/bin/python -m pytest tests/test_document_jobs.py tests/test_independent.py -q`，结果 **52 passed**；其中本文模块 28 项、独立审查 24 项。真实本地 PDF 子进程覆盖正常文本、无文本页、页数限制、加密拒绝及进程超时契约；所有翻译响应均通过 `httpx.MockTransport` 离线夹具提供，没有联网。测试还覆盖段落乱序与哈希变化、供应商 429/401/503/跳转/超时、模型工具调用注入、数字公式与否定错误、许可、预算、重复付费尝试、关联 job 缺失、跨库提交失败及实际发送 IP/Host/SNI。

上述测试证明本地实现与固定夹具行为，不证明真实供应商 schema、网络代理、价格、模型语义质量或 OCR 能力。100 条正式金融语义验收集、授权真实论文端到端翻译、人工译文审批、完整出版许可核查、下载资产自动绑定到文献版本和定期任务仍需后续验收。工程能力可独立使用；任何未核验文本、公式或译文不能自动成为已批准研究结论。
