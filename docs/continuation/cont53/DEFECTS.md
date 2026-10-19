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
