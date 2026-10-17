# CONT52 第三环境独立黄金核算

审查者 capacity_review；2026-10-17 UTC；非本功能实现者。本次只读合同与现有测试，使用Python标准库 Decimal/Fraction做下述独立算术，没有导入产品或测试模块、运行产品测试、修改产品/断言。结论为 **EXPECTED_VALUES_REVIEW_PASS / EXECUTION_PENDING**，最终仍须将本轮冻结身份下实际全集结果与此预期比对。

## 输入与范围

核对 new-environment-contract.md、tests/test_cont52_independent.py、test_cont52_stress.py，以及它们引用的 test_portfolio_engine.py、test_portfolio_exits.py、test_comparison_engine.py。五臂七场景均为合成研究，软件数值筛查不解除INCONCLUSIVE、UNKNOWN外部历史、POST_HOC或实盘关闭。未以旧测试运行结果作本轮通过证据。

注意两个黄金输入不同：qa_inputs 使用恒定10元的fixture，仅借golden的actions/flows元数据并清空事件；它没有采用golden的10→9→8→7.5价格路径，也没有股息或入金。后者属于 test_cont52_stress 使用的 prepared/golden 输入，不能混用13500与10000净值预期。

## 独立费用、成交与净值

恒价场景初始现金10005元，买入100股一手，基础佣金率0.0003、最低5元、买入印花税及过户费为0；初始滑点0，成交价10元，收盘价恒为10元。

| 场景 | 成交与费用手算 | 剩余现金 | 期末净值 |
|---|---|---:|---:|
| BASELINE，无退出候选 | 1000×10=10000；max(3,5)=5佣金 | 10005−10000−5=0 | 0+1000×10=10000 |
| COSTS，无退出候选 | 10bp=0.001，成交价10.01；最低佣金变10，率变0.0006；1000股需10020元不足，900股需9009+max(5.4054,10)=9019元 | 10005−9019=986 | 986+900×10=9986 |
| 两场景现金控制臂 | 无股票订单、成交及交易费 | 10005 | 10005 |

COSTS剩余986元买不起再一手1001元，即使累计订单最低佣金不重复收费也不能补足。相对BASELINE期末净值减少14元，来源为9元滑点和5元增量佣金；少买100股本身在恒定市价下不凭空形成损益。相对初始现金的简单收益分别为−5/10005≈−0.0004997501、−19/10005≈−0.0018990505。这两个收益仅是独立现金口径交叉核算，未宣称等同产品在不同起点定义下的所有评估字段。

以上与 test_qa_hand_calculated_costs_and_cash 的1000股/10.00/5.00、900股/10.01/10.00、0/986现金和10000/9986净值断言一致。现金零订单的未成交比例应NOT_APPLICABLE，不能造0分母比例。

决策为2025-01-02收盘之后；合成开市日为01-02、01-03、01-06、01-07、01-08。基础最早成交01-03，延迟一个交易会话后为01-06而非周六01-04。恒定10元且相同费用下期末净值仍10000，但成交日期变化足以构成OBSERVED_CHANGE，与独立测试一致。

补充交叉核对旧五臂下降价格黄金：买1000股后现金0；股息1000、外部入金5000，01-08持仓市值7500，因此无退出/等权期末13500。最长持有于01-07卖1000×8，卖费max(2.4,5)+4=9，现金6000+8000−9=13991，总费用5+9=14。回撤退出于01-08卖7500，卖费5+3.75=8.75，现金6000+7500−8.75=13491.25，总费13.75。现金控制臂无股息持股权益，仅10005+5000=15005。上述对应 test_comparison_engine 和 test_portfolio_exits 预期；外部入金不得解释为投资收益。

## 未成交比例与数值边界

独立筛查夹具两订单：100股仅成交50后取消；900股完整成交。按合同按订单计数，不按股数计权：分子1、分母2，比例1/2，而不是50/1000=5%。最大允许0.5恰好通过，0.499999999999999999应FAIL；取消未满订单不能被排除。

三订单一未成交：精确1/3，大于有限38位小数0.33333333333333333333333333333333333333，差为1/(3×10^38)。整数交叉乘积给出FAIL，不能因浮点或默认Decimal精度舍入而相等；0.34应PASS。此点与 test_numerical_boundaries_and_fail_precedence 一致。

夹具声明收益0.1、回撤0.2、两个独立日期：最低收益0.1与最大回撤0.2均为包含边界，应PASS。把最低收益升为0.100000000000000001或最大回撤降为0.199999999999999999应FAIL；min_observations=3时只有2日期，应INCONCLUSIVE，不能把七场景日期相加为14。零订单、未执行、不可适用或缺失事实不能变PASS；已知FAIL优先于其他INCONCLUSIVE。三候选全部PASS才整体软件筛查PASS，控制臂不混入三候选聚合。既有独立测试涵盖这些断言。

两日期示例中的收益/回撤是专门注入的筛查输入，测试只证明阈值比较，不是这两个日期完整价格路径已重建。五会话合成数据也不足20会话bootstrap，必须INSUFFICIENT_SAMPLE。单股票已完全集中时集中度压力NOT_APPLICABLE，不能通过缩小股票池制造“成功压力”；因此完整矩阵的筛查不能借其他场景计数成为PASS。

严格十进制拒绝科学计数法、NaN/Infinity、空白、下划线、十六进制、超过收益上界1e12；fraction限制[0,1]，min_observations禁止bool。现有独立/压力测试覆盖这些边界；它们不证明真实证券规则适用，只对应登记的合成合同。

## 审查输入身份

- tests/test_cont52_independent.py：b0fe9e1a8ed2455e791f17e4c1c8bff6ec1abc53977109a88bf346f1aca0ad39
- tests/test_cont52_stress.py：5ea19c6c9eec5e5e517413d43063f4b9de62fdc4341c17a5d762f5c5fc334774
- tests/test_portfolio_engine.py：afce55f38c33f437021b067ae19b406369ab19f573020446cb24c47c464fcd5b
- tests/test_portfolio_exits.py：47935cff89dce30de9f05916ab6ee6130b4550eb4626de2fa2d804f8ac8ec711
- new-environment-contract.md：9b591339e8c24db300f87e6697b1a0f268b7befea1fdbfb38f7a44bd4e269de0

未发现以上手算与既有断言的矛盾；不要求改变测试。进度链、权限、迁移、浏览器与完整离线重算仍须各自实际证据，本文件不替代它们。最终验收前如上述输入身份改变，需重新核对影响。

## 本轮单次完整后端执行确认

已独立读取 candidate-third/round-4/final-backend.xml 与 final-backend.json，并重算日志SHA256匹配收据。XML共3042个测试，failures=0、errors=0、skipped=0；收据PASS、exit_code=0、inputs_unchanged=true，耗时2135.522秒。其source_sha256为c6430b657285a7994a3884f6edfb32f031eb74b58908e3d74e9af6e1d07c8172，freeze_sha256为4c8d53090742d93b8b35388ece3e8c49c570cb4b8830fb3dd054640bc00e44cd；实际冻结文件哈希与该值一致。

逐一核对XML，以下黄金相关案例均存在且无failure/error/skipped子节点：test_qa_hand_calculated_costs_and_cash、test_qa_delay_is_observable_without_nav_difference、test_qa_original_baseline_exact_and_short_sample、test_qa_exact_threshold_boundary_and_order_count_denominator、test_qa_unknown_never_erases_fail_or_becomes_pass、test_numerical_boundaries_and_fail_precedence。九组独立异常十进制参数和压力模块的严格协议、fraction边界案例同样通过。tests.test_cont52_independent全部23例、tests.test_cont52_stress全部20例均包含在同一完整后端XML中，未另跑或拼接历史结果。

本审查记录的两份CONT52测试与两个基础fixture文件，当前实际SHA256均匹配冻结files清单，且与上述独立手算输入SHA相同。因此手算预期现获本轮真实测试执行确认，结论为 **GOLDEN_BACKEND_EXECUTION_CONFIRMED**。这不等于全浏览器、隔离包或保全完成，也不自动给最终发布GO。
