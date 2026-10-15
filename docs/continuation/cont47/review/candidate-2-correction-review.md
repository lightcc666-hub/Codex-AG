# 候选1实际失败与候选2最小修正独审

当前无最终PASS。独立只读核对候选1最终日志：2757 passed、2 failed、2 warnings，1385.38秒；失败为cont17完整浏览器清单缺新入口及cont28真实checkout包声明ledger0与实际schema1不符。不得将2757项成功与定向修复拼成最终全集。

候选1已封存源码与元数据、辅助文件及原运行证据；独审逐项重新计算candidate-1-preservation.json列出文件SHA全部一致。原409文件冻结bcde6049...继续保留，不改旧失败记录。

最小修正审查：

- cont17预期tuple仅在cont46后加入cont47-browser.mjs；所有其它脚本顺序、精确相等、生命周期、token脱敏和失败清理断言未变。
- cont28仅实际actual-a/actual-b当前checkout夹具将ledger读写声明为1。旧schema()及历史合成v0契约不变，不为让新版跑通而抹去旧版覆盖；真实迁移/回退断言继续保留。
- 新release-preflight.py固定运行整个独立清单文件，拒旧路径覆盖、锁排他，经verify绑定当前source/deps，并从AST提取全部测试与JUnit名字/数量精确比较，零failure/error/skip。预期清单仍独立硬编码，未从产品生成同错同过的oracle。
- finalrunner要求同源依赖预检PASS和完整JUnit，再允许昂贵门禁；任一源变化导致证据过期。该快速预检不能替代修正后全后端，仅尽早捕获脚本入口维护遗漏。

root报告当前可用容量约1.84GiB，低于第二次完整后端6GiB门槛。第二全集尚未启动；此处未执行测试、归档或删除。可推进小型定向/其他已授权门禁，但发布PASS必须等修正后同冻结完整后端。任何新目录删除仍需独立新授权，不能复用此前v44授权。

## 最终包第一次失败：旧输入身份不能冒充当前源码

独立只读核对：首次package-result为FAIL、cases为空，rule_baseline-unified.log为NOT_RUN/RESOURCE_OR_ENVIRONMENT_DIFFERENCE。实际输入引用CONT46原reconstruction-inputs，其bundle.identity列全apps/api身份；至少core/ledger/main/platform/security五个既有文件已与当前冻结不同，新增模块也属于当前身份集合。unified_replay在identity或environment不等时明确拒绝，不能把这次拒绝视为引擎计算失败，更不能删除guard、重写旧bundle identity或降低EXACT门槛。

可接受修复方案：在当前冻结源码和锁定环境重新实际生成原15个命名case，再加当前浏览器账户/月史两份真实导出及独立响应锚；保留原17case覆盖、全部旧输入及失败产物。新生成仍须来源证据和独立anchor，不能只替换身份字段。

已在review/package-attempt1-preservation.json记录首次package目录、final-package封套及原归档SHA。最终readback仅PACKAGE_EV改为candidate-2-resumed-package2/round-4，归档改v0.47.0-rc.1-package-attempt-2.zip；其余门禁继续candidate-2-resumed。17case门槛未变。只做AST/只读核对，未执行生成、测试或最终验收。
