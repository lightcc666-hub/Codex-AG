# candidate-1 后端失败与兼容修复独审

只读审查，不运行测试，不改产品/既有断言。候选1完整最终后端已终止：3041 passed、1 failed、0 skipped，1625.24秒；coordinator FAIL/exit1、inputs_unchanged=true，源与freeze维持原身份。失败必须保留，不能以3041历史通过加定向修复拼作新候选通过。

唯一失败为tests/test_cont24_governance.py::test_configuration_environment_change_does_not_erase_historical_decision。旧测试把code_identity替换为零参provider，以验证当前代码变化不会让历史采用决定不可读。新实现对无压力配置也调用code_identity(False)，违反原零参调用契约；TypeError转为HTTP500，原预期200被破坏。此为兼容调用退化，不是旧测试断言应放宽。

修复差异仅新增_config_code_identity(config)：无execution_stress调用code_identity()，有协议调用code_identity(True)。创建、_current、_queue和execute_comparison四处统一使用它。压力仍包含新增模块/schema指纹，旧路径集合不扩大；错误不再因签名而覆盖历史查询。已核旧test_cont24_governance.py SHA与candidate1冻结记录完全一致，没有改断言求通过。新定向实际结果由主协调器提供，本文未补写通过。

## 失败现场保全与下一候选资源门禁

只读测量时candidate1/backend已保留，du allocated=5,779,046,400 B，du apparent=5,425,068,444 B。正在执行的preservation inventory列138,388项、104,352个非空文件，常规文件逻辑字节合计5,425,267,125 B。du与inventory有链接/目录口径差异，不混用。archive当时166,379,907 B且仍写入，restore-receipt尚不存在，不能据此称最终压缩大小或恢复通过。

下一候选启动前需取得完整归档+恢复终态收据，分别核logical、allocated、archive、restored实际体积，剩余free与24GiB累计上限。保留原失败现场、归档和恢复副本；不删除、不回收后再重置预算。新候选后端至少参考本次真实5.78GB allocated并留增长，浏览器/包、其完整归档/恢复及最低reserve另计。

保全覆盖可采用互不重叠来源集合：已完整归档candidate1不必再次作为整个cont52-runs的一部分复制到第二份完整恢复。候选2及开发/失败现场各自保全，最终总清单证明覆盖联合全集；此调整不删除或少保全任何原件。若再次整根归档/恢复旧失败现场，必须把重复副本峰值明确计入，而不能认为“已归档”自动释放空间。

当前不给新全集容量GO。待真实保全结果、修复定向结果及新冻结身份完成后再判断；当前修复不能继续使用candidate1冻结验收身份。
