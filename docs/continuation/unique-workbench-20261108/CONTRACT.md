# UNIQUE 合成工作台接入

基线 ad8a326e6032630a9191e07eb8420f60cd831a61；独立分支 continuation/unique-workbench-20261108。

目标：现有中文表单可显式选择 FROZEN_UNIQUE_V1，复用实际创建、计算、报告和有限重试 API；不自动运行。任务链：只读资源与接口审计 → 能力描述/容量校验/表单 → 组件与真实 API 合成旅程 → 独立审查 → 匹配构建及本地精确提交。

修改范围：platform.py 的只读诊断、现有前端表单/额度面板及共享校验、关联测试、必要中文说明和对应构建产物。订单、账本、准入、额度、恢复核心不变。独立复核由 review_action_pit 执行。

验收：NONE/IN_PROCESS 默认不变；能力/身份/额度不明拒绝新的 UNIQUE 请求；创建只登记、不自动执行；明确 Linux 合成范围、额度与有限恢复边界；实际 API 与 TSX 事件旅程验证创建、worker、一次显式重试、报告和反例。测试是 Linux、ASGI/管道/静态渲染，不是浏览器或 Windows 原生验收。

预算：开发盘保留 1 GiB、净增控制 8 MiB；/tmp 本轮增长上限 384 MiB，内存余量至少 2 GiB；每批 900 秒。监控只可停止本轮子进程。测试缓存与运行数据仅 /tmp 新私有目录；开发盘只留精简日志。不得删除现场、备份、归档、推送、接入真实行情或交易；不改 H 股未提交文件，真实观察增量 0。

已读指引：AGENTS.md、PRD.md、Plan.md、相关 ADR、agents/roles.yaml、workflow.yaml、task_contract.schema.json；前几轮已读并沿用，本轮重读 AGENTS.md。仓库 .agents/skills 不存在。
