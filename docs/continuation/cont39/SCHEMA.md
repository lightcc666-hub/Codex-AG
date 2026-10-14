# CONT39 持久化边界

business.sqlite schema 5、research_catalog.sqlite schema 2保持，包无迁移。新可比性卡复用review表的COMPARABILITY_REVIEW kind，独立comparability:item CAS；旧无kind评分记录保持。新API仅追加并核完整内容摘要，旧表自身不具备统一禁止UPDATE触发器。

保存原版本SHA、证据快照、精确锚点/引文关联和前序卡；当前原件/来源/译文资格作为动态overlay，绝不重写历史结论。
