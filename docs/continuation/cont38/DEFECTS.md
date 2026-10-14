# CONT38 本版本发现与修复

- 作者首轮20旧quant通过、7作者夹具ERROR：demo创建实际201，夹具误期200；仅修夹具，重验27通过，原日志保留。
- 独立首轮23通过；追加有意义的known-reference正例，首次23通过1失败：demo_payload返回DatasetImport，夹具当dict使用，尚未进入该业务断言。仅按真实类型model_dump修正，重验结果另列。
- root接入最终browser顺序时，更新validator后用于找测试期望的脚本文本断言未匹配（测试保存文件名元组，非命令数组），随即查看真实格式后定点加入；未启动测试/服务，非产品运行失败。
- root领域组合命令首次引用不存在的tests/test_security.py，pytest收集退出4、零测试；保留comparison-context日志/XML，不记作产品失败或通过。核对rg文件目录后改用现有tests/test_cont20_security.py，新标签重验。
- 独立审核代理在24项通过后连续两次工具错误：Selected model is at capacity。不影响已有结果或root终端。其先前称quant identity未含新helper的静态疑点已由root实际读取quant.py:125确认清单含experiment_comparison.py，另请非API生成者复核，不为过时疑点重复跑测试。

最终环境通知核验：07:05 UTC收到断开通知；root07:06:37终端/文件/Git可读，监督会话正常退出0，最终后端07:06:33完成2359通过/0失败错误跳过。保存原日志及environment-recheck.json，没有重建或重复启动测试。工具通知不等于实际测试中断。

首次远端读回退出1：acceptance.md独立复核补充晚于工程提交，本地/远端文档摘要不一致。保留补充与失败记录，提交文档后重做远端读回；冻结源码和包输入未改，不重复启动测试。
