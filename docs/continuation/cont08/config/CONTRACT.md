# CONT08 模型配置与预算界面契约

负责人 reference_ui。本切片扩展 RQ-P052 的本地模型训练配置；日线配置路由保持独立。数据处理、实时风控等配置族未覆盖，P052 仍须 partial。

`/model-configs/drafts` GET/POST；`/{id}` GET/PUT；`/{id}/preview` GET；`/{id}/publish` POST；`/model-configs/versions` GET 及 `/{id}` GET。草稿提供 name、raw_input、可选 base_version_id；PUT 要求 expected_version；publish 要求 expected_version 与 preview_sha256。原始字段全部文本：factors、lookback、horizon、candidate_alphas、max_rows、max_seconds。因子与 alpha 采用明确逗号列表；解析为受验证的列表、整数和有限数值。空值、未知因子、重复候选、非有限数与超限资源拒绝。历史版本回退产生新草稿并另行发布。

模式 local-ridge-config-v1，作用域 local_model_research_only。已发布版本禁止 SQL 更新/删除；摘要、模式、作用域和 raw/parsed 一致性须核验。CAS 冲突保留本地草稿，最新原始字段供人工核对。

模型实验接受 configuration_version_id；发布参数权威，显式内联冲突拒绝。configuration_snapshot 固化 origin、version_id、version_sha256、effective_parameters、scope、raw_input，并独立保存摘要。旧客户端使用 LEGACY_INLINE_DEFAULTS，冻结原有 20000 行/30 秒限制。worker 使用冻结的 max_rows/max_seconds 与候选参数；model artifact 留存配置快照，包含任务身份的预算快照保存在独立 run_manifest，确保同输入数值模型产物仍可重现。变更配置后须创建新实验评价，不覆盖旧实验。

任务预算由 root 的 jobs.enqueue 单点调用 diagnostics 的 reserve_training。models.training_limits(result) 给出资源限额和配置版本摘要；实验、任务 payload、run_manifest 运行清单保留同一 budget_snapshot，worker 通过持久预算记录验证。禁止模型路径重复预留。已知外部 API 零调用费不等同于本地总成本为零。

设置页另提供 BudgetConfig：货币类别与训练资源类型的原始字段编辑、事实余额/尝试记录、CAS 预览发布和历史版本新草稿回退。只有 owner 可写（服务端权限）；不重置已花费、预留、尝试事实，不自动购买服务。

允许文件：models.py、model_config.py，ModelConfig.tsx、ModelResearch.tsx、BudgetConfig.tsx、Operations.tsx；test_model_config.py、经 root 许可的 test_models.py 单行真实队列 payload 修订，browser-model-config-test.cjs。本目录保存实际检查记录。核心 jobs/预算/权限/注册由其他明确所有者控制。

## 实际验证与修复记录

前端构建和原有 10 个前端测试通过。backend-first.log 记录 26 通过 / 1 等待 jobs 预算挂接的 500。集成后 backend-integrated.log 52 通过 / 1 可复现性失败：把每次任务预算 ID 放入数值模型文件导致相同输入产物摘要不同。已将预算移至经 publisher 核验的 run_manifest，保留模型文件的配置与数值确定性；backend-second.log 53 通过，原有可复现断言不变。

浏览器前三次验证记录全部保留：第一次 select 精确 accessible label 与实际包含 option 的标签不符；第二次 JSON.stringify 对象键顺序造成结构相等误判，改用 isDeepStrictEqual；第三次发布响应后表格异步刷新未结束即点击，实际选到新插入版本。数据库证据表明新版本没有覆盖历史，第三次实际 worker 与配置/预算核验已通过。最终脚本明确等待新版本行可见，再选原版本并确认原 lookback=3 后保存。依三轮上限不自行执行第四次；主代理授权在统一集成验证轮运行最终脚本。

最终浏览器脚本包含六条实际链路：模型 raw/parsed 发布；资源预算政策预览发布；所选配置实际 worker 产物；新配置不改旧实验；模型回退另发版本；预算回退保留累计尝试事实。此处不提前宣称最终六条全通过；以主代理最终聚合结果为准。
