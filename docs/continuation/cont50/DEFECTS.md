# CONT50 缺陷与保留证据

## 第一轮定向 attempt1（2026-10-16 09:26 UTC）

单次30通过/9失败/1既有warning，退出1；运行前后API/测试/脚本源码hash一致。完整日志、JUnit和输入hash位于 evidence/round1-attempt1；原始运行现场 /tmp/cont50-round1-attempt1 原位保留。非最终全集，不把通过数累加。

- 分页发布前校验错误地按字符串比较UTC `Z` 与 `+00:00` 表示；两业务旅程被阻断。修复按带时区时刻比较，保留来源接收事实。
- 发布故障测试错误期待异常穿透现有错误中间件，实际API契约为HTTP500；并受前述发布校验阻断。修复为验证HTTP500及持久事实恢复，新增真实子进程退出场景。
- Parquet失败保全测试读取了不存在的detail错误封套；修正为现有error.code，原件、hash、FAILED attempt和无快照断言不变。
- 离线五项测试把规范化输出amount_cny送入严格原始输入（应为amount）；修正原始fixture，不放宽解析器未知字段拒绝。

作者与独审另发现并修复/验证：预提交原件后重试必须使用首次持久接收时刻；同名no-op触发器不能通过schema核验；传输幂等fingerprint与域收据分层；离线完整行摘要必须包括参考数据可用/接收时点，不仅业务价量；报告治理subject须绑定完整字段。后续测试证据单独记录，不能以代码已修冒称已通过。

## 第二轮与封存读取修复

round1-attempt2单次41通过/3失败，均为测试封套/字段/幂等头契约错误；原断言意图保留。round2-domain-attempt1单次177通过/0失败，来源快照和完整日志原位保留。独审随后发现manifest验证提前解码规范化行情数组，改为collect_receipts仅校验收据/字节摘要，新增解析哨兵反例；round3-sealed-guard单次26通过/0失败。均非最终全集，不能合并。

## 浏览器预检三次（失败均保留）

ui-preflight-1创建合成主数据失败：instrument_id不符合正式格式，修正为ins_SH_600000并补沪深完整自然日开闭市声明。ui-preflight-2来源创建成功但精确标签定位失败：Field嵌套select使选项文本进入可访问名称；组件25个字段补与可见标题一致的aria-label，既有实验页按可见标题前缀定位并精确选值。

ui-preflight-3于2026-10-16 09:40 UTC单次通过：3页30行、第二页提交成功后响应丢失、查收据/原请求重试、刷新恢复、固定规则研究报告、完整原件/PIT/报告包复核EXACT、错误独立摘要拒绝、撤回后历史收据保留。build/start/browser/stop退出0，停止后diagnose预期退出1；source_unchanged=true。此为新UI预检，不替代最终全部浏览器或后端全集。

## 候选1全集后发现：WAITING可达性（发布阻塞）

c1完整后端2950通过并不覆盖合法WAITING续作。独审按原八旅程发现仅额度耗尽进入WAITING而resume又拒绝耗尽；保留c1完整证据和现场归档后修复。新增owner pause与明确PARQUET_TIMEOUT等待入口，原budget/cursor/received事实不重置；资源超时测试是真实sleep子进程超时故障注入，不声称Arrow自然超时或供应商限流。

修复影响域waiting-fix-attempt1单次29通过；waiting-ui-attempt1在reload后空理由时错误要求resume enabled，产品必填guard正确，browser改先disabled再填理由后enabled；waiting-ui-attempt2真实重载/原文件SHA重附/续作/完整报告旅程通过。未修改业务预期或关闭守卫。修复后的最终全集仍因容量不足未执行，不能使用c1 2950或另6补验拼接为最终通过。
