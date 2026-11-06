# 资料候选工作流独立审查

结论：当前修复后审查范围无剩余阻断。tests/test_independent_library_candidate.py 独立 3 项通过（0.86秒），使用实际 TSX 经 TypeScript 转译后的组件/点击处理器，仅替换 React hooks、资源和网络接口。无浏览器、外网、真实数据、Windows或真实服务。

发现与修复：
1. 初始 CandidateExecution 的 pending 仅为 bool，未知结果后身份切换仍会向 api 发第二请求。api.ts 的幂等签名按身份隔离，此调用不能称为沿用原请求。first.log 实际反例 calls 2 != 1 失败。主线程修复 pending 保存最初 TOKEN_KEY 身份，重试先核验一致；final.log 验证切换身份不再调用网络，恢复原身份可以确认原请求。注意这是错误身份重试的复现，不是已证明创建重复后台任务；现有 PRIMARY comparison 路由会复用已有首任务。
2. 静态发现初始执行按钮未将 detail 身份与所选冻结 link 绑定。修复为比较 detail.id / content_sha256 与 link.comparison_id / comparison_manifest_sha256；独立测试验证任一不匹配都禁止执行。
3. 报告仅 comparison_id 与 manifest_hash 同时匹配时启用审查预填，错误身份的 onClick 亦不触发回调。正确报告渲染不自动采取动作；显式点击只带 link 给父组件，不调用写 API。

代码契约核对：comparison GET 平铺 id/content_sha256/attempts，新增 UI 使用契约正确；report GET 的 content 含 comparison_id/manifest_hash。后端 _queue 在查询/复用 PRIMARY 前检查 require_comparison_source_eligible，并保持 require_running、_current、预算、队列等既有门禁。LibraryGovernance 的 onReview 只更新接入卡/比较/策略版本并触碰草稿版本；没有填造许可、证据等级或批准。研究者申请与 owner 决定仍走既有服务端角色规则。主新增旅程用实际独立 Python 计算五臂及发布接口，不是直接填充成功报告；该主旅程不属于本独立三个测试的执行证据。

复现命令（仓库根，复跑请另用新目录）：
```sh
ASHARE_VAR_DIR=/workspace/cont54-runs/library-candidate-review-20261106/var-final .venv/bin/python -m pytest -q tests/test_independent_library_candidate.py --basetemp=/workspace/cont54-runs/library-candidate-review-20261106/temp-final
```

保留限制：hooks/资源/API 为明确替身，不宣称浏览器生命周期、真实前端后端网络联合验收。论文资料与本地组件链接并不证明实现等同原论文，不证明盲测、有效策略、真实前向观察或实盘权限。审查只针对当前增量及相关既有服务契约。
