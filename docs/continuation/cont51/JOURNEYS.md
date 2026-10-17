# CONT51 八旅程与证据边界

原始234条矩阵保留于planning/234-baseline.json（19 implemented /185 partial /26 not_implemented /4 blocked）。以下是本包有限接线的验收映射，不升级整条RQ状态。当前最终验收进行中，最终通过只看review/acceptance.md和candidate-1/round-4原始记录。

| 旅程 | 实现与开发验证 | 最终所需证据 |
|---|---|---|
| MODEL/WF实际训练前登记→预览→冻结→任务→预测→评价→下载 | test_cont51_protocol_backend.py；两UI预检真实API完成；protocol绑定subject/run/input/budget/code | 同源后端完整tests、cont51浏览器summary、23包实际导出 |
| 三至五日手算 | test_cont51_independent_goldens.py五日整数黄金含并列、不等截面、空日期；实际MODEL导出五日独立Decimal算式，原行事实写入runtime | 最终完整后端保留independent-five-session-export-arithmetic.json；非作者审算式 |
| 改方向/窗口/截止形成新身份，旧对象不变 | test_cont51_domain_journeys.py三种新版本；预览哈希冲突拒绝；UI编辑/迟到响应作废 | 最终后端及浏览器正常/失败旅程 |
| 事后不能补贴事前资格/暴露不洗白 | 已完成旧MODEL补注拒绝；旧POST_HOC正常；重复访问test_reused保留；NOT_ESTABLISHED | 同源完整后端，旧21包语义保留 |
| 成熟/不足/常量/缺失完整分母 | 标签阶段feature-ready候选排除事实；期望日期轴；五日黄金区分不足和常量；窄窗口不缩原总体 | 最终完整后端及两新协议包 |
| 撤回/错配/封存/角色 | 撤回挡预览/排队但历史可读；worker错protocol拒绝并保留FAILED；封存前不读标签；四错误角色403 | 同源完整后端；不以浏览器owner路径替代权限验证 |
| 失败/取消/丢响应/真实重启/旧worker | 两家族真实os._exit(73)在journal发表后owner激活前；启动恢复一份评价；原键重放、新键各自原合同；旧worker409；FAILED/CANCELLED不重置协议 | 完整后端包含真实子进程测试；D1原失败与修复重测均留，不拼接成最终通过 |
| 双UI失败/正常→完整包隔离重算/篡改/旧兼容 | 新脚本延迟和编辑预览、坏截止、实际训练下载、正确锚EXACT/错锚REJECTED；删日期/改结果/换协议再hash被拒绝 | 全部46 Node浏览器旅程（以实际名单为准）及隔离23案例，结果绑定同一r2冻结 |

历史开发过程：round1 10通过；round2初次48通过/1测试假设失败、修后16通过；round3原始2通过/2失败（含真实D1）、中间容量保护退出-15、恢复补验16通过；前端与新浏览器预检通过，初次浏览器竞态失败保留。各结果独立保留自己的源码身份，不相加冒称同源最终全集。

评估是描述性预测诊断，不是交易收益、因果效果、统计显著性、历史盲测或生产批准。真实来源资格与基准仍UNKNOWN，Windows与真实接口未验，真实前向天数0，实盘关闭。MODEL没有新跨家族共同预算，WF沿用既有campaign/失败尝试记录；不增加外部服务费用或凭据。
