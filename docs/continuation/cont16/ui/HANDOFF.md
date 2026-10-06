# CONT16 UI 交接

状态 REVIEW，作者实现与验证完成，等待 root 统一集成及独立复核。

## 实际变更

WalkForwardResearch.tsx：明确启用成本后连续组合协议；六项已有不可变版本选择、手工 exit/schedule 契约，空默认不代选；开发/最终独立账户提醒；显示三臂独立评价、成交费用、逐日现金持仓、跨折账本边界及冻结协议。最终数值仅在显式 GET 后显示；原幂等未知请求和访问/撤回保护不变。

scripts/browser-walkforward-portfolio-test.cjs：新增五条真实链流程。旧 browser-walkforward-test.cjs 未修改。root 负责将新脚本加入统一 runner。

## 实际验证

- build-first.log、build-boundaries.log：两次构建 exit 0。
- frontend-unit.log：10 PASS。
- browser-first.log：首轮 RED，隐式标签包含 select 文本导致 exact:true 定位器超时；截图确认控件已渲染。未进入开发任务，无财务错误。改为同项目既有标题前缀定位，无改变预期门槛。原日志、截图、清理记录保留。
- browser-second.log 与 browser-second/walkforward-portfolio-browser-summary.json：五流程 PASS，退出码 0。候选实际 4 笔成交、76.19 元交易费用；可交易等权 5 笔、36.27 元；现金零成交/零交易费。均为明确合成 fixture，不代表现实收益。
- 第二折持仓非空，账本前缀逐分现金和逐股数量均独立核对；全开发账本仅一条 INITIAL_CASH，空档保留待执行状态。最终初始 NAV 120000.00 元，与开发初始 100000.00 元独立。
- 显式选择与最终 worker 完成之前无 final-report GET；任务轮询只返回保护占位；主动读取后模型身份及无重训/重选断言通过。版本原参数与 bundle 内实际报告保持一致。
- legacy-browser.log 与 legacy-browser/walkforward-browser-summary.json：旧五流程 PASS，退出码 0。
- 两轮成功 browser 及首轮失败均由管理器 stop，进程记录移除且端口关闭。

源码哈希 source-sha256.json。仅合成研究，不作盈利/盲测声明；实际费用是显式合成假设。当前作者范围无剩余阻塞。
