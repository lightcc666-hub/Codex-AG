# 后端合同收敛后的本地验证

当前 source-sha256.json 对应局部构建与32项前端测试通过：
- build-5：cwd /workspace/Codex-AG，npm run build，ENOENT，无编译。保留命令cwd错误，不能将shell tail退出0视为构建通过。
- build-6 / test-3：cwd /workspace/Codex-AG/apps/web，实际命令 `npm run build > /tmp/cont46-ui-build-6.log 2>&1 && npm test > /tmp/cont46-ui-test-3.log 2>&1`，工具退出0；构建PASS，32 tests PASS。

修改包括 protocol.spec.name、输入字段长度、当前 detail.reassessment 独立于历史 summary 展示，以及固定假设诊断行、未知p值和未校准限制。独立浏览器仍待验证，未运行任何API/worker服务或后端全集。早期失败日志不覆盖。
