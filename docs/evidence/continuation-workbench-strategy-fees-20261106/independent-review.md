# 工作台历史税费独立审查

结论：修复后本范围未发现剩余阻断。独立 8 项测试通过（7.72 秒），1 项既有 Starlette 弃用警告。仅合成数据、隔离 API TestClient、实际计算函数；无真实服务/浏览器/Windows/真实数据。

新增 tests/test_independent_workbench_fees.py 验证：旧完整 raw 发布配置仍可读取、运行且完整 JSON 不变；不同费用模型与规则清单明确不可比较，显式配对重评统一基线费用且新清单冻结相同 policy；模拟旧冻结实验缺新增字段仍可重评；旧原有必需参数缺失仍拒绝；工作台实际计算与 unified_replay RULE_BASELINE 的策略/现金/等权结果精确一致；新 fee_policy 被破坏并重哈希仍拒绝执行；自动 from_config 在无交易现金策略也检查覆盖期，冲突固定税率拒绝；真实批次入口登记/预算预留/计算两候选继承新费用。

静态发现：experiment_comparison.preview 先用新增 CONTROLS 全字段检查 None，导致后面的 FEE_DEFAULTS 回退不可达、旧冻结实验被错误拒绝。主线程修复为仅两新增字段可用已知 legacy 默认，其余字段保持失败关闭。发现来自静态审查；修复先于有效独立反例执行，不声称首轮已复现该产品失败。

日志：first.log 为 4 passed / 2 failed，原因是测试尝试构造旧记录与损坏记录，被已有 immutable trigger 拒绝。随后仅对全新隔离测试数据库显式移除该触发器以模拟升级前记录/外部损坏，不修改生产守卫。final.log 为修复夹具后的 6 passed；complete.log 为增加批次与缺原参数负例后的最终 8 passed。测试命令：

```sh
ASHARE_VAR_DIR=/workspace/cont54-runs/workbench-fees-review-20261106/var-complete .venv/bin/python -m pytest -q tests/test_independent_workbench_fees.py --basetemp=/workspace/cont54-runs/workbench-fees-review-20261106/temp-complete
```

静态复核：批次冻结 baseline_manifest/config，engine identity 包含 quant identity（现含 historical_fees.py），执行前校验身份。unified replay 调用 simulate 因 from_config 自动应用同费用，无须单独隐式默认。旧发布 raw 解析保留字段形状；旧配置读取不回写。前端加载旧配置以明确旧模式默认补 UI，切换模型重置兼容占位 stamp_tax 并禁止新模式编辑；前端本轮仅静态查阅，实际前端验证由主线程负责。

限制：不证明券商实际归并/佣金计费；不涵盖其它独立 portfolio/paper 引擎的历史税费迁移，不应宣称所有系统撮合已经统一。新模型 stamp_tax=0.0005 是明确兼容占位而非实际税率；清单 costs 标明 DATE_VERSIONED_SEE_FEE_POLICY。无数据许可、真实前向日或实盘权限提升。
