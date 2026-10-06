# CONT-04：证据索引、报告和恢复契约

原文依据：PRD RQ-E063第1357行；相关过程为RQ-E019第1142行、RQ-E040第1263行。目标是核验工程记录的一致性，不以记录通过替代需求内容验收。

## 索引字段与真实运行来源

规范文件为`docs/engineering/evidence_index.jsonl`，每行遵循`docs/engineering/evidence-index.schema.json`，包含：evidence_id、requirement_ids、case_ids、code_version（完整源码清单SHA256）、environment、data_version、command、started_at、result、artifacts（path+sha256）、reviewer（identity+kind+具名复核工件）、limitations、run_record（path+sha256）。不使用文档生成日期替代执行时间。

运行记录使用增强的scripts/verify.py v2：在实际命令执行前固定源码、依赖锁和显式`--data-input <仓库内文件>`摘要，结束保存真实退出码和日志。data_version为`repo-input-v1:`加仓库源定义夹具清单及显式输入清单的联合SHA256。它是具体输入版本，data_scope另作范围说明；未声明的外部数据不因此被版本化。索引的代码、环境、数据范围、命令、开始时间、结果必须与该运行记录相等。缺v2完整源码范围或具体数据版本、源码/锁/显式输入变化、日志损坏均不能作为当前通过证据。旧v2格式仍可由原检查器作历史源码核验，但缺data_version/data_inputs时不得支持索引里的新完成声明。测试nodeid以`tests/文件.py::用例名`记录时，必须出现在关联JUnit的实际通过用例中；缺失、失败或跳过不支持该用例通过。

复核身份是具名声明，不是电子签名或身份认证；程序核验复核工件路径/摘要，但独立审查结论仍由实际独立代理作出。没有独立复核的作者记录可以保留，不足以消除“已完成但没有有效证据”的告警。机器核验不自动把任何需求改成implemented。

## 开发工具与页面

- `python scripts/evidence-index.py build --plan <JSON映射文件>`：从真实v2记录提取字段及实际工件摘要。映射明确需求/用例/数据范围/复核工件/限制，不能把全文测试通过随意分配给无关需求。
- `python scripts/evidence-index.py check --report <报告.md>`：只读重查；退出0表示本检查范围无不一致，1表示FAIL，2表示UNVERIFIABLE。输出JSON及可选简明中文Markdown。
- `python scripts/evidence-index.py recover --sha <已保留索引SHA256>`：显式恢复到摘要一致的历史索引。不覆盖损坏历史，也不执行证据中记录的命令。
- 设置与审计页面显示当前报告、问题与需求编号，提供重新核验与鉴权下载；API为`GET /api/v1/engineering/evidence/report`与`.../download`。每次读取都重新核验，响应no-store。空索引不显示通过；有已完成需求却缺证据时显示FAIL。

示例命令在项目目录使用已有`.venv/bin/python`（Windows脚本未实测）：
```sh
.venv/bin/python scripts/evidence-index.py check --report docs/continuation/cont04/current-evidence-report.md
```
如果当前矩阵仍有历史完成声明但没有新版本有效证据，命令退出1是正确检测结果，不应删除问题或换用旧日志让报告变绿。

## 提交、篡改与恢复

索引内容按完整SHA256保存在`docs/engineering/evidence_history/`；重复内容不覆盖历史。通过结构、需求ID及安全路径预检后，分别原子替换活动JSONL与提交摘要清单。两文件替换之间中断可能导致摘要不一致，但检查必须失败，不能显示半提交成功。恢复仅使用现存摘要一致、结构有效的历史版本；恢复后仍重查当前源码和工件，因此恢复旧索引不代表旧证据自动变新。

未知需求、重复证据ID、缺必需字段、非有限JSON、越界路径、丢失工件或发布路径符号链接在发布前拒绝，不改旧索引。活动索引/日志/复核工件/运行记录篡改、源码增加或变化、依赖锁变化、错误的时间/命令/数据范围标注、JUnit失败/缺失用例都产生明确不一致。源文件和日志为可读取开发工件，不能含真实令牌；索引/报告不复制日志正文或执行其中的指令。

本轮资料均为本地源码、实际工程运行和明确标记合成夹具。真实数据/模型服务、Windows、券商、付费许可、前向观察没有因为工程索引完成而通过。原CONT-03及更早记录保留为历史，当前证据不可借其文件存在自动通过。
