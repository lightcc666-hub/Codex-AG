# CONT-05 冻结版本独立核心验收

实际独立复核者：`/root/baseline_review`，业务实现者`/root`，UI实现者`/root/reference_ui`，过程文档作者`/root/diagnostics`。本评审由真实独立代理依据自己的反例、当前运行和源码完成，不是实现者代填。

## 版本与实际证据

冻结source_sha256：`e8c3605d4f8816ac68712b420e7e21557e70b30afd908314cdcb0b085fc9d641`。本代理第4轮实际执行42项独立E014探针：42 passed、1第三方废弃警告，1.94秒；记录/JUnit/log为 `review/evidence/round-4/independent-errors.*`。

本代理还实际执行只读`review/current_checks.py`，第4轮`independent-current-checks.json`和log：对比CONT04冻结源清单，恰有11项业务/测试/脚本变更，前后SHA均与source-ownership.json一致；四个实际合同满足原schema必需字段；五个当前后端/前端/build/legacy/engineering记录均PASS；E041三个具体用例在本轮JUnit真实通过；既有26个回归映射匹配；原交付ZIP仍为`e0f5aeb5821051bc9a2ad3e7f2602b86a56b862698ae852b858d949cf53dfa1e`。此检查独立运行，不以作者列出的变化清单代替实际前后比较。

复核当前实现者证据：全量554 passed（34.38秒），frontend-tests 9 passed、build通过，managed-browser共28条流程通过。check_record均PASS、当前source一致。实际错误UI四条为404/422/403/401：真实backend响应，页面呈现对应服务request_id、失败范围、可继续操作和安全字段详情，无page_errors。浏览器回归同时保留原11+reference4+raw6+evidence3路径。旧compatibility-attribution-old记录无效且不被本评审批准；正式legacy记录区分probe_author与executed_by，当前执行者是root而非冒称本代理执行。

## 缺陷复核

初始22 failed日志保留，但部分探针被测试app的SPA fallback抢先匹配，**不是22个产品缺陷**。本代理已修正测试路由夹具并记录原因。后续可复现产品反例是中文无分隔符绝对路径泄露，以及已知synthetic access token在code/task_id/run_id/details.code/details.field回显（合计6个失败用例）。实现者统一限制公开字符串，任意slash/backslash消息采用安全替代，结构化字段也检查已知令牌；原失败断言保持。最后追加单组件绝对路径422/503检查首次通过，未伪造成先红后绿。完整经过和真实日志见error-contract-review.md、sanitizer-adversarial.log、structured-secrets.log、repaired40.log与最终42项证据。

## 精确需求结论

|需求|当前独立结论与依据|
|---|---|
|RQ-E014|**通过当前产品HTTP/API与界面范围验收。** 状态400/401/403/404/405/409/422/429/503和意外500统一载荷；畸形JSON400、约束422；inner/outer/header request_id一致，重放错误使用当前ID；中文message/next_action、resource_scope、安全字段与任务ID、必要数值Retry-After；路由/验证/Host/中间件SQLite/意外异常均不透原堆栈/路径/已知令牌/认证头。未知写入仍PENDING，重试409且已提交副作用仅一次；前端保留原键并展示可继续范围。所有未开发外部适配器不在这次HTTP范围中。|
|RQ-E019|**维持当前工程流程完成。** 既有三项冲突条款/授权边界未被错误契约改变，当前工程检查及原实际语义复核继续有效；没有以文档扩大权限或隐藏范围。|
|RQ-E021|**接受当前续开发工作机制，允许维持implemented。** root实际按后端、UI、独立QA、过程文档四个工作包分配所有权、风险、共享契约和依赖。真实四个身份/返回信息与交接记录吻合；任务合同明确其生成时间不是原spawn时刻，不把现在文件当过去发生证明。本条批准当前机制，不认证全部历史派工时序。|
|RQ-E022|**接受当前能力检查与真实协作机制，允许维持implemented。** 本代理独立上下文、实际消息/状态返回及自己的执行证据存在；当前工具确有四个独立身份。不曾发生的降级没有伪造，顺序角色自审未冒充独立审查。文件所有权是协作纪律，不借此宣称E025硬沙箱。|
|RQ-E028|**接受当前无Git替代隔离路径，允许维持implemented。** 项目实际无.git，路径所有权明确；11项前后源变化逐项匹配，根共享文件由root管理，App.tsx两处跨域协调在双方任务记录中明确。QA只改拥有的测试/本目录；原ZIP与CONT04证据保留。没有重置或删除原用户文件。不能由此证明所有历史会话行为或OS级隔离。|
|RQ-E040|**维持当前定向回归完成。** 旧26项当前JUnit/TAP/兼容性记录重新绑定；新增E014真实反例42项属于本次变更影响的定向回归，重试/重复副作用/取消与旧schema回归仍通过。未用相同输入重复成功冒充新的覆盖。原已知S0/S1在当前修复版本上重新核对，不为未分级新缺陷编造严重级别。|
|RQ-E041|**接受当前工程/策略门禁分离，允许维持implemented。** 已读具体断言且本轮JUnit实际通过：test_quant的published_manifest检查synthetic/INCONCLUSIVE；test_models的full_api_reproducibility检查COMPLETED同时INSUFFICIENT_EVIDENCE和trading_authorized=false；test_platform的untrusted_instruction检查execution_enabled=false及live_enabled=false。当前UI和报告没有从测试通过推出盈利、实盘或观察期完成。|
|RQ-E063|**当前功能与回归有效；批准核心延续，实际本轮新索引发布/最终矩阵报告需独立附录核对。** 底层索引源码未变，新HTTP边界未削弱鉴权/下载/真实性检查；本轮完整已有校验器独立测试仍通过。旧代码版本索引应如实过期，必须发布当前记录后才能称最终项目证据一致。|
|RQ-E018|**明确降为partial。** 最初业务代码开始前创建AGENTS的原始工具时序不可独立证明，不能用现有文件或现在先读指令补造历史。保留先前声明及本次降级理由。|

## 边界

这是上述8条当前工程范围的真实核心批准，不是全项目完成。E018历史时序缺口仍存在；Windows、真实供应商、外部模型、资金、前向观察和生产交易未验证、未获扩大授权。实盘硬关闭。错误文字过滤不等于对任意未知外部格式/新适配器的形式化安全证明；新增适配器须遵守同一安全契约并补测。取消竞态为有意义的确定性交错，未称穷尽线程时序。原件兼容探针为当前加表/可选字段兼容，不称任意迁移。

本文件冻结后可被新索引按摘要引用；后续发布/矩阵/下载验证写分离附录，不更改此核心评审以避免循环可变证据。

实际独立错误用例输入版本：`repo-input-v1:429aa0c238be96b1b74721ec482e71a6f32b7e7009004f2ae8b87eb0fafdb0cd`。独立过程检查输入版本：`repo-input-v1:e6afcbff408166123eb7fd5107a6a038ffbe674a54868e744963d85f28b4fe23`。
