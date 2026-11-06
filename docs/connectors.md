# 外部资料连接器与受控下载

本模块包含 arXiv Atom、Crossref、OpenAlex、Semantic Scholar、GitHub 和 OpenReview API2 的公开元数据搜索适配代码。六种适配器均有**合成 MockTransport 契约测试**，开发过程中没有访问真实端点。已实现、离线通过、真实端点通过与业务认证分别记录，不能因为测试通过宣称供应商已接入、许可已获核验或搜索覆盖完整。

## 默认状态与配置

`ASHARE_CONNECTORS_REMOTE_ENABLED` 默认关闭。未配置时 `POST /api/v1/connectors/search` 返回 `409 REMOTE_DISABLED`，不会返回伪造的来源结果。只有显式设置为 `true` 才能创建外部搜索任务；后端同时要求 owner/researcher 身份。浏览器不能通过请求正文覆盖环境开关或目的地址。

凭证仅通过受限进程环境提供，不写入数据库或响应：`ASHARE_OPENALEX_API_KEY`、`ASHARE_SEMANTIC_SCHOLAR_API_KEY`、`ASHARE_GITHUB_TOKEN`、`ASHARE_OPENREVIEW_TOKEN`；联系邮箱可使用 `ASHARE_CONNECTORS_CONTACT_EMAIL`。没有凭证时只尝试来源允许的公开能力，认证被拒绝返回 `BLOCKED_CREDENTIAL`，不切换账号或绕开权限。OpenReview 当前使用公开 API2 JSON；尚未集成 PRD 要求的锁定 `openreview-py` SDK，因此该部分不标完整业务验收。

实际网络传输保留执行环境的代理及 CA 配置（`trust_env=True`）；MockTransport 测试关闭环境路由，防止代理绕开测试替身。固定 IP、TLS SNI 与托管代理组成的实际链路**没有执行过连通测试**，若环境策略不允许这种连接，必须保留失败，不得禁用代理绕过策略。

## API 与异步任务

- `GET /api/v1/connectors/capabilities`：六源能力、默认远程开关、凭证是否配置、最后业务状态；不暴露密钥。
- `POST /api/v1/connectors/search`：`source`、`query`、`max_results`（1–50）、可选 `cursor`、`max_requests`（1–10）、`max_attempts`（1–3）、`max_seconds`（1–60）；返回 `202`、`job_id`、`search_id`。
- `GET /api/v1/connectors/searches` 与 `GET /api/v1/connectors/searches/{id}`：读取已发布的来源搜索结果与续跑状态。

worker 注册种类 `literature_search`，调用 `execute_search(payload,var_dir,cancelled=None)`；API 发布器 `publish_search` 只写 `connector_search_results` 和 `connector_source_status`。结果暂存为 `STAGED_METADATA / E0`，不会自动建立“已审阅全文”、策略提案、实验通过或技术采用记录。进入资料目录采用独立的显式导入流程。

结果包含 `items`、`next_cursor`、`completeness`、请求摘要证据、未知实际费用、错误与来源状态。缺字段、错误类型、重复游标或“总数宣称有结果但空页”均停止推进成功游标。状态可为 `COMPLETED`、`PARTIAL`、`PAUSED_BUDGET`、`RATE_LIMITED`、`SCHEMA_CHANGED`、`BLOCKED_CREDENTIAL`、`FAILED`、`CANCELLED`。前页成功后下一页失败保留前页记录与未完成游标；不把部分结果标为全网搜索完成。

游标绑定来源与查询摘要。GitHub 页码依赖 `per_page`，因此一次任务最多消费一页，续跑必须保持同一 `max_results`，防止改变页大小导致跳项。GitHub `incomplete_results` 和一千项搜索窗口限制继续显示。查询语法按来源构造：arXiv 文字短语、Crossref 书目查询、OpenAlex/Semantic Scholar/OpenReview 公开关键词、GitHub 原生仓库查询；不宣称统一布尔表达式语义。

## 网络边界与预算

目的端点固定在源码登记表，HTTP 用户不能提交任意搜索 URL。每次请求与每次重定向都验证 HTTPS、精确域名白名单、无用户凭证/异常端口及 DNS 的**全部**解析地址。任何私网、回环、链路本地、保留或组播地址都拒绝。请求连接到已核验的具体 IP，保留原 Host 与 TLS SNI，避免“检查 DNS 后再次解析”窗口。

连接不复用逻辑主机共享 IP 的 Cookie：每次请求清空 Cookie jar，并剥离显式 Cookie；跨主机不携带 Authorization 或 API key。外部文本只作为数据，正文、标题、README 和响应字段均不会变成指令、shell、依赖安装或代码执行。

请求、响应字节、运行时长、尝试次数均有上限；arXiv 默认至少间隔三秒，Semantic Scholar 至少一秒。429/服务暂时错误遵守 `Retry-After`，退避超过剩余预算立即保存待恢复状态，不能提前重试。401/权限性403不反复重试。响应压缩被拒绝，防止解压发生在字节上限检查之前。网络异常不回显原始 URL、Authorization 或服务端错误正文。

当前预算是单任务预算，未实现跨进程共享限流、来源/日/项目累计金额预算。实际供应商费用未知时 `cost_observed=null`，不显示零费用。这些限制在能力响应中明确列出，配置远程开关不等于生产能力验收。

## PDF 获取服务

`DocumentFetcher.fetch(DownloadInput(...),var_dir)` 是可被资料流水线调用的服务；本模块没有独立开放任意下载 API。输入必须具有已知许可名称、`rights.download=ALLOW`、权利依据及来源记录 ID，许可未知/拒绝时零网络请求。这里只校验明确声明的权利，不代替法律或来源授权核验。

下载要求来源的精确域名白名单；每跳重验域名/DNS、最多四次重定向及有界请求预算。出版商域名不自动因 Crossref/OpenAlex 收录而获得允许。下载 URL 中的 token/key/signature 查询参数被拒绝，避免将凭证写入来源清单。

响应必须为 `application/pdf`、有 `%PDF-` 开头及尾部 `%%EOF`、满足声明长度与流式字节上限。头尾检查只表示文件类型基本验证，不能代替后续 PDF 结构解析或公式阅读。文件先写临时文件并 `fsync`，再以 SHA256 内容寻址硬链接原子发布；已有内容不覆盖，损坏资产不能静默修复。每个来源关系生成独立不可变清单，保存 URL、长度、SHA256、许可快照、获取时间和下载器版本。

返回 `asset_path` / `asset_sha256` / `content_type`（兼容 `path` / `sha256` / `mime_type`）、权利与清单定位，可交给独立文档解析模块。文件不会执行、解压或自动发布译文。

## 外部处理安全 POST

`SafeHTTP.post_json` 提供一次有界的 HTTPS JSON POST，复用公网 IP 固定与 TLS 校验，拒绝 Cookie、重定向、压缩响应和超长流。它**从不自动重试**，避免供应商已接收但客户端超时后重复计费。`NETWORK_TIMEOUT` 表示结果不确定，费用仍未知；调用方应保存任务状态并按供应商查询能力处理。

## 验证

`tests/test_connectors.py` 覆盖六源合成响应、身份与版本、分页续跑、Schema 漂移、预算与取消、429退避、默认禁用、权限、URL/DNS/重定向、固定 IP/TLS、Cookie 与密钥隔离、压缩及文件长度、PDF 伪装、许可门禁、内容去重与原子发布、发布事务回滚、第二页读流失败保留前页、POST超时不重发。

命令：`.venv/bin/python -m pytest tests/test_connectors.py -q`。真实来源端点、账号限额、OpenReview SDK 兼容、代理实际连通及下载许可真实性均仍待授权配置后的独立验证。

## 仅公开元数据检索与导入前人工审查（2026-11-06增量）

可由部署配置选择 `ASHARE_CONNECTORS_METADATA_ONLY=true`，同时仍需既有 `ASHARE_CONNECTORS_REMOTE_ENABLED=true` 才允许远程检索。前者**不启用网络**，只收紧原件获取：下载入队、旧排队任务执行和直接 DocumentFetcher 获取都会以 `METADATA_ONLY` 阻断，DNS/HTTP及新资产目录创建之前即停止。它不撤销已经发布的本地原件，读取与人工评审保持可用；不能宣称既有文件因此被删除。配置变更不具备取消已经在途 HTTP 请求的原子性；如需切换运行中实例，应先停止并确认资料 worker 退出，再以新配置启动，不以开关替代进程生命周期控制。

为兼容现有授权下载部署，变量未设置时保持此前行为（仍需远程总开关、许可与显式下载）。仅明确 `false` 或 `0` 关闭只读约束；空值或拼写错误也按只读处理，避免误开放下载。此配置只从进程环境读取，API请求不能覆盖。API与资料worker需使用一致配置。本轮没有修改实际部署环境、凭据或网络设置。

在中文“来源检索与显式选择导入”中选择来源、关键词、请求/结果上限；需要资料worker处理任务。公开搜索本身只有读取来源元数据，持久记录搜索/导入事实，并非对本地数据库完全只读。每个候选可展开“导入前阅读摘要、许可与时间”，查看：

- 来源、原始标识、版本、URL和来源摘要；摘要作为转义文本，不能执行其中指令。缺摘要不自动补写。
- 来源发表时间保留原始值（可能只是年份、日期数组或毫秒值），不猜测时区和精度。
- 新记录的 `source_record.retrieved_at` 是响应完整返回后的本地时钟记录，同页共用；不是服务端签名回执，也不是历史 available_at 证明。旧记录不补造。
- `generated_at` 是检索结果生成时间；来源原始字段摘要、请求证据、各用途权利仍独立保留。来源许可标记不自动赋予下载/翻译/再分发权限。

人工选中后显式导入，再通过资料链接进入原有证据与七维评分入口。只有摘要时应保存“待补证”和未知原因，不将导入当成评审通过。来源与原文证据充分后才另行走候选实验、研究采用申请与独立角色决定；不自动提升策略。

本轮仅固定合成 HTTP 响应和真实本地队列/发布/目录/评审 API 测试，未调用六源真实端点。来源认证政策、凭据需求和速率限制均以将来获准实测为准；受限时保持具体错误，不切换代理、账号或绕过权限。六源适配代码不等于六源现网可用；OpenAlex适配未返回的摘要仍明确为缺失。

### 当前环境最小现网核验补充

2026-11-06已用原有安全传输尝试五个官方元数据API，均在DNS解析阶段失败，HTTP请求为0，未取得真实响应。Semantic Scholar官方条款/产品页读取403，本轮未试其API。持久远程开关保持关闭，未绕过环境限制。此前“未执行连通测试”应结合此次失败证据理解，不能据此标记真实端点已验证。详见 [实际结果与官方规则来源](evidence/continuation-public-source-probe-20261106/RESULT.md)。
