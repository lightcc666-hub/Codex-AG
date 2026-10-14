# legacy0 全表丢失识别修复

root 静态复核发现：旧 init_db 在 user_version=0 且三张失败知识表全部丢失时，会把来源误当初装并创建空历史。

修复：首次未标记 legacy0 初始化在同一事务写入 settings 的 research_failure_schema_initialized=research-failures-v1。已有标记时必须严格 validate_schema，任何表/不可变触发器缺失均拒绝，不重建。版本非0仍严格验证；不修改版本戳。显式 managed 迁移仍由登记迁移处理。

作者纯SQLite测试新增首次建标记、删除三表、重新初始化失败且不补空表，6 passed；证据 author-failures-marker.log/xml。实际应用重启路径由独立 QA 另验。本修复不能检测同时被数据库管理员删除的标记与全部表，不声称对抗拥有数据库改写权限的攻击者。
