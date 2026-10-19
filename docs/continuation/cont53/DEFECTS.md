# CONT53 开发缺陷记录

## 定向预检 domain-1（2026-10-19）

104通过、2失败，所有失败现场保留在/workspace/cont53-runs/cont53-domain-1。证据见evidence/cont53-domain-1/preflight/preflight.json。

- 新feature测试误读平台标准错误响应字段，正确409结果被KeyError遮蔽；修新测试按平台error结构继续断言具体错误码，不削弱断言。
- 旧配置worker调用feature_rows额外收到feature_set_snapshot=None，破坏原三参数适配器；修实现旧路径不传新参数，旧test_model_config断言不变。

独立静态审查同时要求补齐撤回与消费跨进程准入、离线预测的信息可用时点、FeatureSet完整重算分支防降级、标准预测字段绑定和新路径数值复核范围描述。修复待重新定向验证；本记录不冒称最终通过。

## 最终冻结candidate-1未通过（2026-10-19）

源身份30e6391e4261d7ae7bcdf990cfd84e10f6a4a3cb24d970a70f6351bfdf0cd123，完整后端命令运行到约13%后观察到7个失败，主线程向该pytest PID发送SIGINT以保留失败汇总并避免继续耗用重跑空间。实际退出2，408通过7失败，218.95秒；这不是完整全集结果，不与任何开发结果拼接。监督器确认输入未变。原始XML、日志和运行现场全部保留，main未更新。

六项test_cont10_models失败来自旧SimpleNamespace没有feature_set_version_id；三处可选分支检测改getattr(...,None)，旧断言不变。test_cont17_release_independent精确浏览器清单遗漏新增CONT53；只追加新脚本，全部旧项/顺序保留，没有削弱断言。

非作者preflight_review只读复核认为最小修复合理，未发现同类旧适配遗漏。修复定向cont53-candidate1-fix：77通过0失败，输入未变，14.40秒。仍不能代表新冻结全集通过。

候选2元数据和包命令已准备，尚未冻结、未启动第二轮全集。按用户“完整后端失败不自动重跑，先评估空间并报告”的要求，等待父线程重跑决定；不要求清理、扩容、新依赖或新环境。

## 候选2包准备失败与容量阻塞（2026-10-19）

父线程明确批准预算内修复重试后，candidate-2已重新冻结并执行。后端3108/前端56、构建、完整48 Node＋1 Python浏览器全部通过，原始完整收据保留于evidence/candidate-2/round-4；输入未改变。

包准备断言错误地禁止合法prediction_sessions=null，实际207原始行、69日期、3血缘/3预测完整，在线和离线均支持按原始日期推导。harness_prepare与preflight_review只读定位，最小修复提案未应用；需nullable/非法轴回归及重新冻结后的完整验收。候选2仍FAIL，26正2反隔离包未完成。

capacity_review独立NO_GO：15GiB余9069391872 B，小于新完整候选9GiB规划594284544 B，未计修复及新增失败缓冲。已停止重跑，不删除、不新依赖、不新环境。详见planning/candidate-2-capacity-blocker.json。旧“未启动候选2”等段落是历史检查点，当前终态以本段及CHECKPOINT为准。

## 候选3闭环（2026-10-19）

在明确唯一清理/修订预算批准后，harness_prepare于新工具目录修复nullable轴契约，旧工具保留；19合成＋1真实输入只读helper复验PASS，preflight_review独审GO。重新冻结候选3后单次后端3108、前端56、构建、全部48Node＋1Python浏览器及隔离26正2反全部通过，最终独审GO。原有失败不抹除、不拼接。包内部release_id遗留candidate1文本属非阻断命名，实际candidate3由freeze/source/receipt锚定且逐项核验。
