# CONT36 schema与审计边界

business user_version4→5，登记research-failure-revisions-v1；catalog保持2，其他库0。执行迁移先验证minute、queue clock、v35相关batch/job来源结构及原三失败审计表，再创建新结构，版本最后前移。version5重入须完整验证。原v35失败记录、批准、消费、预算和任务不重写。

research_failure_revisions：id主键、failure_id、sequence、previous_sha256、request_key唯一、request_sha256、payload、sha256；failure_id+sequence唯一，UPDATE/DELETE触发器拒绝。payload含原base摘要、请求/实际actor/确认、人工归因/适用范围/理由/disposition、固定清单引用、序号、前head、时间和OPERATOR_DECLARATION。接口返回附加sha256。

每次视图先检查受限全表routing索引与payload绑定、orphan，再按failure序号验证完整链与索引/请求摘要、原base、固定batch工件身份；损坏拒绝。最多10000修订受限扫描，不是无限语义知识库。schema/链审计不提供对有任意DB重写权限攻击者的外部签名防篡改保证。

legacy0第一次表与settings research_failure_revisions_schema_initialized=research-failure-revisions-v1同事务；标记存在后缺表/触发器拒绝补空。非0版本只验证，不由API启动私自迁移版本。

研究修订无金额字段；旧actual_attempts NULL继续UNKNOWN，历史reserved不归零。引用固定manifest的身份可验证，人工解释仍非系统核验。DISPUTED仅阻止后续新评价，不取消已启动/已完成任务，也不解除外部调用UNKNOWN。
