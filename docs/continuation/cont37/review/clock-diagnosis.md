# CONT37：时钟页面轮询超时的有界独立诊断

结论：**本轮再次复现原 12 秒断言超时，但原 CONT36 首次失败根因仍未闭合。** 已得到可验证的产品性能改善方向：风险页任务列表当前展开每个结果产物，并把完整结果 JSON 放入关闭的详情 DOM。不能以随后一次 PASS 代替原因证明，也不能把 Playwright 超时与后端未阻断混同。

## 边界与输入

独立代理 `/root/clock_diagnostic`，需求 RQ-E052（时钟异常可见性）关联 RQ-E043/E045（控制查询资源余量）。读取 AGENTS、PRD 相关恢复/性能要求、Plan 既有 CONT33—36、agents 角色/任务契约/workflow；仓库 `.agents/skills` 不存在。只修改本目录报告及 `cont37/evidence/clock-*`，未改产品源码、历史或发布元数据。根代理并行开发，未并行启动其他真实服务。

两次均由各自一个监督 exec 启动、浏览器检查、finally 停止同一自有 API/worker，复制 **已停止的合成** `/tmp/ashare-release-gqdwub3i` 到新目录；复制后通过正式停机时钟恢复预览/批准建立健康基线，再仅注入既有 `QUEUE_CLOCK_SYNTHETIC_BROWSER_FAULT`。未修改宿主时钟、填满磁盘、变更真实业务数据或新增模型调用。服务结束后 stop=0、processes.json 移除。监督脚本及日志全部保留。

HEAD 为 `c6092bc354a9ed47d51cd29aebe939c3c436350a`，浏览器始终加载既有 v36 `index-BSVwek3l.js`；重点源文件、脚本、构建 JS 的 SHA256 见两次 `inputs.json`。因根代理并行写 CONT37 源码，不声称整个工作树都是干净 v36；这不是最终发布回归。实际浏览器观测窗口分别为 UTC 05:38:08.530—05:38:24.377、05:39:02.257—05:39:34.962。根代理核对本轮 worker/checkpoint/jobs 核心改动发生在05:40:15之后，晚于两个诊断窗口；仍以记录的重点文件哈希与实际静态产物为准。

## 原历史与现有代码事实

- 原 CONT36 `round-4/final-browser.log`：最后 CONT33 脚本的 `getByText(/队列已受限，等待核对恢复 · 时间代际/)` 在 **12000ms** 超时；其服务日志有 queue-clock 200、worker claim 409，停机诊断 RECOVERY_REQUIRED。缺少当时响应体、DOM 时间和主线程观测，不能断言是哪一层迟滞。
- CONT36 后续成功观测：异常后约 4.643 秒响应头返回 RECOVERY_REQUIRED，requestfinished 约 7.467 秒，响应头到完成相差 2.824 秒；成功不抹去第一次失败。
- `QueueClock.tsx` 独立调用 `useResource('/queue-clock',5000)`；`api.ts` 中轮询是完整请求/JSON 结束后另等 5000ms，既非固定周期，也不存在一个全页 Promise.all 的返回屏障。
- `Operations.tsx` 风险页同时轮询任务；为每个关闭的 `<details>` 立即计算并渲染 `JSON.stringify(j,null,2)`。`jobs.py` 的列表调用 `decode(...,var_dir)`，会通过 read_payload 展开外部结果产物。**jobs 表中 result 字符串小不代表 HTTP/DOM 结果小。**

## 本轮两次实测（均保留原 12 秒断言）

| 观测 | 第一次自然时序 | 第二次自然时序并加 trace |
|---|---:|---:|
| 监督退出码 | 1，原断言 FAIL | 0，原断言 PASS |
| API/worker stop 退出码 | 0 | 0 |
| 异常后首次轮询 request 事件 | 8.413s | 详见 observations |
| 异常后 RECOVERY_REQUIRED response 事件 | 8.686s | 5.991s |
| DOM 文本变为受限 | 9.048s | 6.091s |
| 顶层收到断言 PASS | 无，超时 | 17.549s |
| 总监督耗时 | 18.916s | 35.936s |

第一轮在 DOM 9.048s 已显示受限后，原定位仍超时。因此这次失败不能解释为后端没有返回受限状态。第二轮 trace 显示原 expect 内部 start=1865.757ms、end=13803.801ms，即 11.938s，之后序列化快照等开销使顶层调用在17.549s才收到PASS；不能据此宣称符合12秒用户时延。第二次额外追踪也会扰动时序，不能把两轮直接视为严格性能对照。

第二轮变化时 DOM 节点813个，状态元素为非零宽高的 `p[role=status]`（宽1148、高22.390625，visibilityState visible）。trace 的 `after@call@35` 快照总文本串 **23,368,814字符**（计数含少量标签/属性字符串），单个关闭 DETAILS/PRE 文本 **5,829,538字符**，15个 PRE 超过50000字符。全页节点数并不大，但隐藏详情文本很大。可复核归属包括 walkforward_development、portfolio_comparison 等已有合成任务。原 45 条任务及小 result 引用不能代表展开后的成本。

这是明确可重现的资源使用事实；尚未用删减/懒加载的产品版本做前后对照，**不能声称这些文本已经被证明是首次 CONT36 超时的唯一根因**。浏览器任务调度、文本定位和 trace 序列化开销之间的份额没有隔离测量。

## 建议与可验收标准（建议未执行）

1. 保留完整 `/jobs/{id}` 及不可变结果；风险页增加/采用不展开产物的任务摘要列表。不能为减负删除历史结果或隐去 UNKNOWN/STOP。
2. 详情在用户明确展开时才请求和渲染；隐藏的行不预建巨型 JSON。错误可见，不把坏产物变成成功。
3. 用同一停止合成夹具分别记录摘要 HTTP 字节、隐藏 DOM 文本、端到端时钟状态更新及原12秒断言，验证可见性与既有任务详情权限/脱敏/取消行为。保留旧失败与新版独立对照；若只是一次PASS仍不能闭合原事件根因。

预算已用完两次真实浏览器诊断，不再启动第三次。产品修复需由根代理另行纳入范围、实现和独立验收，本报告不越权改源码。

## 证据与隐私

`clock-run-1.log`、`clock-run-2.log`；每个目录含 lifecycle、inputs、原 observations、API/worker日志及截图。`clock-analysis.json` 由 `clock-analyze.py` 离线生成。第二次 `clock-trace.zip` 已替换合成登录令牌并移除所有图像资源（登录填值阶段截图可能含令牌）；其余结构、时间、结果与 DOM 文本保留。未发布原始含令牌 trace。最终浏览器页面截图在登录后拍摄，不含令牌。

本轮失败属于 CONT37 诊断；CONT36 初次最终浏览器 FAIL 及其后成功、CONT35 各自失败和 CONT34 2170/2 均各自留痕，不能相互替代。
