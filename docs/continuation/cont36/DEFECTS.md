# CONT36 实际缺陷与修正

- 独立初轮27通过1失败：修改修订failure_id索引后，原failure查询错误地返回空历史，可能掩盖DISPUTED。增加全表受限routing绑定与孤儿检查，修正后29通过；所有初次日志保留，不拼接为最终全集。
- UI初次类型检查误用不存在tsconfig.app.json，TS5058；核对项目实际tsconfig.json后noEmit通过。没有改验收标准。
- 根脚本自动插入browser调用首次匹配模板错误导致AssertionError，未修改目标；改为真实行精确匹配。该编辑命令不是测试运行。
- API编写阶段set展开语法错误在首次编译时修正，作者随后20项通过；非生产运行缺陷。

最后修改后完整回归另列；研发阶段通过不替代最终发布验收。
- 实际用户链初次失败：Field包裹select时可访问名称包含options，精确“人工异议状态”无法定位（30s超时）。给选择框与带hint的引用输入设置明确aria-label，保留原browser断言、失败截图与lifecycle；不是API失败或服务卡死。
- 最终包演练首次在合成旧schema准备的测试helper导入失败：ModuleNotFoundError test_integration，未进入迁移和服务启动。保留package-exercise.py及final-package.json/log；另存package-exercise-recheck.py补tests导入搜索路径。该harness不在交付包或源码清单内，冻结源码/根payload/包未修改，修正后结果用final-package-recheck，不覆盖原失败。
- 第二次包harness准备了真实API claim/FAILED记录，留下最近worker_presence。controller正确以RECENT_WORKER拒绝离线迁移；另存final harness保留原heartbeat，按真实时间分段等待91秒后仍运行原_offline全部检查，不伪造停止收据或回拨心跳。最终证据使用final-package-after-quiet。
- 首轮完整browser前32脚本PASS，最后CONT33在原12秒界面轮询断言超时。后台已RECOVERY_REQUIRED、worker409，服务清理成功；backend未启动。原脚本未留失败截图，不能从HTTP200判定客户端已解析或渲染。复制已停止的专用合成runtime，通过真实离线恢复重新建立健康基线，保持12秒断言的诊断复验通过：故障后直读0.707s受限、浏览器7.882s收受限，刷新保持。初次根因未确定，不宣称已修复生产缺陷。
- 只给既有CONT33浏览器脚本增加请求生命周期/响应体和失败截图/DOM证据，保留12秒断言与业务验证；不增加等待、不reload替代自动poll。源码因此重新冻结，旧包/旧源清单/整套失败保留，必须重新构建包及完整browser、最后单次完整backend。若再次失败依诊断处理，不以定向PASS替代全套。
