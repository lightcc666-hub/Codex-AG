# CONT37 数据与接口增量

business schema5/catalog2保持，无新增表或迁移。DOCUMENT_STORAGE_DIAGNOSTIC追加于既有job_events，detail={attempt,fence,diagnostic}，与当前FAILED/CANCELLED同业务事务；只由有效worker租约生成，不改历史行。诊断严格白名单模型位于apps/api/document_diagnostics.py，UNKNOWN是操作结果未确认，不是NOT_COMMITTED；WORKER_OBSERVATION不等于系统核验事实。

GET document-diagnostics以只读连接、一致快照读取原job/events，核验类型、单调attempt/fence和最多三次；损坏拒绝而不透传原正文，不恢复或改写历史。并非防任意DB管理员篡改签名链。

/jobs?summary=true显式字段投影，完全不读payload/result或外部工件；既有默认和单项GET保持原结果/保护保留集语义。新UI详情只在展开时使用原GET。所有状态与安全控制仍归后端。
