# 数据与资料库实现、验证及边界

本说明记录第一阶段数据与手工资料模块，不代表 PRD 第 6—11 章已全部完成。随后新增的连接器见 `apps/api/connectors.py` 及其验证文档；异步 PDF 文本解析、自动翻译适配器见 `docs/research/document-jobs.md`。下文“尚未实现”中的连接器、安全下载和文本层 PDF/翻译适配器已由这些后续工程补齐，真实端点、真实模型及完整 OCR 验收仍未完成。实现者为独立开发 Agent `/root/data_library`；平台负责人和独立质量 Agent 复核。文件所有权为 `apps/api/data.py`、`apps/api/library.py` 及各自测试。

## 已实现的持久化业务

数据模块接受用户授权的 JSON 行情导入；前端可把 CSV 转为同一契约。证券范围严格限制沪深普通主板代码，价格仅接受人民币原始价、成交量仅接受股，不能悄悄把手或复权价当成标准单位。价格用 Parquet Decimal128 存储，API 以字符串返回。质量门禁检查 OHLC、修订键、时间及可用顺序、时区、非负数量、停牌与周末。失败记录留在 `data_ingestion_runs`，不发布错误快照。

数据先写临时 Parquet、读取校验，再发布文件、清单和 SQLite 元数据。读取时核对文件 SHA256；损坏后拒绝加载。导入内容摘要排除系统自动补充的接收时间，从而相同内容再次导入不会增生业务快照，但会保留另一次导入记录。人工提供接收时间时，该时间进入内容身份。240 行演示为确定性生成的 80 个工作日、3 只证券数据，始终标记 `synthetic=true`，节假日不作真实交易日证明。

时点查询分别实现 `historical`（`available_at <= decision_time`）和 `replay`（额外要求 `ingested_at <= decision_time`）。同一证券、日期的修订以不同 revision 保存；查询选择截止时点可知的最新修订，研究 worker 可显式请求全部修订。真实历史接收时间由导入者声明，不因此宣称完成真实前向观察。

资料库使用独立的 `research_catalog.sqlite`，原文按内容摘要放在 `research_library/objects/`。元数据、来源记录、版本、原文、分段、译文、证据和评审分别保存。DOI、arXiv 基础 ID 与显式 GitHub 数字 ID 用于确定性身份匹配；arXiv 版本分别保留；标题相近只生成待核对建议。多个来源输入保留原始字段，冲突不静默覆盖。

手工原文需要明确的保存许可，`UNKNOWN` 或 `DENY` 返回 `BLOCKED_RIGHTS`，书目信息仍可保留。解析权利未知或禁止时可以按已有保存许可保存原件，但不会生成段落或全文索引。翻译同时要求本地解析与制作译文许可。许可是用户提交的来源声明，系统显式保留 `license_verified=false`；对许可动作的手工覆盖必须记录依据。

原文版本不可覆盖；同标签同内容重入返回原版本，不同内容要求新版本。译文仅接受手工输入，标记 `provider=manual`、`model=null`，不伪装模型调用。译文必须引用存在的段落锚点，原文严格匹配该段；证据引文必须属于指定段落。读取、翻译及证据创建均校验原件摘要。数字、公式、否定词、成本口径、周期及部分条件词执行保守检查；通过后仍为 `NEEDS_REVIEW`，失败为 `QA_FAILED`，均不能冒充正式译文认证。

评分使用固定七维权重，未知保留 null，展示 P_min、P_max 与覆盖率，不重新归一化。证据卡引用固定原文版本；评审追加保存，拒绝也保留；评分和接受决定不自动提升证据等级，不授予策略或资金权限。精确 Unicode 子串搜索支持中文、英文和译文，并显示命中的原文/译文与版本。FTS5 索引在支持的 SQLite 上建立，为可重建派生产物；当前查询实际使用子串语义。

## API 与供其他模块调用的函数

全部 API 使用 `/api/v1` 前缀，由平台提供认证和幂等性。

| 能力 | 路径或函数 |
|---|---|
| 数据列表、导入、演示、详情、分页行 | `/datasets`、`/datasets/import`、`/datasets/demo`、`/datasets/{id}`、`/datasets/{id}/rows` |
| 时点查询与质量报告 | `POST /data/as-of-query`、`GET /data/quality-reports/{snapshot_id}` |
| 导入记录与快照别名 | `/data/ingestion-runs`、`/data/snapshots` |
| 研究只读数据加载 | `get_dataset_manifest(var_dir,id)`、`load_rows(var_dir,id,as_of=None,include_revisions=False,knowledge_mode='historical')` |
| 来源、资料列表和导入 | `/sources`、`/research-items?q=...`、`/research-items/imports` |
| 资料版本、证据、评审 | `/research-items/{id}/versions`、`/research-items/{id}/evidence`、`/research-items/{id}/reviews` |
| 手工译文 | `/research-versions/{id}/translations` |
| 外部检索和下载的阻塞登记 | `/retrieval-runs`、`/research-versions/{id}/downloads` |

数据详情包含 `id/name/source/synthetic/status/row_count/path/sha256/content_sha256/quality_report/manifest`。资料详情包含 `versions`、每版本的 `segments` 和 `translations`、`reviews`、`evidence`、`source_records` 和 `events`。译文 `segments` 包含原文、中文、锚点、原文摘要、偏移和质量问题。

## 实际执行验证

命令：`.venv/bin/python -m pytest tests/test_data.py tests/test_library.py -q`。当前 45 项测试通过，覆盖独立计算的修订/迟到时间边界、Decimal 往返、导入幂等、非有限值、单位和证券范围、数据/原件摘要损坏、半文件写入中断、许可动作、未知段落及跨段伪引文、中文译文检索、保守去重、失败译文、来源阻塞、未知评分和文档提示注入。另与量化模块联合运行曾得到 60 项通过；后续集成版本以根目录证据记录为准。

修复了真实发现的问题：数字前有汉字时正则边界误判、未知锚点可伪造位置、解析权利被忽略、被禁止解析的原文仍可进入全文检索。测试含对应回归场景。上述检查是本地软件测试；并不构成真实数据供应商或真实模型的验收。

## 尚未实现或尚未验证的范围

以下事项必须在总交付追溯中保持部分完成或阻塞：

- 未实现真实市场数据连接器、证券永久 ID 与完整主数据、历史上市退市及成分状态、正式交易日历/规则版本来源、显式手/千元单位转换、财报/新闻/行业 PIT、公司行为账务与复权构造、增量回补和撤销快照影响图。当前 `instrument_id` 为标准化代码别名，不能声称是完整永久证券主数据；真实行情研究仍需这些证据。
- 已登记 arXiv、OpenAlex、Crossref、GitHub、Semantic Scholar、Unpaywall、OpenReview 的公开入口与能力范围，但没有实现外部搜索、分页、限流恢复或安全下载器，没有真实端点调用。相关状态为 `BLOCKED_NOT_IMPLEMENTED`，不是“补密钥即可用”。下载 API 不发出网络请求；仅 URL 元数据执行静态安全检查，不声称通过 DNS 重绑定与重定向下载验收。
- 不支持 PDF/OCR/多栏/跨页表格解析、自动模型翻译、100 条正式金融语义验收语料、正式译文人工审批流、全文再分发、定期采集调度、可撤销人工合并、撤稿影响图、完整候选采用与 Qlib 接入。文本段落导入不能称为完整 PDF 解析。
- 已知许可证名称的权利动作推定来源于导入者声明；不自动核验版权主体，也不代表任何特定全文已经获授权。复杂许可证应使用有依据的逐动作覆盖。
- 标准化数据、完整日历、公司行为、来源权利和真实模型验收不足时，不得把合成夹具通过展示为真实研究闭环完成，也不得以本地工程测试替代策略有效性或实盘准入。
