# CONT52 独立静态审查与预期登记

审查身份/root/preflight_review。产品作者与审查者分离；本轮只读取产品并编写tests/test_cont52_independent.py，不运行pytest、不改产品。运行结果待root协调器归档，不能据此宣称通过。

已覆盖comparison_stress、comparison_engine、comparison_progress、comparison_research、unified_replay、replay_exports及campaign/security/worker接线。

## 发现、反馈与修订读回

1. 原read_progress只校验最后压缩快照，历史BLOB被改仍可返回有效结论；原payload hash未绑定job。已反馈root。读回修订逐行有界解压/hash、payload/manifest/protocol绑定和attempt/fence历史上界，新增独立历史BLOB/历史payload篡改反例，执行待定。
2. 原accept允许完成槽退回NOT_EXECUTED，最新诊断可掩盖完成事实。修订新增终态/中间态单调迁移，已有arm字段不可变、允许评价器追加metrics；新增RUNNING_UNKNOWN回退反例。此处完整报告仍由重算校验，进度仅诊断。
3. 原persist_progress=False关闭全部checkpoint。jobs.complete本已有事务内租约/取消门禁，所以未证实可绕过发表；但重算运行阶段缺只读检查。现增加readonly_checkpoint，检查deadline、STOP、租约/取消，无快照写入。已新增取消反例与无写断言。发布重算拥有自己一次max_seconds计算界限，不能误称worker加publisher全流程只花一次时限，最终预算说明应清楚。
4. 新发现_snapshot过滤非dict再校槽位，35合法槽后附None可通过身份比较而在status循环抛异常。已建议显式长度=35且所有dict，非法JSON数值规范错误映射。修订读回/测试待定。

## 独立测试范围

提前登记的五会话平价黄金：初始10005元，基线1000股、佣金5元、剩余现金0、NAV10000；成本压力最低佣金10元+滑点10bps降至900股，10.01元成交、余现金986、NAV9986。延迟一会话首填Jan3→Jan6，NAV可相同但observable。控制现金无订单不伪造分母。

原compare_targets+evaluate_comparison与新BASELINE精确相等；完整7×5身份；五会话不冒称满足20会话bootstrap。已有一股满集中度压力NOT_APPLICABLE不得变PASS。

独立数值筛查夹具以精确10%收益、20%回撤、两会话，两笔订单（一笔100股成交50后取消，另一笔900股全成交），未成交订单比例应1/2，不能改为50/1000或仅终态拒单计数。等阈值通过、微小越界失败、零分母不适用、缺执行保留证据不足、另臂失败优先；PASS仍研究INCONCLUSIVE、历史UNKNOWN、实盘false。

新增极端指数/NaN/空白/非普通十进制拒绝，35槽中断前RUNNING_UNKNOWN及余34槽NOT_EXECUTED，内部progress仅research_worker可写，幂等/旧fence/取消、历史篡改与只读checkpoint无写。

测试文件为真实待运行验收，非证明运行结果。真实进程中断、租约恢复与最终全集仍须root统一执行，不以Python注入异常代替真实进程证据。旧协议经济hash无新增空键的静态路径正确；最终还须旧隔离包回归实际通过。
