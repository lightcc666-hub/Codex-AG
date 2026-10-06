# CONT-04 第四轮实际发布与UI验收附录

实际独立复核者：`/root/baseline_review`。本附录与已固定摘要的round4-core-review.md分开，不回写被索引引用的评审产物。

**RQ-E063完整工程范围验收通过。** 对应冻结源码 `18e937c3487e5b924f81537213568edaca3895932b367d4de39574105b03822b`，结合核心评审中的字段/具体版本/时间/校验/恢复测试，以及此处实际索引和UI链路复核，允许将该精确需求提升为implemented；不提升其他未审核需求。

实际canonical index SHA256为 `706d2db8817c45a1f3a765f159a5e84bf746de0f2af5bd9cbc18e737e09de176`。本代理直接调用inspect_index读取其3条记录：全部integrity_status PASS、无条目内部问题；含49个领域用例、53个回归用例和工程登记检查，均绑定当前源码、实际命令/时间、具体输入版本及真实独立核心评审。报告FAIL的唯一原因是原有E018/E021/E022/E028/E041五项完成声明缺当前合适证据。该FAIL是校验器正确暴露项目历史缺口，不是伪造整体通过，也不是本轮功能失败。

本代理另在临时隔离app中针对实际项目索引执行HTTP探针：未鉴权下载401，鉴权报告和Markdown下载200；下载attachment/no-store，包含3条证据、5个具体缺口和限制说明；canonical文件字节不变。实际输出为publication-api-check.json及actual-downloaded-report.md。两次临时探针的格式/措辞假设错误均如实记录并更正，没有业务代码改动。

复核实现者最终managed-browser.json v2记录：check_record PASS，源码同冻结版本，输入显式绑定本次immutable history文件与提升前需求矩阵快照，数据版本 `repo-input-v1:4950164f1e9931d579068b26b09da0d2c589a517018d245460aea4fb7e3b1eac`。读取真实运行log中的原11+reference4+raw6+evidence3共24条流程成功及正常停止；证据UI summary明确actual_backend:true、无page_errors，实际状态FAIL/3有效/5问题。读取浏览器脚本断言：真实API响应和界面计数一致、刷新时间不倒退、下载当前Markdown、当前问题代码和计数匹配。下载文件摘要与summary完全一致。

因此E063的机器可读登记、实际时间、具体输入版本、可下载报告及完成无证据/旧版本/路径失效检测均已有定义范围内证据。E019/E040此前核心批准继续有效。矩阵提升后预期completed由5到8且原5问题保留，须另存当时报告；当前本附录不伪称已检查尚未发生的矩阵变更。

限制：评审是具名代理的实际行为，不是密码学身份认证；程序不会自动判断需求语义。本验收不证明真实数据/提供商/Windows/前向观察，不授权实盘，也不保证策略盈利。
