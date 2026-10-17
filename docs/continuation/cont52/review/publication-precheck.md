# CONT52 发布内容与引用预检（运行中快照）

独立审查/root/preflight_review。只读检查拟发布CONT52文档/evidence及frozen-source；不读取持久runtime的实际凭据、不回显任何令牌值，不改冻结输入、不运行产品测试。完整runtime及归档按负责人声明不上传Git。

## 凭据检查

扫描当时CONT52共599文件，其中evidence约571文件，包含候选冻结源码及当前开发/最终日志；扫描私钥头、GitHub/OpenAI/AWS/JWT形态、Bearer字面量、常见凭据键赋值与敏感文件名。没有发现auth_tokens.json/.env/私钥文件，未发现运行密钥或供应商令牌形态。

仅3处Bearer字面量命中，均与现有源码完全一致的测试夹具：

- evidence/candidate-1/frozen-source/tests/test_cont06_independent.py:174：故意注入内部异常的脱敏负例字面量，非运行凭据。
- evidence/candidate-1/frozen-source/scripts/browser-errors-test.cjs:37：无效认证测试字面量。
- evidence/candidate-1/frozen-source/apps/web/tests/api.test.mjs:55：前端API测试字面量。

未在报告保留任何匹配值。源码中生成/读取令牌的代码不等于实际运行凭据；冻结副本按清单没有包含runtime/auth文件。

边界：这是模式扫描，不保证识别任意未知格式秘密。两张开发浏览器PNG没有完成像素级审查；对round3-browser-attempt2/cont52-stress-matrix.png的只读OCR在20秒上限超时并被终止，没有产生通过结论，也未继续重试。round3-browser-attempt1/cont52-browser-failure-1792238129660.png同样尚未像素核验。发布前需核这两张图及随后新增的最终截图/日志；不能以当前文字扫描替代完整最终发布内容审查。

## RELEASE及版本说明引用

RELEASE.json列出的以下路径已存在且非空：review/acceptance.md、CONT51/CHECKPOINT.md、CONT52/DEFECTS.md、planning/final-source-candidate-1.json、docs/releases/v0.52.0-rc.1.md、planning/RELEASE-v51-before-update.json。acceptance目前含待完成/运行中描述，不是最终通过声明。

RELEASE.json的backend_evidence指向evidence/candidate-1/round-4/final-backend.json，此时尚不存在，属于完整后端仍运行、待生成的相位终态收据；不能创建占位PASS补链接。用户已知后端出现F，实际失败详情及完整收据以运行结束为准。版本说明的acceptance与RUNBOOK Markdown链接均存在。

最终前必须重新检查：实际终态收据、最终接受结论、构建/浏览器/包/保全新增证据引用和新内容凭据扫描。如果产品修复产生新候选，冻结元数据及RELEASE引用要随新候选重新验收，不能沿用candidate-1的失败结果冒充通过。
