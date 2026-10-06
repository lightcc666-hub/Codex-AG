# CONT16 独立核心验收

结论：批准冻结的label-free逐日OOS预测→跨fold连续成本后账本→独立评价软件子集。没有当前未解决实测缺陷；不批准全项目、完整Q15–Q21或真实策略有效性。当前索引发布、累计安装包全新安装/恢复、Library替换必须分别等待后续验收，本文不提前背书。

独立复核者baseline_review，仅编辑独占测试/review及根代理明确授权的本轮current审核状态。产品实现由其他代理负责；本文签核后字节不变。

## 冻结与证据

161源文件集合SHA256 `34941bfce391ebe681ffcbedfa534643a5ccfe01169bc21b5288dc74364f16ea`，相对CONT15新增6修改4。实际逐文件校验与planning/final-source一致，见frozen-source-check.json。我执行最终verify round4独立11例通过：pytest6.45秒、命令7.405秒，v2/JUnit位于review/evidence。测试文件SHA256 `b3ceaebc85b77b38c737c986cdd9d32090a3809476cbe4320e10521197fd78de`。

最终聚合记录998后端通过（pytest152.15秒，命令153.547秒），10前端及构建通过；领域66、权限恢复41和独立11均包含在998内，不相加。16浏览器脚本81记录场景、177.241秒，含API检查组，不称81纯UI流程。我重新check_record最终full-backend、frontend-unit/build、managed-browser、legacy-compatibility、process-records六份v2全部PASS，源码/锁/输入/日志一致性见final-record-checks.json；不把工具校验自动当需求批准。

工程预检查62风险映射、234路由、3冲突PASS。已按授权只更新本轮priority/regression的current独立状态，保留修改前副本和历史状态；scope是当前映射回归与此前适用范围carry-forward，不假称重新穷尽审查所有历史代码。最终含本文的工程v2与索引另审。

## 独立账务与时点验收

独立先验golden-acceptance.md写于实现前。五日连续账务实测：初C10005，买500+500同逻辑order跨fold佣金5/0；D2记录股息权益，D3除息产生1000应收、入金5000，D3即使无forecast仍按实际会话触发HOLD3；D4支付后卖500费7.25，D5余500费2.25，卖单最低佣金不重置。末NAV14990.50、总费用14.50，独立Decimal单位净值公式 `(10000/10005)*(14990.50/15000)` 对齐。INITIAL_CASH、股息ex/pay、外部flow均各一次。相同预测日程NONE末15000/fee5、CASH15005/fee0；该金标只D0/D1/D2有预测，之后gap仍处理风险与权益，不把每天新目标再投资误当固定持有。

跨fold送股25%时raw9→7.2，pending250股计入NAV；到账q1250后NAV仍15000、C6000、fee5。未把应收漏掉或支付两次。相同待成交意图保order与fee_state，真正变化取消重建；所有fold沿用一条账户状态，非独立回测拼接。FINAL使用事前固定的独立flat账户，不继承DEV收益。

OOS构建保留每个测试日期，包括末horizon+1无成熟诊断label的日子；未来标签价格/发布时点/缺失行不改变此前合法预测。迟到特征保empty batch与原因，不删日期/压缩持有期；模型信息截止晚于决策拒绝。唯一独立真实红是FINAL helper只校验模型自摘要而未绑定plan/config，lookback2模型被用于lookback3推理；新增语义绑定后原五例不改预期即通过。红/修复证据在oos-first.log、oos-repair.log；没有声称原API已可绕过上层final保护。

真实API独立链验证DEV100000与FINAL120000本金、两阶段protocol_sha256一致；ordinary job结果不含最终portfolio/predictions。伪造FINAL初始现金并自算摘要仍409，未发表final报告而预约保留。合成规则和账户不是真实费用协议认证。

## 实际浏览器与导出

读取最终walkforward-portfolio-browser-summary.json和实际下载bundle：DEV16个逐日batch，candidate/EW/cash初始各100000，分别4/5/0笔fill；FINAL10个batch，三臂各120000，分别2/4/0笔fill。协议摘要两阶段同为 `8678d6f339e525a4b623ec3d5f47c4d0a447dbee63697794c1571cc93e579fa1`。报告明确阶段账户独立；预测/目标/账务在真实worker产生，cash不是虚构平线。浏览器page_errors为空，显式final-report读取存在，撤回显示BLOCKED而保留历史。其金额/样本与独立金标属于不同fixture，不混报。生命周期端口关闭、进程记录移除为true。

## 需求判断和未完成软件

需求JSON/CSV逐ID状态一致：12 implemented、176 partial、41 not_implemented、5 blocked，Q15–Q21全部partial。具体依据见clause-assessment.md。新wf_prediction_set是多fold预测集合，不宣称旧单model PredictionBatch API无缝互换。该连续成本链完成了上轮实质软件缺口，但旧研究入口事前协议/来源未全统一；完整因子/模型/组合/退出搜索治理、登记压力/多重比较/三态研究门禁、完整年化/IR/持仓周期胜率、更广负债、规范化与PIT多修订输入适配、研究bundle输入重建和差异分类仍待开发，不能把这些归为仅等真实经验。

保持此前Q05/Q22和E006/E013/E014/E019/E021/E022/E028/E040/E041/E063适用软件范围；冻结完整回归及工程过程未显示退化。E063当前最终索引在核心之后另审。建议下一核心在已有连续账务上推进Q20预登记压力及完整尝试/搜索协议，再完善Q19指标与Q21研究bundle重建。

历史用户持有数据，API封存不是OS隔离；fresh/blind=false、POST_HOC_TRANSFER、INCONCLUSIVE不改变。真实来源授权/完整性、现实费用和流动性、Windows、前向长期影子及策略盈利不由合成软件测试替代。

## 私有恢复与后续交付门

实际核对patch117552字节SHA256 `be0d38f48245173e60d90e05f601d61b9ea25d204eeaabd395d90e269a0cd5c4`；root保存的隔离应用身份记录显示155→161逐文件精确匹配，本复核未再次执行其应用。私有source-only基线650659字节SHA256 `2b4a6462ac50732ef51630e782d2861aee6aaeabf3ca065ca8a7945a3df05b9a`，不是含锁/docs/dist的累计安装包。

Library仍CONT11 v3；本核心签核不等于已更新下载文件。用户要求的累计包须另做安全全清单核验、fresh安装/真实运行与恢复，并独立release签核后才可替换既有Library身份。原包保留，未向公开仓库推送、未部署、未配置付费或券商凭证、未操作资金，live trading禁用。
