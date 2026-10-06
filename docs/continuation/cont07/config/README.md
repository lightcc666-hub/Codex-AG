# CONT07 日线研究配置切片

实现者：reference_ui；范围：RQ-P052 的日线研究参数子集，需求仍为 partial。模型、数据处理、预算及实时风控的通用配置发布未实现，本切片不扩大交易权限。

设置与审计提供十三个带单位的原始文本参数，保存校验草稿、CAS 更新、原始/解析/基准差异预览、明确发布不可变版本。发布绑定草稿版本与预览摘要。回退从历史版本生成新草稿，仍需预览并另发新版本。并发冲突显示最新原始字段值，用户明确重新读取再手动应用，不自动覆盖。

`/research-configs/drafts` 支持 GET/POST，`/{id}` GET/PUT，`/{id}/preview` GET，`/{id}/publish` POST；`/research-configs/versions` 与 `/{id}` GET。PUT 必须 expected_version；发布必须 expected_version、preview_sha256。发布记录保存模式、作用域、原始输入、解析值、单位、发布人及摘要。不兼容 schema/scope 即使摘要正确也拒绝读取或用于回退/实验。

实验创建明确选择 configuration_version_id；服务端使用发布版本参数，拒绝冲突的内联参数，运行 manifest 固定配置来源与完整参数。复制实验默认保留原版本，可明确选择新版本重新评价。旧客户端继续接受内联/默认值，manifest 标注 LEGACY_INLINE_DEFAULTS。

## 验证记录

- backend-first.log：首次 5 失败 / 7 通过，发现新数据库 object_versions 未初始化；修复创建草稿前初始化版本表。
- backend-second.log：修复及模式兼容测试后 14 通过。
- frontend-build.log / frontend-tests.log：构建通过，现有 10 个前端测试通过。
- browser-first.log 与 browser-first/config-browser-summary.json：首次真实 API + worker 浏览器四流程通过，两个合成数据回测报告绑定不同发布版本，旧实验未改变，回退生成第三个版本；生命周期清理通过。
- backend-final.log：增加最新字段断言后的集成中间态 14 个 500；根因是同期 api_response 发布注册尚未完成，独立诊断为 ARTIFACT_OWNER_NOT_COMMITTED。此记录不是最终失败归因于配置模块，也不作为最终通过证据。待主代理集成注册完成后的聚合测试为最终门禁。

浏览器四流程：原始/解析值预览与明确发布；发布配置实际 worker 报告；新配置重新评价且旧实验不变；历史版本回退为新不可变发布。脚本 scripts/browser-config-test.cjs，不使用运行时源文件篡改。

未接入外部数据或真实券商；合成回测仅证实工程行为，不证明盈利。Windows 部署未在用户电脑验证。

集成注册就绪后复验：backend-integrated.log **14 通过**，包括最新冲突费用字段断言；browser-integrated.log 与 browser-integrated/config-browser-summary.json **4 流程通过**，已走新增响应缓存/产物提交中间件。真实 API、worker 启停与端口关闭通过。此前中间态失败已恢复，源码未为此重试修改。
