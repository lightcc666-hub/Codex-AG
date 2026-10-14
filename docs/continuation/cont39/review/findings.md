# CONT39 独立审查发现与实际执行

- independent-initial：pytest可执行入口无法导入apps，exit4；改为`.venv/bin/python -m pytest`，未修改产品。
- independent-path-fixed：33通过/1失败。测试额外要求item_detail API的reviews过滤新kind，但冻结契约仅规定旧UI列表过滤。改为核新kind与旧评分内容保持，静读DataLibrary确认旧UI过滤。这是测试契约误期，不是产品缺陷。
- 独立静审发现IC与NET_RETURN不同evaluation_window仍生成联合负面观察风险。作者增加同窗口限制；异期只保留值与明确警告，独立反例通过。数值与声明原样保存，不声称语义事实已验证。
- independent-extended：41通过/1失败，共42。文件出现另一组同语义窗口/译文/audit测试，与本轮补写重复；root确认未授权其它代理修改，原因未证实。失败译文把包含大量日期和数值的原文缩成一句摘要，原语义QA正确拒绝409。不能改产品以容忍丢数字。
- 消重删除三个重复场景，保留独特的全UNKNOWN缺原件案例，使用保留全部文本的合成译文绑定检查资格撤回。未声称该文本构成经人工核实的翻译。消重前未留原文件完整字节副本；42项的verify文件摘要、JUnit用例名与失败原文均原样保留。无法补称已恢复原始源码快照。
- independent-deduplicated：39通过，0failure/error/skip，pytest8.95秒，wrapper10.133秒。独立文件冻结。没有运行manage服务、真实worker或全集。

注入event写异常为模拟SQLite OperationalError，用于事务原子性；不是实际磁盘满试验。39项含14字段逐一缺失，不能用数量替代覆盖矩阵或真实浏览器流程。全部development日志保留，最终应对同冻结完整后端再次核39项包含。

最终读回首次exit1：严格节点ID集合相等失败。既有test_connectors.py:282使用gzip.compress(PDF)，collect与执行时的gzip header mtime不同。独立确认2407节点逐字相同，唯一差集双方各一项，限定确切函数/headers4/1024/UNSAFE_ENCODING，解码bytes核gzip头1f8b0800且除[4:8]四字节外完全相同。没有忽略其他参数，未改产品或补跑。首次异常及双方原ID/hash记readback-nodeid-difference.json（事后记录工具输出，不冒充原始console文件）。核验脚本加入严格特殊情形后exit0。
