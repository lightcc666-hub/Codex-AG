# CONT36 独立验收：PASS（限定工程切片）

独立审查者 `/root/final_qa`，不是本轮产品实现生成者。已实际运行只读 `final-readback.py`，结果 `final-evidence-verification.json` 顶层PASS。原过程审查全文保存为 `acceptance-before-final.md`。最终审查不启动测试或服务、不改源码或根payload。

## 最终冻结证据

308文件源码SHA256 `c384e26f26de43ab28d6bb333eda245044e34a7873d6c3a5f0f2c7a4e738d201`；当前源码清单、依赖锁、五份最终记录、各记录声明输入和日志摘要全部独立check_record PASS。VERSION/RELEASE/README/Plan冻结摘要一致，最终完整后端明确包含VERSION/RELEASE输入，不能仅核源码漏过元数据。

| evidence/round-4记录 | 实际结果 |
|---|---|
| final-backend.json/xml/log | 单次完整后端2257通过，0失败/错误/跳过；pytest876.59秒，wrapper877.977秒 |
| final-frontend-observed.json/log | 前端10通过 |
| final-build-observed.json/log | 生产构建通过，5.901秒；主包体积提示保留 |
| final-browser-observed.json/log | 33脚本、142个flow groups全部通过，344.369秒；生命周期进程记录删除、端口关闭均确认 |
| final-package-observed.json/log | 隔离工程包真实迁移/候选HTTP/worker启动停止通过，96.011秒，包含真实安静期等待 |

2257份JUnit testcase中实际包含30项CONT36独立反例及2项真实提交崩溃窗口，绝不把子集另加或把历史失败与定向修复拼接成全量通过。两条warning为依赖弃用与故意重复ZIP夹具，不存在跳过失败项。

最终observed ZIP共196个payload，与manifest摘要、长度及当前工作区逐一一致。archive SHA256 `82283a5eb8fbe8f0774bbe7723c7d7ecfe382aa0f23e6686560b91979b6b390b`；manifest SHA256 `368650c146359250a9655bf8582ad5b872ae255beca185270ea4c7a523c9945e`。trusted=false如实保留，内容一致不冒充外部签名认证。演练是合成旧schema而非用户生产迁移；business4→5/catalog2，保留旧失败、UNKNOWN、STOP，实际候选HTTP及worker启动停止成立。为满足既有RECENT_WORKER门禁按真实last_seen等待90秒安静期，未篡改心跳或删除事实。源事实比较的排除和新增备份目录以package-result-observed.json为准，不声称所有源物理文件完全不变。

## 用户能力与关键审查

owner可为已有本地batch失败追加归因、适用范围、理由和固定清单引用。每条标记OPERATOR_DECLARATION，原机器原因、结论、核验等级、UNKNOWN和任务不变。引用只证明固定batch工件身份，不能证明人工陈述正确，不读取行情或永久保留集作为修订证据。

追加由原business事务协调，expected_head CAS和持久请求摘要共同防止丢更新与重复追加。同key相同内容在后续head变化后返回原实体，不同内容409。链验证原base、连续序号、previous、payload摘要和索引字段，且读取前检查全表路由及孤儿，防止索引漂移让DISPUTED静默消失。10000条上限为保守容量；没有高吞吐能力证明。触发器拒绝UPDATE/DELETE，legacy有marker缺表拒绝空建，4→5严格核来源后才前移版本；schema检查不冒充全库业务内容认证。

DISPUTED暂停同族新审批及原runs新入队；ANNOTATED可结束人工异议，但不会恢复旧批准，仍需原样本、协议、保留集、预算约束和新的明确批准。没有新增数据或原UNVERIFIED均不能通过声明洗白。已有job不取消或重做；v35没有任何修订的历史批准保持兼容，真实旧格式夹具已通过原runs消费验证。一旦修订存在，绑定所有相关head。

独立权限、并发、篡改、未知保留和升级兼容反例实际通过。提交前/后os._exit71/72证据实际通过并包含在最终完整回归；前提交无修订，后提交仅一条可GET确认，原record/预算/job数不变。通用HTTP幂等缓存仍是不同事务，响应未知时同key可能409 UNKNOWN，需要先查询，不声称自动同key重试保证成功。UI轮询不静默更新草稿head，明确采用新head再确认；结果不明时停写，不能换键盲重发。

## 缺陷、历史和未定原因

最初独立27通过1失败发现failure_id索引移走漏检，已修复且原反例保留。29项修复重验和30项最终契约子集分别保存，不计作额外完整回归。真实用户链首次可访问名问题、包helper导入路径错误、RECENT_WORKER正确拒绝的原件也保留。

首次完整浏览器在CONT33轮询12秒超时，其余前序脚本成功，但整个该次仍失败；日志不改写、不拿前序成功拼接验收。复制失败合成runtime后的诊断及本次完整observed浏览器均在原12秒门槛通过。只增加网络/DOM/失败截图观测，没有改产品或放宽断言。本次观测fault后4.545秒发起poll、4.643秒响应头、7.467秒请求完成，body为RECOVERY_REQUIRED；响应头200不等于UI已消费。但首次超时根因仍未确定，属于保留的可靠性调查项，不得写成“已修复时钟产品bug”。本次有界验收PASS不能证明从不超时。

只读机器核验CONT34六份2170通过2失败/定向修复、CONT35六份2204通过1失败/修复以及扩展浏览器十份、CONT36登记16份开发失败/诊断原件SHA均保持。部分清单有重叠，不把保存文件数称独立测试数。原始交付RELEASE和既有git历史独立保存；根RELEASE为当前候选元数据，现行指针及版本更新符合README/发布包契约。SEE_FINAL_ACCEPTANCE_EVIDENCE引用最终包外审查而非提前通过，详见metadata-semantics.md。

## 需求与发布边界

本切片推进人工归因可追加修订和异议治理；RQ-E070与RQ-R45仍partial，234条保持17 implemented /185 partial /27 not_implemented /5 blocked。通用失败类别、自动真实性归因、跨执行族检索等缺口未关闭。没有新增整条implemented，也不代表全部PRD完成。

Linux合成/离线工程验收与Windows、真实外部接口、策略效果、真实行情及前向观察分开。后者没有本轮通过证据；实盘和自动业务恢复保持关闭。本PASS仅支持CONT36限定研究工程版本同步，非生产准入。
