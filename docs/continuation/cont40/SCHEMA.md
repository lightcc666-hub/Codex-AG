# CONT40 持久契约

无SQLite迁移，business=5/catalog=2，新增值仅在新不可变portfolio report中。旧报告不回填，不修改原资产或凭据。engine_identity新增transaction wrapper及已有comparison_evaluation；旧目标运行遇代码变化需显式创建新目标，读取旧报告仍保留。
