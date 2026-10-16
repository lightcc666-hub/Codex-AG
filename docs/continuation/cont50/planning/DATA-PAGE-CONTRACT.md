# CONT50 可恢复日线文件与分页合同

状态：实施合同已由root审定；产品验收仍进行中，不是已通过声明。2026-10-16 读取基线 `7c1e6f3a0f771ddda1abbce9365d5a0082724931`。本文件取代草案中未定的内部语义；最终数值与共享迁移须 root 审定，未审定不得声称冻结验收完成。

任务主责 RQ-Q01/Q03/Q06/Q07，Q02/Q04 为身份兼容约束，Q15/Q21 为固定研究终点。范围仅人工文件、明确标记的合成分页与人工分片；不连接供应商、不接收凭据、不声称真实来源资格。234 条整体状态不因本合同变化。四轮验收沿 S1-NEXT-PACKAGE 八条旅程，不能以定向测试替代最终适用全集。

## 1. 已读取的源码事实与兼容边界

已读 AGENTS.md、Plan.md/PRD.md 的基线与阶段条款、agents/roles.yaml、workflow.yaml、task_contract.schema.json、ADR001、CONT50 草案及下一包文档。仓库 `.agents` 不存在；`/workspace/.agents` 文件检索没有返回文件，不声称读过不存在技能。具体源码依据：

- `data.py`：DailyBar、canonical_rows、publish_dataset、load_rows。现有业务键为 symbol/date/revision；instrument_id 默认 symbol，session_scope 固定 regular_daily；reference_data 可附加永久身份。不得宣称已实现所有证券的永久主数据。
- `raw_inputs.py`：5MiB 原件限制；原件内容按 SHA 去重，声明身份不同；raw_files/normalization_runs 不可变；normalization_attempts 可变。现有 normalized_rows_hash **含 ingested_at**，不得把它冒充去接收时刻的业务内容摘要。
- `raw_normalization.py`：CSV/JSON、显式单位、严格有限 Decimal；把 ingested_at 覆盖为服务端接收时刻。现有规范化需 amount 和 reference_version_id；新流程沿用，不绕过单位与主数据验证。
- `core.py`：database 使用 storage_coordinator 线程 RLock → 库锁 → BEGIN IMMEDIATE；同库嵌套用 SAVEPOINT；after_commit 在最外层提交后运行，失败不能撤销已提交域事实。
- `admission.py`、`core.account_coordinator`：先线程协调，再 `.account-write.lock` 本地跨进程锁，再数据库。不能在已有数据库事务里才获取此锁。
- `data_withdrawals.py`：撤回和恢复已用 coordinated_mutation；父链撤回阻止新增执行，历史报告保留。
- `artifact_publication.py`：journal 与 business 分库；stage_file 创建随机 publication_id，先登记 STAGING/VERIFIED，再装入不可变 payload/manifest。dataset 域行 publication_intent 在 business 提交；after_commit 激活。recover_publications 可恢复已提交域，不可把任意已存在文件视为成功。
- `release_runtime.py` 与 `scripts/application_releases.py`：当前 business user_version=5。新表必须纳入正式 schema 合同与迁移/恢复，不得只在启动函数 CREATE TABLE 后忽略发布包迁移。

现有 `/api/v1/data/ingestion-runs` 保持原同步响应。新端点使用 `/api/v1/data/paged-runs`；不向老接口静默塞入新状态。

## 2. 一个权威与持久对象

所有接收过程元数据放 `business.sqlite`，复用 dataset/原件/不可变 artifact journal。建议新增模块 `data_continuity.py`（root 合并主路由、权限、迁移）。新增业务 schema 版本 6，迁移名 `daily-page-ingestion-v1`；由 root 统一实现 5→6 和发布合同。回退不可删除新运行证据；有新对象时拒绝破坏性降级，回退必须使用验证过的一致性备份/保留运行分支。

表建议（允许实现者调整 SQL 命名，但下列唯一性与字段语义不得减少）：

| 对象 | 身份及不变量 |
| --- | --- |
| data_source_versions | source_version_id、完整 spec/hash、created_at；不可变。source_id/version 唯一。mode=SYNTHETIC_PAGED 或 MANUAL_FILE；source、license、synthetic、reference_version_id/hash、units、converter_version、用途、声明到期、历史保留政策、资格 UNKNOWN。无 credentials 字段。 |
| data_source_events | 追加状态事件及 previous_event_id/hash；撤回不可原地覆盖。初始 ACTIVE 表示本地声明可用于该研究流程，绝不等于许可核实。恢复须显式新事件，不能自动续作旧 run。 |
| data_paged_runs | run_id、idempotency_key/request_hash、source_version/hash、完整计划/hash、parent_dataset_id/hash、converter code hash、status、next_sequence、confirmed_cursor、publish_identity、dataset_id/publication_ref、计数/预算、created_at/finished_at/error。键唯一，计划/身份永不变。 |
| data_page_receipts | unique(run_id,sequence)、unique(run_id,input_cursor)；不可变规范请求 hash、raw_file_id/hash、页接收时刻、normalized hash、计数、完整固定响应。receipt 与确认游标同一事务提交。 |
| data_page_attempts | 每次在边界内实际接受的请求先持久登记 attempt_id、run、sequence、请求 hash、STARTED/REPLAYED/ACCEPTED/REJECTED/INTERRUPTED、时间/错误；不会因重启归零。 |
| data_publication_receipts | unique(run_id)、unique(publish_identity)；固定 run→dataset→publication_ref/full manifest hash。历史成功记录查询不依赖当前资格。 |
| data_source_watermarks | source_version + scope_id；仅成功发布推进完整范围；另存更正事件，不用更正日期覆盖采集覆盖进度。 |

全部可变状态更新在 BEGIN IMMEDIATE 下 CAS（expected 状态/next_sequence/hash）；不可变对象验证摘要及身份后才消费。增加不可变表 UPDATE/DELETE 拦截，与既有原件表一致。不能用客户端 provided received_at 覆盖服务端事实。

## 3. API 与有界页清单

全部 `/api/v1`。owner 管理来源/撤回/恢复/取消/续作；owner 和 researcher 可创建及提交研究接收、发布；viewer 只读。现有 worker 不自动获得新写权。查询接口沿现有授权，不受来源撤回抹除。

| 接口 | 输入/返回与错误 |
| --- | --- |
| POST /data/source-versions | 完整声明、units/reference、有效期及保留政策；返回不可变 source_version_id/hash、qualification=UNKNOWN。 |
| POST /data/source-versions/{id}/withdraw、/restore | expected_event_id + reason；追加事件，无隐式旧 run 恢复。 |
| POST /data/paged-runs | Idempotency-Key；source_version_id、name、scope/start/end、parent_dataset_id（可空）、完整 pages、预算。返回 run 及 next_sequence=0、confirmed_cursor。 |
| GET /data/paged-runs、/{id} | 状态、固定计划/hash、确认游标、尝试/逻辑计数、发布收据、当前资格；接收完成不显示为已发布。 |
| POST /data/paged-runs/{id}/pages/{sequence} | 固定 cursor、format、content_base64；请求身份=run+sequence+规范字段+原始 bytes hash，不接受任意服务器路径。返回不可变 receipt。 |
| GET /data/paged-runs/{id}/pages/{sequence} | 已接受 receipt；404 表示尚无提交事实，不自动换 run/键。 |
| POST /data/paged-runs/{id}/publish | 固定 publish_identity 请求摘要，返回 dataset 和 durable receipt；结果未知时查询同一 run。 |
| POST /data/paged-runs/{id}/cancel、/resume | expected_state/hash、reason；取消终态，不允许 resume；WAITING 显式续作须原预算未耗尽且资格仍有效，禁止自动重置计数。 |

错误：同键异请求/乱序/版本冲突 409；不合法字节、单位、行、清单 422；角色不足 403；资源/平台保护不可用 503；对象缺失 404。新完整错误码可由 root 统一，但不得以 HTTP 200 表示发布失败。

计划冻结：1–64 页；sequence 为连续 0..N-1；每页固定 input_cursor、next_cursor、raw_sha256、declared_rows、format、is_last；初始 cursor 固定非空值，末页 next_cursor=null；仅末页 is_last=true；中间 cursor 严格串接且不重复。pages hash 包含所有字段。累计 rows≤100000（沿既有 MAX_ROWS）；页文件≤5MiB（沿原件上限）；整 run 原件预算建议≤32MiB，内存解析总预算见第8节。人工单文件是 N=1，不捏造供应商分页语义。

创建时保存期望总输入摘要=规范完整页清单 hash（不能称所有原始字节拼接 hash）。接收齐后另计算有序页原件 hash 列表摘要及规范化事实摘要。不能仅相信客户端末页标志。body 不接受源码/模块/URL。

## 4. 独审门1：先查收据，再判当前资格

页写入和 publish 都先解析规范请求身份，查询既有 receipt：同键异 hash 立即冲突；同键同 hash 验证完整历史链并返回历史成功，附 current_eligibility；后来的撤回/到期不能令原来已接受的事实消失。只有没有 receipt 的新动作进入资格检查。

每次 HTTP 重试持久累计 physical_attempts，已接受行累计只在首次 receipt 事务增加。原预算用尽后仍允许只读 GET 和同 receipt 的幂等返回；它们不得再解码、写原件或消耗数据处理预算。入口被中间件拒绝的畸形请求由现有审计记录，不冒称进入了 run 尝试计数。

物理尝试与处理额度分开：max_attempts 默认 3×页数+4，最多196；accepted_rows/page_count/raw_bytes 不因重复加算。attempt STARTED 在处理前短事务提交并预留一次处理额；失败更新 REJECTED；崩溃遗留 STARTED 视作 INTERRUPTED，额不退还。同一 receipt 重放可记录 REPLAYED 但不扣新的处理额。不能通过 cancel/new key 绕过同一 run 已用额。外部成本没有调用记 NOT_APPLICABLE；未知提供商成本 UNKNOWN，禁止显示已结算零。

## 5. 独审门2和3：锁序、发布线性化与恢复

同步写接口使用 coordinated_mutation；锁序固定：storage_coordinator → account_coordinator 本地文件锁 → business.sqlite BEGIN IMMEDIATE → artifact_publication.sqlite（需要时）。若调用通用 recover_publications，其现有顺序 business→research_catalog→artifact journal 保持；不能持有 journal 写事务再获取 business/admission。read-only SQLite 读取不代替该写序列。

| 操作 | 线性化点与恢复 |
| --- | --- |
| 来源/祖先撤回 | 同 admission 锁内追加 business 事件并提交。 |
| 页接收 | 解码前检查、持久 reserve；解码后重新 admission+business 检查 source event/version、expiry、parent active、run state/sequence。插入 receipt 与推进 cursor **同次 business commit**。撤回先提交则页不可接受；页先提交则是可读历史事实。 |
| 发布准备 | admission 锁内查既有 receipt/intent。完整验证所有页链、raw/normalized hashes、parent；同一 business 外事务内调用 publish_dataset 并写 run 的不可变 publication intent、dataset_id、完整 lineage。publish_dataset 内的 business 保存点不能被当作独立成功。 |
| 发布成功 | business 提交域与 intent 是准入线性化点；after_commit 完成 journal 发布/域激活后，再同锁验证 publication 并写最终 run receipt、水位线。锁保持到操作返回。 |
| 崩溃恢复 | 已存在 intent/域对象时只恢复这个 publication 并补 receipt；不重新解码成新 dataset，不新建第二个 publication。通用 artifact recovery 恢复域已提交事实不授新执行资格。来源随后撤回时仍可补历史 receipt，current_eligibility=BLOCKED。 |

publish_identity = digest(schema版本、run_id、source_version/hash、计划hash、reference hash、converter hash、parent id/hash、有序每页receipt hash、规范化事实hash)。该身份存入 dataset normalization/分页血缘与 run intent。不能以随机 publication_id 充当调用请求身份。为避免现有 `normalization_lineage` 验证器强制单 raw_file_id，新增 `paged_ingestion_lineage` 并在 get_dataset_manifest/load_rows/replay export 中显式验证；不可塞入旧字段绕过现有验证。

现有 publish_dataset 内容 identity 可包含显式新增血缘参数；root 需新增此受控参数并纳入 content_sha，不能仅事后修改 metadata。content_rows_sha（去 received_at、来源声明）仅供业务对比；fact_sha/run identity 保留来源/接收事实。**本包不要求跨来源共享同一 dataset**：宁可各来源分别发布完整血缘的 dataset，也不能去重丢失来源或接收时间。底层原始 bytes 可按 SHA 复用。

若崩溃在 business 提交之前：run 无已提交 intent；journal orphan 由现有恢复隔离，不能消费其文件。重试可重新 stage，但保留失败记录。若 journal PUBLISHED 但 run receipt 缺：核实 dataset owner intent/ref、manifest、文件hash与run身份后补关联。若域意图/文件缺失或不一致：INTEGRITY_FAILED，禁止按同名文件猜成功。

不得在新 run 发布恢复时以内部交易 STOP 阻止历史证据恢复。STOP 的原有交易/账户作用域不扩大至普通数据研究；数据新动作由来源撤回、run cancellation、维护/容量/发行绑定门禁阻止。所有实盘开关保持关闭。

必须实际多进程验证撤回先于/后于页commit、发布business commit后/receipt前崩溃、双publish并发。线程测试不能证明文件锁跨进程有效。Windows 仍未验证。

## 6. 独审门4：更正与两个水位线

单 source_version+scope 维护发布 head；新 run 可固定 parent_dataset_id/hash。发布时 CAS 当前 head==固定 parent；分叉并发只有一个赢，另一个 VERSION_CONFLICT 并保留原件/页，不自动改 parent。

业务身份固定 `(reference_version_id, instrument_id, session_scope, date)`；兼容现有 DailyBar 的 `(symbol,date,revision)`，先绑定 reference 校验 symbol/instrument 映射，禁止跨reference/来源隐式合并。parent 全修订行与新增行合并、保持父行原始 ingested_at；仅新行使用对应页服务端 received_at。

- 相同业务键+revision+相同业务内容：不增加业务版本，保留接收尝试/重复判定；不覆盖历史 received_at。
- 相同业务键+revision+不同内容：冲突隔离；不可 last-write-wins。
- 新 revision 必须为父链该键 max_revision+1，且 available_at 严格晚于前修订；相同/倒退/缺失时刻拒绝。新键 revision=1。无父链历史证明时不得宣称可靠原始历史重放。
- 未来 available_at 晚于本次 received_at 不符合现有 canonical_rows，拒绝。同run内每键修订按序检查，不按文件名或收到顺序推测优先级。
- 父数据和新行总量仍≤MAX_ROWS；超限明确拒绝，不能悄悄截断。delta 行集/hash 与 parent 引用纳入血缘。

coverage_watermark 是 source_version/scope 上已完整发布的声明区间/最后完整区间身份，不等于授权交易日覆盖。只有与既有 coverage 连续（按已固定范围协议）且所有计划页完成的新增覆盖run可推进；不能以最大date猜没有缺口。correction_watermark 是追加更正publish身份/序号，允许更正旧日而不改变最新coverage。更正不能倒退 coverage；未收齐/失败/取消两者都不推进。

PIT沿 load_rows：historical 按 available_at；replay 同时按 ingested_at（以及 reference 可用/接收时刻）。旧研究绑定旧 dataset/hash，不重写，不自动重算。治理撤回叠加当前资格，历史只按现有 allow_withdrawn/导出核验政策读取。

## 7. 独审门5：页清单、暂停和持久预算

READY 仅当全部计划页唯一 receipt 完整、游标链一致、行数/总hash通过；RECEIVING 的 confirmed_cursor 仅表示已提交页前缀。WAITING 是处理额度/资源暂不可继续；剩余额度不足不得 resume 清零。FAILED（完整性/不可恢复合同错误）与 CANCELLED 是终态，需新计划才能新run，但旧记录必须保留；新run不能冒充原run恢复。

页接收过程中若取消先提交，后续二次检查不得 commit receipt；若页先提交，取消保留已接受receipt。完整原件已写但receipt尚未提交的孤立 bytes/attempt 不能消费，显示失败/未引用，不能自动清理。manifest固定后不能删页、替换source或修改预算来“补齐”；重启后继续读原计划。

父链、页内容和标准化血缘须进入离线导出核验。重新算所有公开 hash 但换来源/删页仍应被固定 run/发布身份、原已保存receipt/manifest阻止；**无外部签名的自包含离线包不能证明对恶意全面重写的独立真实性**，报告须区分内部一致性核验与对本地已锚定事实比对，不能承诺密码学来源认证。

## 8. 受限 Parquet 原件解码

复用 pyarrow19.0.1，不新增依赖。RawUpload format 扩展 parquet；下载仍返回原bytes，旧CSV/JSON行为不变。必须用独立子进程解码不可信Parquet，而非API进程直接 pq.read_table。

实施冻结建议限值（为本地人工日线入口的保守工程限制，非真实数据覆盖承诺）：文件5MiB；footer长度1MiB（读取末8字节前先检查文件大小/PAR1），字段≤32、row groups≤128、总行≤100000、batch≤1024、单字符串UTF-8≤4096B、累计解码标量/输出≤32MiB。只允许现有 DailyBar原始字段+amount及unit字段；拒绝重复列名、未知列、嵌套/list/map/struct、扩展类型、binary/object、非有限float。价格/金额不接受二进制float，允许有限Decimal128/64-bit整数/严格字符串；时间/日期使用明确字符串或显式转换到现有ISO契约且不猜时区。

metadata/schema解析也在子进程；禁用 Arrow扩展自动加载，不启用pickle/任意反序列化；传入固定文件描述/固定服务端路径，不接受用户参数作为模块/脚本。子进程环境禁用网络入口（不声称仅无网络代码等于OS网络隔离）、限制Arrow线程，并在import pyarrow前建立OS资源限制。

Linux建议 RLIMIT_AS=1GiB、CPU=10秒、父进程wall timeout=15秒、输出文件≤32MiB；这是起始上限需定向黄金验证正常锁定依赖可在其中启动。若 pyarrow 基础虚拟内存超过该限值，不可直接把门槛调高掩盖，应记录实测并由root冻结有依据限值。进程退出/超时/超限均返回明确错误、保留原件及失败attempt，无partial snapshot。

Windows须具有实际可用且验过的Job Object等硬限制才启用该不可信Parquet解码路径；本环境不能验其实现。未支持保护的平台应503拒绝Parquet，CSV/JSON既有受限入口继续可用。不能把“上传5MiB”说成“解码内存5MiB”，也不能仅靠metadata uncompressed_size保证硬上限。

## 9. root审定与实施验收

本文件关闭五项草案歧义的设计选择，但不是独立审查通过证据。root先审定API、schema6迁移、限值、文件所有权；独审确认锁序/恢复/PIT后可进入产品实现。所有原件/失败证据保全，当前清理专项批准不授权本模块删除任何历史目录。

验收黄金至少含：两格式同业务内容但保留各自接收事实；三页第二页提交响应丢失后真实进程重启；第三页乱序/异hash；publish提交后丢receipt；撤回后读已提交receipt但禁新页；同日旧修订与新修订按historical/replay分别手算；父head分叉；限额重启不清零；压缩小解码大/异常footer/扩展类型/超时；固定研究→报告→下载→锚定核验。最终冻结代码及元数据后单次全适用回归，浏览器/隔离包，分版本证据不拼接冒充一次全集。

当前仅本合同写入，无产品变更、无测试、无服务启动、无删除。等待root完成容量专项核验并确认双挂载门槛后再运行获准验证。


## root最终内部语义审定（09:30 UTC）

- 收据重放允许有界Base64解码和原始字节hash比对；禁止再次Parquet解码/规范化或增加逻辑行。security保持actor+transport key+path/body固定摘要登记，PENDING与完成状态均进入精准新接口的域收据核验，避免通用缓存阻止崩溃恢复。来源治理旧请求先查不可变历史事件；run键包含actor。
- run_kind固定INITIAL/EXTEND/CORRECTION。INITIAL无父且scope无head；EXTEND起点必须为旧coverage末日加1自然日，末日不早于起点；CORRECTION区间在旧coverage内且仅已有业务键，不推进coverage，只追加correction_seq。coverage表示声明自然日范围，不等于真实交易日齐备。
- 新paged输入沿原封存研究守卫拒绝research_bound全行复核，不能借新字段名读取封存区间。固定普通规则研究可按新离线包核验完整修订与报告；旧unified包无修订守卫不删除。
- 开发bootstrap沿历史实际PRAGMA user_version=0，加settings中的daily_page_ingestion_schema_initialized持久marker；有marker或非0版本仅验证，不补空。managed正式发行才经注册5→6迁移；无隐式旧库升级，也不伪称dev PRAGMA已为6。受管回退仍保留later branch并恢复经验证备份，不新增逆DROP。
- 新数据来源撤回或声明到期经dataset active守卫阻止新研究；allow_withdrawn仅用于明确历史审计，不恢复当前资格。
- Parquet锁定依赖启动探针已确认导入前1GiB AS硬限可正常加载。Windows保护仍未验证，该格式在未支持平台拒绝，非OS网络隔离。

上述审定关闭草案设计歧义，但实际故障/PIT/浏览器/完整发布验收仍须证据。不得把定向通过拼成最终单次全集。
