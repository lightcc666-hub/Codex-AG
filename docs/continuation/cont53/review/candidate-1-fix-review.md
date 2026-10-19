# candidate-1失败后最小修复独审

preflight_review于2026-10-19只读复核：三处getattr(config,feature_set_version_id,None)恢复旧SimpleNamespace兼容；其余直接属性读取位于已验证Pydantic或新协议分支；WF携带新字段仍拒绝。精确浏览器清单只新增CONT53，全部旧项及顺序保留，未弱化保护。

root实际定向复验cont53-candidate1-fix：77通过、0失败、14.40秒，输入未变。未启动第二次全集。候选1为408通过7失败后的SIGINT中断（退出2），不是完整结果；旧结果不能转记候选2。

capacity_review独立实测确认在原15GiB累计预算和不删除任何原件的约束下，一次新完整重验资源可行。细节见../planning/retry-capacity-review.json。容量GO不能替代父线程重跑决定或最终验收GO。
