# 候选1最终门禁读回：尚未整包验收

独审实际读取原始JSON/log/JUnit及coordinator，未启动测试、服务或并行进程验收。当前完整browser由root单独运行，包和归档仍待终态，不提前声明整包PASS。

冻结source `c6130fbdf3d3334c69b638c7758e2ea192d94198d0192e52fbb391dbe69d3dc6`，445文件与6项metadata/锁摘要重新计算均匹配。已结束三阶段的实际日志SHA、当前payload_inputs均匹配；source/payload/history/helper unchanged四项均true。

| 阶段 | 实际独立读回 |
|---|---|
| 后端 | 2896 testcase，0 failure/error/skipped，日志2896 passed/2 warnings，pytest1246.40秒，wrapper1248.108秒，2026-10-16 07:23:59 UTC结束，exit0 |
| 前端 | 44 passed，0 fail/cancelled/skipped，wrapper2.478秒，exit0 |
| build | wrapper7.580秒，exit0 |
| 最终名单预检 | 4 testcase，exit0，记录files完整等于445冻结 |

证据位于 `evidence/candidate-1/round-4/final-{backend,frontend,build}.{json,log}`、backend.xml及对应coordinator；名单预检位于round-3/release-preflight。后端数字来自本次完整单次结果，未拼接stage3、smoke或历史v48通过数。

等待完整浏览器生命周期及全部脚本、20类隔离包、当前运行现场完整保全与独立SHA/样本读回。最终acceptance需整体验证这些结果及历史保留、234完整范围后另行形成；当前不授权发布或改写RELEASE为通过。

## 07:30:47 UTC 只读容量复核

实际 /workspace 761,524,224 B，/tmp 3,464,155,136 B。445源码及全部6项metadata/锁仍匹配；backend/frontend/build终态PASS及unchanged保持，browser coordinator仍RUNNING，无finished_at/exit_code。包及归档receipt尚不存在。本次未运行测试/服务、未删除或改变冻结文件。

包helper的/tmp至少0.5GiB条件当前有余量，但仍须执行前重测与实际20类结果。归档helper固定要求workspace512MiB reserve +250MiB全输出预算，即799,014,912 B；当前不足 **37,490,688 B**。因此按当前审定脚本不能执行归档，也不能把预计压缩较小等同通过现有启动门。需待浏览器正常结束后再次测量；若仍不足，由root提交具体非删除预算/保全方案再审，不自动降低原预算或使用任何旧清理授权。当前无删除权限。

## 完整浏览器已独立读回

candidate-1/round-4/final-browser 实际07:31:29 UTC exit0，436.927秒，source同445冻结；实际log SHA与JSON匹配，当前全部445源码及payload输入仍匹配。静态枚举validate-release为44个不同Node脚本，顺序短路执行；最终exit0及原始PASS日志说明完整执行链成功。证据目录有45个summary（summary数量不是脚本数量），无非PASS status。管理stop exit0，随后diagnose exit1为已停止/无进程记录及故障演练保留状态，未将它冒充健康服务仍运行。

新增cont49 summary PASS/9旅程。实际下载report规范文本SHA `54c73db184845614bbd4e097e78f8e1f7a923fab8a8d24fe9f5546958cebd35c`、history规范文本SHA `e90beae87ef3779d803745e17a956dbe1c2e4ee33a0188ff63e3dd5d58c420fe`，均由独审重算且与各自独立AUTHENTICATED_EXPORT_UI锚、信封摘要相同。包验证仍由root原单进程进行，未由独审另跑离线CLI。归档原预算不足问题另与campaign_contract仅只读规划，未执行/改原脚本或降低reserve，仍无删除权限。

## 隔离包首轮真实失败

实际读回07:31:50 package-result FAIL，cases=[]，首项rule_baseline-unified为NOT_RUN/RESOURCE_OR_ENVIRONMENT_DIFFERENCE；不能将完整浏览器成功替代包成功。source仍c6130f...，原失败包/结果须保留。

纠正必须从当前冻结API真实重建15个研究/治理/共同预算导出，使用独立新runtime和输出路径、保留原场景/家族范围及锚来源，不直接改写旧bundle的identity字段、不更改复现守卫或预期EXACT。其余5项使用当前完整浏览器实际账户/月报/研究集成/期间报告/完整期间历史下载及独立锚，各自只承担其历史或本地模拟资格。准备新输入后应在新attempt执行原20项包harness，原失败不覆盖。当前仅原则审查，实际新输入及包结果待作者/root完成后独立读回。

归档候选方案可先在/tmp完成压缩及全流验证取得实际大小，再按workspace实际可用额复制已验证归档及完整manifest/样本/receipt；仍保留512MiB reserve、总输出250MiB上限，不能只看压缩文件大小。具体新脚本尚待独审，原helper不能按不足的启动预算直接执行；不删除source/旧证据。
