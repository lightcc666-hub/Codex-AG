# CONT-05 E014 独立审查记录

实际审查者 `/root/baseline_review`，业务实现者 `/root`。本代理只修改授权独立测试和本目录。已读取PRD E014完整原文及main/security/core错误/幂等路径。测试输入中的密钥、认证头、路径均为synthetic sentinel，不使用真实提供商或生产凭证。

## 真实失败与测试夹具更正

初始22项测试实际22 failed（1.13秒），完整日志initial-error-contract.log保留。该数字**不是22个产品缺陷**：部分GET探针追加在应用SPA通配路由后，先返回404而未到探针。实现者发现该测试夹具排序错误后，本代理仅在测试app移除SPA fallback让追加探针可达，未改业务。此事实不掩盖源码中确实缺失的统一retryable/request_id、路由方法错误、格式JSON状态、HTTP头传递与中间件异常边界。

契约冻结后测试要求error.request_id、外层request_id、X-Request-ID一致，中文message/next_action、resource_scope、bool retryable；保留安全task_id/Retry-After，失败重放重新归属当前request_id，同时保留未知写入PENDING不重复副作用。覆盖400/401/403/404/405/409/422/429/503、意外500、SQLite、验证器、Host拒绝及任意提供商认证头不透出。

修正路由夹具后实现初稿29 passed（1.78秒）。随后将恶意message测试扩展到422，因为503已被强制通用消息覆盖，不能拿该成功替代4xx sanitizer验证。35项运行34 passed/1 failed（1.91秒），发现`读取失败/private/synthetic/host/business.sqlite请联系管理员`绕过要求分隔符的绝对路径检测；完整sanitizer-adversarial.log保留。

追加5项结构化字符串测试，在测试app明确将owner token设为大写synthetic sentinel；code、task_id、run_id、details.code、details.field五处均可回显此已知令牌。40项运行34 passed/6 failed（2.07秒），包括前述路径，完整structured-secrets.log保留。不是推测真实密钥已经外泄，而是可重现的公开错误载荷处理缺陷。两类问题作为同一安全边界修复批次提交root，测试期望不降低。

## 后续验收条件

等待修复后重新运行原40项，最终通过须关联冻结源码、输入版本、JUnit和实际命令。前端用户信息范围另由UI代理测试；本审查不把后端测试当作界面已通过。旧需求完成声明范围见historical-status-assessment.md。
