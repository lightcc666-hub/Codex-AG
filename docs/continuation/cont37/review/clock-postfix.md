# CONT37 大结果按需详情：修正后单次验收

**PASS，7条新用户流程及原CONT33的5条流程通过。** 这是用户追加授权的修正验收，不替代前两次诊断，也不关闭原CONT36首次轮询超时的未知根因。

独立代理 `/root/clock_diagnostic` 编写 `scripts/browser-cont37-job-details.cjs`，在同一监督执行环境串行运行该脚本、原 `scripts/browser-cont33-queue-clock.cjs`；新脚本建议放入最终完整浏览器套件的CONT33之前。产品代码由根代理实现，本代理没有修改产品、构建产物或原CONT33断言。

使用原已停止合成 runtime 的新副本 `/tmp/cont37-clock-postfix-mj9qvs2v`，按正式离线时钟预览/批准恢复健康基线。服务 start/stop 都为0，结束进程记录已移除；监督总耗时29.596秒。静态产物为 `index-CsYf7xCT.js`；代码与重点文件hash见 inputs.json（其中“unchanged v36 synthetic stopped runtime copy”描述夹具来源，产品代码为本轮修正，不表示旧代码）。没有填满磁盘、修改宿主时间或操作真实数据。

## 用户可验收结果

- 页面进入及正常轮询均仅访问 `/jobs?summary=true`；未默认读取 `/jobs` 或单任务详情。测试期API oracle独立使用APIRequestContext，未与页面自动请求混淆，完整页面请求序列见 network.json。
- 摘要的每个字段逐项与完整API比较，包括error、status、attempt、fence、worker、lease_until、cancel_requested等；摘要不含payload/result。
- 在现有终态任务中选择完整规范JSON最大的一个，明确展开后才有单job GET。页面JSON经解析与原单job API深度相等、规范化SHA256一致，不截断、不丢诊断字段。
- 关闭卸载完整JSON节点；重新展开发出第二次单job GET，再次深度一致。测试结束再次关闭。
- STOP不变、live_enabled=false、浏览器无pageerror。

| 实际记录 | 数值 |
|---|---:|
| 原完整列表 JSON UTF-8 序列化字节 | 11,689,918 |
| 摘要列表 JSON UTF-8 序列化字节 | 14,433 |
| 默认关闭页面 textContent 字符 | 6,430 |
| 默认关闭任务详情 PRE | 0 |
| 最大单任务完整 JSON 字符 | 5,829,538 |
| 展开后页面 textContent 字符 | 5,835,968 |
| 关闭后页面 textContent 字符 / 详情PRE | 6,430 / 0 |
| 首次打开至完整JSON读取和一致性验证耗时 | 5,157ms |

字节指标是API返回JSON在测试端重新序列化的大小，不是HTTP压缩包字节或网络带宽。旧诊断的23,368,814字符是Playwright快照字符串总数，含少量标签/属性文本，与这里body.textContent计数定义不同；两者均明确显示旧关闭详情载有巨大结果，新关闭详情为0 PRE。单次测量不代表全系统P95或任意机器的性能承诺。

被核对最大任务的规范SHA256为 `350a8a1c6928c532213e5322c2c5b924fc712a606cebcd00cb9e64e5505eb16b`。结果正文未写入日志或报告。

## 时钟原断言

未修改原CONT33脚本的12秒可见性断言。新观测故障后4.704秒发起轮询，4.711秒收到RECOVERY_REQUIRED，4.712秒请求完成；随后4.960秒已出现reload后的请求。根据脚本顺序，原断言及本地维护说明检查已在reload前通过，故本样本受限DOM可见性完成不晚于约4.960秒。原脚本没有独立MutationObserver时间，不能把API时间当精确DOM首次绘制时间。

此结果证明已知隐式传输/渲染成本被移除，完整详情仍可获取；**不能反推原CONT36超时唯一原因就是大JSON，也不能抹去CONT37诊断一次FAIL、一次PASS。** 后续最终冻结版本仍须完整适用回归。

## 证据

`clock-postfix-run.log`、`clock-postfix-run/lifecycle.json`、`inputs.json`、`cont37-job-details-browser-summary.json`、`cont37-job-details-network.json`、原 `cont33-queue-clock-observations.json` 与两份截图/summary。所有新产物扫描本次合成token未发现明文泄漏。复核清单见 `clock-postfix-manifest.json`。
