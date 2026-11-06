# RQData 候选结构检查

基线 ad63411ee9425121695dc9c38fae29fef774b2ae，独立分支 continuation/rqdata-candidate-check-20261106。官方依据、停止项及接入条件见 docs/RQDATA_CANDIDATE.md。

无 SDK 安装/导入、供应商调用、凭据、API 路由、后台任务或持久配置。仅使用注入的人工投影；默认不调用依赖。不生成可发布行，所有结果 BLOCKED/0。单位和历史可得时点未查证，故对应生产映射未实现。未改已有导入、影子或交易守卫。

首轮 18 个测试通过，1 既有 Starlette/AnyIO 弃用警告，0.06 秒。独审 /root/review_action_pit 发现 loader 的大写 ValueError 文本可能回显，改为在依赖边界统一固定错误码，并补四类异常及请求计划不可被回调篡改测试。日期覆盖仅针对注入列表，不声称权威交易日完整。

证据保留于 /workspace/cont54-runs/rqdata-candidate-20261106：first.log、committed.log、synthetic-result.json、final.json。最终回归包含候选及既有人工接收审计，具体数字以 committed.log 为准。无前端改动，不重复构建前端；Windows/浏览器/供应商原生均未测试。不推送、不删除现场。

## 官方时点/复权补充

后续分支 continuation/rqdata-time-semantics-20261106（基线 9f6a99a176b62920ab02f751be429261ce122b5a）补充官方默认 pre 与 volume 拆分调整语义，以及 is_data_ready.update_time 只代表最近成功更新的限制。原请求代码始终 none，未增加任何供应商调用；新增稳定阻塞原因 LATEST_UPDATE_TIME_NOT_FIRST_AVAILABILITY。

新增合成默认参数反例：若省略 none，人工桩会将数量减半；实际请求明确 none，保留原值。对把 update_time 或 available_at 注入日线投影的请求均拒绝，并确认不会调用 is_data_ready，输出仍无首次可用时间。首轮 26 通过、1 既有警告、0.06 秒。最终日志另存 /workspace/cont54-runs/rqdata-time-semantics-20261106/，无 SDK、接收或交易变更。
