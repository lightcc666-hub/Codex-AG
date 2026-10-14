# CONT36 独立预注册

独立QA `/root/final_qa`；依据CONTRACT、AGENTS和v35代码，尚未运行。使用既有独立5→7日期合成cash黄金夹具，由实际执行器生成样本不足，避免手工宣称真实策略失败；TestClient/SQLite验证，不启动服务。

1. 原record、原错误、INCONCLUSIVE、UNKNOWN预算逐字节/逐字段不变，追加实体OPERATOR_DECLARATION。
2. owner可写，researcher/viewer/evaluator/两worker不可写；读权限与旧失败记录一致。
3. 同key同内容head变化后仍返回原实体，不同内容409；原head并发两声明只有一个成功，另一CAS409，无两次追加。
4. 空白字段、错误确认、缺key/超长key、0/9引用、重复引用、不存在批次、错误manifest摘要、外链字段拒绝；拒绝不增加修订。
5. 固定batch引用仅证明身份，不证明陈述；人工ANNOTATED不升级UNVERIFIED，不改机器证据，也不访问行情或永久保留集。
6. DISPUTED后旧approve与原runs均阻断；结束异议的ANNOTATED不恢复旧批准，仍需原样本证据和新显式批准；无新增数据仍阻断。
7. 任何新修订改变绑定；对已有job不取消、不新增任务、不修改终态。
8. 完整链核验原base、递增sequence、previous、payload摘要及冗余索引字段；修改索引/断链/删中间/跨failure注入均拒绝，哪怕重算payload摘要。
9. 不可变触发器禁止UPDATE/DELETE；有marker全表丢失启动拒绝而非空建；迁移4→5严格核相关来源，失败无版本前移/半表。

危险细节：历史key重放也应核现存链，不能返回掩盖损坏的旧实体；source schema兼容不代表全库内容认证；HTTP幂等UNKNOWN边界单独保留；32次家族上限与原UNKNOWN不能受声明影响。两条原需求保持partial，人工注释不作为新增真实交易数据/收益/前向证据。
