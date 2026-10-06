# CONT14 独立核心验收

结论：批准本次冻结的固定条件比较与退出消融软件子集；未发现仍未解决的本轮实测缺陷。不批准全项目完成、策略有效性或全条 Q15–Q21 完成。当前证据索引重建与最终报告发布尚待单独 publication 验收，本文此后保持字节不变。

独立复核者 baseline_review，没有修改产品实现；独占十四个独立测试和review文档。事前四日手算见 golden-acceptance.md；失败与修复实际历史见 first/second/third/fourth.log、interim-review.md。开发者报告与独立执行分别注明，不冒充全部由本复核者执行。

## 冻结身份与实际证据

147个源码文件逐文件核验匹配，集合SHA256 `444044fd8b3ad034ec201e1b537b4aedcb696db17dfaf5cfe1438fc0e0b68e59`。相对CONT13新增9、修改6，无删除；planning/final-source.json摘要 `68b76971af4da3e1ec109a4bdb6bd8e6ff69548c57fd30965de7cf561427114d`。独立 frozen-source-check.json 为PASS。

我执行 verify round4 independent-cont14：14通过，pytest 2.90秒，命令3.97秒，JUnit及v2记录位于review/evidence。实际阅读并用check_record验证最终full-backend、frontend-unit、frontend-build、managed-browser、legacy-compatibility、process-records与该独立记录，共七条全部PASS；详见 final-record-checks.json。源码、锁、输入版本及日志校验通过不自动替代需求判断，后文为本复核者的范围判断。

最终聚合日志记录928后端通过（117.66秒）、10前端通过及构建成功；十四个独立用例包含在928内，不能另相加。14浏览器脚本71个记录场景，包括既有API负例组，不称71个纯UI测试；本轮新增5个真实UI流程。managed-browser实际149.642秒，真实API/worker执行；生命周期记录stop退出0、端口关闭、进程记录清除。停止后的diagnose退出1/MISSING是预期的已停止状态，不伪称服务仍健康。

普通源码定义夹具的数据版本为 `repo-input-v1:13f07aa6cc4b748d95fde301d136fa84df06b3b70939f9c648b837d339baef78`；原包兼容探针和过程记录各有显式输入版本，见各自v2记录。工程预检查 engineering-current.json 为PASS，234需求路由、3冲突、56实际风险记录全部PASS；最终绑定本文的工程v2及索引将在后续单独复核。

## 领域及安全判断

四日黄金场景的五arm末NAV依次13500、13991、13491.25、13500、15005；现金应收与外部入金不制造虚假回撤。信号在可知cutoff形成，卖出最早下一声明交易日；极端日高低不提供同日有利成交。跌停未卖保留数量、损失和pending，不收未成交费用；部分入场在终止退出意图后撤销剩余买单，不悄悄再入场。

冻结五arm条件与资格池一致；相同候选仅退出规则变化，等权忽略排名但保留共同费用、资金、约束和日历。现金是同初始资金和同资金流的真实无持仓账本。比较评价先重放整数分/股数账本；每笔fill唯一对应账本event，并核对日期、方向数量、现金、费用。展示NAV轴和值/状态与SESSION_END核对，换手分母取权威checkpoint。原三项真实缺陷（内部Decimal精度误用、bootstrap有限输入复利溢出、展示NAV污染换手分母）均保留红记录、已修复并用未放宽的独立断言复验通过。

失败、资源超时和内部异常arm不删除；未知异常不泄露其路径/秘密文本。取消后PRIMARY仍返回原取消attempt，另建清单仍显示重叠窗口历史。逐日配对区块重采样使用相同抽样日期；固定seed可重复、相同序列区间零。样本不足/溢出返回不可解释或不可用，不发布NaN显著性。缺总收益基准或晚到数据明确未知，价格指数不替代，分红不重复加算。所有当前研究保持INCONCLUSIVE，无赢家选择或实盘授权。

真实HTTP worker发布后撤回数据不改旧report内容/hash，显示阻断重评且禁止新reproduce；发布前撤回与伪造报告由聚合API回归覆盖。root新增费用参数变化回归验证新规则→新目标→新清单→不同费用与经济结果，冻结全量包含该例。

我直接读取最终浏览器下载 comparison-bundle.json 与 comparison-first-report.json，确认两次全部arms（含逐日账务/NAV）以及comparison对象精确相等，不只信任自报摘要；有两个保留attempt、现金fills为空、配置/输入摘要/订单成交/指标定义可下载。economic摘要 `3129324a22c11b17a7368973424e05e0472a318d75c2416e52c63fd728900c0a` 一致，标为EXACT_SAME_ENVIRONMENT且fully_reproducible:false，正确不冒充干净环境重建。

## 需求结论

当前JSON与CSV逐ID状态一致，与保存的CONT13基线无状态变化：12 implemented、176 partial、41 not_implemented、5 blocked。Q15–Q21保持partial，当前比较路径上述适用软件子集验收通过。Q15具体跨入口反例见 q15-cross-entry-assessment.md 和实际HTTP探针：model-experiments缺事前完整研究问题/假设/来源协议，通用experiments缺具体研究来源对象/版本关联；不能把后续comparison反向当作全部实验的事前协议。缺真实总收益时显示missing和缺commit时不称完全复现是原文允许行为，不是该结论的理由。

Q16逐折walk-forward及全研究选择治理；Q17论文/LLM/检索源时间链；Q18更广实际费用及校准撮合；Q19完整年化/IR/胜率等；Q20全面搜索治理及预登记压力与研究决策协议；Q21统一evaluate/完整bundle干净重建与差异分类仍有实质缺口，逐条见 clause-assessment.md。建议下一核心切片Q16，随后Q20和Q21，不以增加基础设施测试数量替代这些产品能力。

保留此前已批准范围的Q05、Q22与E006/E013/E014/E019/E021/E022/E028/E040/E041/E063；当前完整回归及过程/工程记录未显示其回归。E063最终当前索引是否正确另签publication，不因旧索引源码过期而伪称当前发布通过。

## 私有变更与边界

实际核对source.patch 118473字节SHA `569e3c7b7d461aa8b42ae8267ffe43b6b131a506845f93cd9aa9ad46864089d1`；root保存的隔离应用身份记录显示CONT13→147文件完全匹配。新私有source-only基线580269字节SHA `256bd7c8deb0eab24d2871f48ca52bdc7b2f2093704d003be905edd95711acc3`，不是含依赖/docs/dist的安装交付包。本文没有重新执行root已记录的补丁应用。

原始Drive ZIP兼容证据继续通过；Library保留CONT11 version3，本轮没有替换Library、公共仓库发布或部署。只证明合成研究软件与本地受信执行器内的行为；Windows、真实行情/账户协议、券商、付费服务、长期前向有效性均未由本轮验证。live trading持续禁用。
