# CONT50 数据模型与分页恢复设计草案

范围：低占用设计，不是已实施API/schema，待非作者复核后冻结。只使用已有日线字段；真实行情授权UNKNOWN。无新增依赖/测试/服务/删除。

## 一个数据权威

复用现有原件、normalization、不可变snapshot、quarantine、withdrawal和load_rows。新增表/对象只登记接收过程与发布关联，不把页收据变为第二套DailyBar真相。旧/data/ingestion-runs同步兼容接口不静默更换响应；新增版本化接口或显式kind，迁移版本须由root统一确定。

SourceVersion不可变：source_id/version、mode=SYNTHETIC_PAGED或MANUAL_FILE、声明用途/许可证据hash/有效期/历史保留规则、字段映射与单位版本、available-time政策、频率/范围。credential仅预留引用，本包不收密钥、不接网络。声明已登记不等于许可已核验，独立qualification始终UNKNOWN，除非未来有真实核验依据。

IngestionRun：run_id、source_version/hash、requested_range、固定页清单hash、原输入总体hash、规范化版本、business_key_version、idempotency_key/request_hash、状态、confirmed_sequence/cursor、row/request/retry计数及预算、created_at/finished_at、error_code、published_snapshot_id。序号从0开始；不接受客户端推进cursor。状态限定DRAFT/RECEIVING/WAITING/READY_TO_PUBLISH/PUBLISHING/PUBLISHED/FAILED/CANCELLED；UNKNOWN响应只是客户端观测，不创建第二个业务run。

PageReceipt：run_id、sequence、input_cursor、next_cursor、raw_sha256/原件路径、declared_rows/accepted/rejected、normalized_sha256、received_at（服务端）、请求摘要/返回收据。unique(run_id,sequence)，unique(run_id,input_cursor)；同键同bytes复用，同键异bytes拒绝，旧请求使用原键查询。不把未知供应商调用成本写0；合成执行单列本地计数。

## 提交与恢复不变量

1. 原字节先排他写临时文件并fsync/hash；临时文件不是可消费快照。页事务核对run状态/source版本/预算/预期sequence，再登记原件引用和receipt，同时推进confirmed_cursor。失败不推进游标；保留孤立原件并显示未引用，不自动清理。
2. 页响应丢失后按原run+sequence查receipt；不换run/新键盲重做。乱序拒绝并返回当前确认序号。页数/末页标记必须与事前固定合成页清单一致；缺页不得READY。该固定清单是合成/人工协议，不声称适合所有真实供应商游标。
3. run单写协调/事务CAS；STOP、撤回/声明过期在接受页和发布前重检。不能在授权状态变化后仅凭旧页面缓存继续。取消持久，恢复不自动解除。
4. 只在完整页集合和全部输入hash/标准化内容核验后调用现有不可变发布器。以run绑定的发布身份幂等，发布成功但run收据未落盘时，恢复先查询发布协议既有收据/清单并验身份，再补run关联；不直接重发也不把任意文件当成功。具体跨库原子边界需基于artifact publication现有实现设计并审查，未实现前不得声称解决。
5. 确认游标是接收进度；published_watermark只在权威快照发布成功时推进。水位线按source_version和范围版本化，缺页/失败/取消不推进；不得把接收到页等同已发布。

## 更正、业务键与PIT

本包继承既有永久证券/现有日线会话契约，显式固定业务键版本；不凭一个symbol/date丢弃永久身份/来源/会话信息。规范化摘要分两层：业务内容摘要不含接收时刻，事实摘要含服务端接收和来源/修订。重复同内容可复用标准快照但必须保留每次接收尝试；不得借去重回填最初接收时间。

同业务键同版本不同内容为冲突隔离，不能last-write-wins。更正需parent_snapshot、revision_id、revision_available_at、received_at和原因/原件；缺修订可得时刻返回UNKNOWN/拒绝宣称可靠历史。历史查询以修订当时available_at过滤，replay还过滤服务端received_at；今天补数据不修改旧实际运行输入。权威版本选择只用冻结的修订顺序/可用时间规则，不用新文件名猜优先级。

新快照有parent与变更行集合及影响清单，旧报告保留且不自动重跑。来源撤回状态和历史可读政策按现有治理事实显示，离线历史核验不恢复当前执行资格。

## Parquet有界解码

复用锁定pyarrow。先限制原始文件字节、footer metadata字节、列数/允许列名、行组数/声明行数、每列类型和嵌套/扩展类型；只允许固定标量映射，禁止对象/任意扩展反序列化。按小批次逐行组读取，累积解码字节/行数及字符串长度，触限终止并保留原件失败记录。仅凭footer的uncompressed_size不能证明内存硬上限；实际隔离解码进程的资源限制需实现和验证。上传限制、解码计量和OS资源保护分别验收；不能把上传8MiB等同解码8MiB。具体数值在黄金样本与资源预算审查后冻结，不无依据预填。

## 下一步与停止门

先独审以上身份、时钟、发布恢复边界；再确定共享schema迁移/API输入输出、受限解码进程及allowed_paths。当前只授权规划目录，不启动测试。定向预案workspace2MiB/tmp256MiB仍需每挂载重测；最终全包必须先解决容量，不因小测试能跑就声称可完整验收。以上全部属于待实现设计，不变更v49已发布事实。

## 独审发现与冻结门（本次未实现）

以下五项是进入源码实施前的必闭内部门：

- 已提交receipt查询必须先于当前运行资格判断；同键异请求仍拒绝。后续撤回不抹去已发布事实，补run关联只恢复既有事实，不授新资格。
- 复用现有storage coordinator与artifact publication锁序，必须逐调用点核清跨库撤回/发布线性化点；不能以“事务重检”一句话宣称无竞态。尚待最终锁序表和真实进程反例。
- 固定run→publication request identity→snapshot关系；内容载体可去重，来源、许可声明、接收事实不可因内容相同合并或丢失。
- 修订唯一序列、分叉parent、相同可得时刻与倒退/缺失时刻必须有显式拒绝或隔离规则；旧区间更正进度与最新完整采集范围水位线分开，禁止互相倒退/推进。
- 页清单绑定序号、raw hash、行数、末页与完整cursor链；逻辑接受、物理重试、拒绝尝试分别持久计数，崩溃不归零，同receipt重试不重复accepted rows；限流/取消续作规则待定稿。

交易STOP不擅自扩大成所有研究/数据接收禁令；停止作用域必须列API矩阵。Parquet子进程内存/时间硬限额仍待实现验证。以上评审说明设计尚未冻结，没有分页恢复产品已完成的结论。
