# 数据与兼容契约

无新表、无schema迁移、无依赖或凭据新增。business.sqlite仍5，research_catalog.sqlite仍2，其它数据库仍0。

复用不可变portfolio_objects新增kind：research_report_policy、research_report_binding、research_period_report。绑定记录保存plan_id、policy_id、previous_sha256、sequence、reason、actor、created_at。历史追加链事务内CAS；最多1000全局绑定行，超过显式拒绝，不截断伪造head。

报告保存固定来源/开发日历/政策/代码身份/权威逐日事实/金额归因；客户端不上传权威收益。API读写分角色，写入沿既有幂等中间件。旧对象字节不回填；政策禁用不删除旧报。原shadow报告及真实模式守卫不变。

导出bundle最大16MiB，DEVELOPMENT合成限定，外置可信摘要、代码/环境及来源交叉绑定；不执行包内任意代码。CLI尝试输出不覆盖既有文件。版本包恢复必须保持新报告、禁用政策历史、旧未知成本与STOP。
