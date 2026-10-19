# CONT53 开发缺陷记录

## 定向预检 domain-1（2026-10-19）

104通过、2失败，所有失败现场保留在/workspace/cont53-runs/cont53-domain-1。证据见evidence/cont53-domain-1/preflight/preflight.json。

- 新feature测试误读平台标准错误响应字段，正确409结果被KeyError遮蔽；修新测试按平台error结构继续断言具体错误码，不削弱断言。
- 旧配置worker调用feature_rows额外收到feature_set_snapshot=None，破坏原三参数适配器；修实现旧路径不传新参数，旧test_model_config断言不变。

独立静态审查同时要求补齐撤回与消费跨进程准入、离线预测的信息可用时点、FeatureSet完整重算分支防降级、标准预测字段绑定和新路径数值复核范围描述。修复待重新定向验证；本记录不冒称最终通过。
