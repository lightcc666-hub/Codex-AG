# CONT37 / v0.37：文档检查点存储诊断

基线 c6092bc354a9ed47d51cd29aebe939c3c436350a。RQ-E052（PRD系统恢复先核对后继续），范围仍partial。已有CONT32检查点和owner resume不重造。本次新增失败定位、分类和历史；不新增容量探测、清理、自动重发、自动恢复或schema迁移。

## 字段与操作

内部完成请求兼容新增 `document_diagnostic`，仅document_parse/document_translate且error非空、result为空可提交。诊断模型严格拒绝额外字段：
- version固定1；stage为CHECKPOINT_READ或CHECKPOINT_WRITE。
- unit_key可空；read必须空，write为既有逻辑单元key（最多80字、只允许实际已登记键形状）。
- code为既定安全错误码白名单（模型模块明列）。已知码依据API响应HTTP状态与error.code匹配；不保存任意响应正文、错误message、URL、headers、原文或凭据。
- binding_sha256可空或64位小写hex；load成功后才可携带。
- outcome固定UNKNOWN；authority固定WORKER_OBSERVATION。即便收到容量拒绝也不声称目标单元必未提交，跨库提交和应答丢失必须读回。

worker transport将检查点read/write的HTTPStatusError/TransportError转安全CheckpointFailure，代码白名单对应中文安全提示；未知正文仅API_REJECTED，连接异常仅TRANSPORT_UNKNOWN。load/save不自动重试、不自动重查或修改原前缀。

API接收有效租约后，将诊断同FAILED/CANCELLED及attempt/fence一起追加到既有job_events的DOCUMENT_STORAGE_DIAGNOSTIC；状态与事件同business事务提交。read GET `/jobs/{id}/document-diagnostics` 返回 `{job_id,items}`，items按seq递增，每项 `{seq,at,attempt,fence,diagnostic}`，仅文档两类任务，原事件历史保留。该接口不读原文/检查点正文，不写业务，不改变原resume。最多三次任务尝试，不新增无限日志。

界面在原“文档检查点与恢复”显示独立“存储故障历史”：每次尝试的阶段/单元/分类、写入结果未知及核对建议；与现有实时检查点摘要并列，明确读取前缀不证明可写容量。无历史仅说明尚无已持久诊断，不能判定无故障。仍调用原owner resume，保留旧错误事件、attempt/fence、预算UNKNOWN和STOP。

## API存储分类

`document_checkpoints._storage_error`按SQLite基础错误码分类FULL(507)、BUSY/LOCKED(503)、READONLY(503)、IOERR/其它不可用(503)；OSError按ENOSPC(507)、EDQUOT(507)、EACCES/EPERM(503)，不靠任意包含full字符串猜测。仅兼容明确的旧注入标准错误文本。原迁移缺失检查保持。分类用于说明，禁止自动清理或断言用户磁盘物理已满。

## 验收与边界

四轮：1最小安全传输/存储/显示；2独立错误输入、租约、未知、历史和权限反例；3隔离SQLite实际容量上限和恢复后原resume真实用户链，完结写失败诚实不宣称FAILED；4最终冻结后单次全后端、前端、浏览器、工程包与独立证据核验。实际容量上限必须作用于执行写入的连接，禁填共享磁盘，无新增产品PRAGMA接口。可以测试注入连接工厂，但必须实际由SQLite拒写，区别于抛异常注入。对business也不可写的场景只验证拒绝/未知，不宣称全盘恢复。

最终发布失败/解析器源文件I/O/宿主容量测量不在本切片，不伪装成已实现。Windows、真实接口、策略和前向观察另列；实盘关闭。浏览器时钟诊断最多两次独立真实运行，按版本留原失败与不可复现事实，不因重跑通过关闭根因。

## 目录互斥

root：API jobs集成/分类、共享契约、browser/真实容量/最终发布。
revision_api：新apps/api/document_diagnostics.py（模型、白名单、只读历史helper）、services/worker/document_checkpoints.py及main.py、tests/test_cont37_transport.py。
revision_ui：apps/web/src/DocumentCheckpoints.tsx与独立新展示组件；不改api.ts或构建配置。
final_qa：tests/test_cont37_independent.py、review；不启动真实服务。
clock_diagnostic：docs/continuation/cont37/evidence/clock-*与review/clock-diagnosis.md；限时独占真实服务实验，完结后交回root。

补充冻结：新历史只返回严格验证后的模型，坏event明确409而不透传detail/旧error。unit/binding只为worker观察，不证明实际提交；API完成拒绝parse/translation单元类型不匹配。有效租约下即使取消也记录诊断而状态仍CANCELLED；陈旧完成不写事件。

## 经05:48 UTC后续指令追加的有限性能修正

保留两次原始诊断（一次FAIL、一次PASS），原v36超时根因仍未完全确定。针对实际测得的关闭详情仍有2337万JSON字符的开销，补充RQ-E045的控制页资源使用子项，不宣称全资源隔离或P95目标闭合。

GET `/jobs?summary=true`兼容新增只读投影：只选id/kind/status/created_at/updated_at/attempt/fence/worker/lease_until/cancel_requested/error，不选payload/result、不解码外部结果；cancel_requested仍bool，返回`{items,projection:'summary'}`。不提供该参数的原接口及单job读取保持完整既有权限/保留集限制。

风控任务列表和总览只读该摘要；失败原因与状态仍可核查。完整“详情”在用户展开时单独GET原 `/jobs/{id}`，明确加载/失败显示，不截断结果、不清历史、不改变任务。关闭时卸载巨大JSON节点；重新打开重新读取，不能把摘要冒充完整详情。只修改任务列表详情，不普遍改所有JsonDetails组件。

实际修正验收与原两次诊断预算分开：对相同历史合成runtime做一次修正后的有界验证，验证摘要轮询无结果展开、关闭详情DOM体积下降；展开最大任务的JSON必须与原单job API内容完整深度相等，关闭释放且错误/状态保留，时钟原12秒配置仍不放宽。此证明移除已知隐式渲染/传输负载，不证明首次超时唯一原因或任何环境的硬延迟保证。
