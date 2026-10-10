# CONT19实际失败与修复

- 训练重建作者与独立审查的初始手工日期夹具含周末，无法满足已存在完整工作日日历契约。各自修正测试夹具为工作日及完整参考日历，未放宽业务日历或输出预期；原记录保留在round-1及review/evidence。
- 全量前端单元命令初次从项目根直接运行依赖前端cwd的测试，出现src/api.ts不存在。未启动有效测试，保留evidence/command-errors；改用pnpm --dir apps/web test，实际通过。
- 既有Starlette弃用警告未隐藏。上述均非通过放宽财务、权限、样本阈值修复。最终全量结果见CHECKPOINT。

- 旧浏览器主流程在异步快照加载前点击创建模型，原生required阻止提交，服务日志确认没有POST请求。明确select本次报告绑定的dataset_id并核验201响应与返回绑定；不延长超时、不弱化断言。原截图/生命周期/失败日志保留evidence/pre-browser-race，独立审核确认修复契约。

- 上述修复首版使用exact:true匹配select的包装label，label包含option文案导致选择器未命中。改用现有界面测试采用的标签前缀正则，同时保留实际值和响应dataset_id精确断言。单脚本真实浏览器复测通过；该失败保留evidence/pre-selector-fix。

- 独立暂存审查发现上传清单的版本字面量沿用0.18.0-rc.1，源码摘要已是当前3db7。上传前修正生成器及清单为0.19.0-rc.1并重新核验；未向远端提交错误版本清单。
