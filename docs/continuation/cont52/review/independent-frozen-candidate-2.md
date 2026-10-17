# candidate-2 冻结独立核验

只读verify_freeze已实际通过；不运行产品测试、不修改冻结输入。

- source_sha256：01ff915dab582369aa465429e0642406f3a60051998b088c779cf555294aa002，477文件。
- freeze SHA256：5e0ffa9677bb2b497498548981355ead3d3ded5180aa6597198408f446a4f13f。
- code_commit：3b43d8034becf0e9a1bbe76e409ea0dbb8d854dc。
- package输入280、harness10、显式metadata11；合并冻结副本515文件，全部内容hash匹配。
- 原9个元数据加candidate-2-capacity.json、new-environment-contract.md已冻结，累计budget_bytes=29527900160（27.5GiB）。RELEASE源hash与本候选匹配。
- 后端协调器读取时RUNNING；source/freeze摘要一致，命令完整pytest tests，新basetemp=候选2/backend/py，保留retention=all，无选择性裁剪。

本候选是兼容修复后的新身份，不能继续引用candidate1的3041通过拼成最终结果。候选1完整失败现场、归档及恢复保留。此前candidate2完整预算GO与47 Node+1 Python完整roster及24正例+2负例清单继续适用；所有最终通过数等待本候选真实收据。

最终审查还须核一次后端全集、完整前端/构建、全部浏览器、当前源隔离包、保全联合覆盖与新内容凭据扫描。任何冻结后产品/测试/元数据/harness变化均需新冻结及适用验收；本文件仅记录身份，不是最终接受或发布。

## 前三最终相位完成后独立读回

只读重新verify_freeze仍通过。backend/frontend/build三份phase receipt及coordinator均PASS、exit0、inputs_unchanged=true；三者source与freeze摘要一致且与本候选匹配，各log SHA独立重算一致。

后端JUnit实际3042 tests、0 failures、0 errors、0 skipped；旧失败test_configuration_environment_change_does_not_erase_historical_decision恰出现一次且无failure/error节点。此为candidate2同源单次完整后端结果，没有拼接candidate1或开发通过数。JUnit耗时1643.361秒；终态收据2026-10-17T13:08:10.056198+00:00。

前端最终日志53 pass、0 fail/cancelled/skipped/todo；构建成功。final-dist列3文件，逐文件hash与当前dist一致，绑定本source/freeze，coordinator_sha256与final-build-coordinator.json一致。前端终态13:08:17.801558+00:00，构建终态13:08:36.842060+00:00。

浏览器读取时仍执行，不声明47 Node+1 Python已通过；24+2隔离包、完整保全/最终凭据扫描、发布读回仍待完成。本段不预填总体接受，后续完整工作包容量也不能复用当前余量做推断，须保全结束后重新测量。
