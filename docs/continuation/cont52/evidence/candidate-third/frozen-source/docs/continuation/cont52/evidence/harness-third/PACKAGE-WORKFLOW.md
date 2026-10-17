# CONT52 隔离包验收调用契约

本组三脚本默认仅计划，只有显式 `--execute` 执行；不删除数据、不安装依赖。新脚本自动进入 common.harness_map 冻结清单。所有输出必须使用新路径，失败现场保留。以下命令由主协调器安排，不能与最终测试并跑。

1. 完成产品、测试与版本元数据，冻结源；完成同源 build 与全浏览器。最终目录须有 `final-dist.json`、`final-browser.json`、`final-browser-coordinator.json`、日志和 `browser/` 的9个真实下载。
2. 当前源API重建15个旧研究输入（六族原始/评价各一、治理规则评价、策略历史、campaign历史）：

```sh
/workspace/cont52-venv/bin/python docs/continuation/cont52/evidence/harness-third/export-current-package-inputs.py --freeze FREEZE --final-round FINAL_ROUND --runtime /workspace/cont52-runs/CANDIDATE/package-api-exports --execute
```

脚本调用当前 tests/test_cont45_evaluation.py 的实际API夹具，并独立创建campaign真实development与未执行成员，不复用旧报告、不改写历史身份。输出 `FINAL_ROUND/current-reconstruction-inputs/`，持久runtime限256MiB、输出限64MiB；600秒中止，保留部分产物。尚未执行不能宣称这些预算已经满足实际运行。

3. 汇总15个新API输出和9个同源最终浏览器下载。23个原案例一个不少，第24个为完整COMPARISON压力矩阵。

```sh
/workspace/cont52-venv/bin/python docs/continuation/cont52/evidence/harness-third/prepare-final-package-inputs.py --freeze FREEZE --final-round FINAL_ROUND --output FINAL_ROUND/trusted-package-inputs.json --execute
```

依次检查common.verify_freeze、API收据、浏览器收据、dist清单、实际下载与独立响应锚点。压力浏览器文件约定 `cont52-comparison-bundle.json`、`cont52-comparison-anchor.json`、`cont52-browser-summary.json`；原8个浏览器包维持原名。生成输入摘要不是隔离执行通过。

4. runner package阶段使用以下完整命令作为 `--` 后参数；runtime与输出子目录必须新建，不能传runner本身已创建的work目录作为output-dir：

```sh
/workspace/cont52-venv/bin/python docs/continuation/cont52/evidence/harness-third/package-exercise.py FINAL_ROUND/cont52-package.zip --freeze FREEZE --inputs FINAL_ROUND/trusted-package-inputs.json --output-dir FINAL_ROUND/package-exercise --temp-root /workspace/cont52-runs/CANDIDATE/package-extracted --execute
```

脚本从当前已冻结字节构建包、完整核验allowlist清单、解包校验每文件、以共享锁定venv从解包源码运行24个离线CLI正例。额外运行压力错外部锚点（必须REJECTED）与改阈值结论并自重hash（必须实际重算DIFFERENT）两个负例。结果在 `package-result.json` 中；旧23正例不以本轮单个新增案例替代。共享venv不是独立新安装环境，包检查不是数据库迁移或应用恢复。统计诊断不授权实盘。

包清单声明 business.sqlite 读版本 `[6,7]`、写版本 `7`，注册迁移 `comparison-execution-progress-v1`（6→7，可逆）；ledger仍为2→4。这是包兼容性声明，以上隔离CLI脚本不执行数据库迁移，实际应用迁移验收必须另有运行证据。
