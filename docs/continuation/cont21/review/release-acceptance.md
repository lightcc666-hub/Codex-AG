# CONT21 发布独立验收

审查者 /root/cont18_review。PASS_SCOPED_LOCAL_RELEASE_VERIFICATION；净化包及远端同步待另行核对，本文不提前宣称上传完成。

最终200源码SHA256 `363e01b58d2a674c077809897fc83487bdb8b0d78e6e4823cf0a111800026483`，14变化文件。所有文件与聚合已复核；所有权允许路径已补齐，14项均符合对应任务契约。5身份实际证据链接存在，root发布任务当时仍REVIEW、其余DONE，root可在完成剩余发布事实后标DONE；不虚构同时5线开发。固定core/domain不再修改。

实际最终记录独立核对如下，均最终363e且日志摘要匹配：

- full-backend：1372个JUnit案例，无失败/错误/跳过；pytest277.30秒，记录器278.394秒。实际含15新独立+4历史发布回归，以及缺日预约后终止子进程再恢复一次的测试，不额外累加。
- frontend-unit-final：10通过；frontend-build-final：成功。
- managed-browser：21个PASS摘要，flows数组合计96，含2组API检查；232.807秒，进程记录移除和API端口关闭均true。
- isolated-replay：145通过，pytest32.77秒、记录器34.386秒。isolated-identity明确实际执行/workspace/cont21-isolated-restore/scripts/verify.py，200源码相同，复用CONT17依赖；最初误用主目录包装器记录留存primary-wrapper-repeat，未当作隔离证据。未证明新依赖安装或Windows。

最终补丁实际字节SHA256 `a88107f1932c04c6bf889918a593f45f7ea8c1a7ec098659c5d2d3720b09af16` 与patch-check吻合，后者记录从090becd基线git apply后200文件一致。原ZIP最终净化包核验另记。浏览器无效token错误等待条件修复仅匹配同一无效请求，不降低401断言；前序失败及37505身份全部保留。

当前工程映射检查PASS零issues：67风险记录、234路由、3冲突。66历史记录只限定承接既有非作者审查与当前执行，新完成时钟水位风险已独立复现并实际回归关闭，不宣称全部历史源码重新审查。独立运行evidence-index check：23有效/23总证据、12完成需求、0问题，凭证publication-independent-check.json。总体需求12完成/179部分/38未实现/5阻塞，与最终中文版本说明一致，没有新增完整验收条款。

已阅读docs/releases/v0.21.0-rc.1.md；同版本恢复、已知合成权益、缺价阻断、跨版本代码不可直接拼业绩、初始现金起点、60会话与真实前向0日、实盘关闭等说明与代码及独立黄金吻合。条款剩余详见clause-assessment.md。当前证据页另行3流程与暂存包/远端证明尚待补充，不能重复加入96。
