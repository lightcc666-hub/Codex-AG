# 测量与复核方法

任务图：资源／版本核查 → 旧档案字段剖析 → 八组有界组件测量 → 成交额及报告字段补测 →
独立兄弟引用原型 → 旧档案逐字／引擎结果比对 → 固定数值 API 诊断 → 回归／独立复核。

## 输入与范围

- 仓库基线 `28ffcda4363630626f7c25fb2ff8f827f4138129`。
- Linux、Python 3.12.14，使用项目既有 `.venv`；本轮没有安装依赖或接入网络。
- 驱动 [measure_scale.py](measure_scale.py) 使用项目既有合成 API 准备器，保留模型训练、策略登记及所有权机制。
  每组新私有目录、新账户；固定代码生成价格、许可标识和主数据。工作日序列仅是夹具，不能当作沪深实际交易日历。
- 之后直接调用 `advance_shadow` 和原 `shadow_inputs.encode`，模式 BACKFILL、synthetic=True。
  首个超限停止该组，不执行超限输入，不发布逐日任务、不增加真实观察天数。
- 固定／轮动轨迹使用相同模型准备、`top_n=1`、最大权重 1、现金缓冲 0.1。
  金额统计为引擎实际合成成交的买卖累计成交额；不拿成交笔数代替金额换手。
- 第一轮八组测量后，驱动只补充报告子字段和成交额记录；两组 activity 补测独立运行。
  诊断测试的可选 probe 只用于实际 API 拒绝路径，不改变普通测量流程。

## 资源与执行

本轮所有运行输出放 `/tmp/ag-packed-input-scale-gqxugzdr`，开发盘只保存代码、日志和摘要。
外层监控每约 0.05 秒采样；接近开发盘 1 GiB + 8 MiB 预留、开发盘增量超过 7 MiB、
临时增量超过 256 MiB、内存余量不足 2 GiB 或进程超过 900 秒时停止新测试进程。
这不构成精确峰值或硬配额证明。没有清理旧现场。

测量命令模板（必须置于资源监控下；以下变量先于 Python 导入生效）：

```sh
MEASUREMENT_ROOT="$(mktemp -d /tmp/ag-input-scale.XXXXXXXX)"
export ASHARE_VAR_DIR="$MEASUREMENT_ROOT/bootstrap-runtime"
export TMPDIR="$MEASUREMENT_ROOT" TMP="$MEASUREMENT_ROOT" TEMP="$MEASUREMENT_ROOT"
export XDG_CACHE_HOME="$MEASUREMENT_ROOT/cache"
export SOURCE_HISTORY_CACHE="$MEASUREMENT_ROOT/component-cache"
export PYTHONDONTWRITEBYTECODE=1
.venv/bin/python -B \
  docs/continuation/packed-input-scale-20261108/measure_scale.py \
  --output "$MEASUREMENT_ROOT/case" --case rotate3_h62 --sessions 60 --confirm-synthetic
```

`apps.api.main` 在导入时按 `ASHARE_VAR_DIR` 打开 bootstrap 运行环境；只指定 `--output` 不足以隔离。
未设置该变量会使用默认 `var`，因此不能省略上述设置。bootstrap 与测量 case 必须各自新建且相互独立。
本轮实际外层 runner 已在创建 Python 子进程前设置这些变量，未采用缺少变量的旧文档模板。

支持的八个 case 固定在驱动内，不接受任意无限规模。
驱动附加分析上限 8 MiB 只用于受限测量，不是产品允许的输入上限；原编码器上限仍为 2 MiB。

## 旧档案与原型

原完成库只读打开：
`/tmp/ag-packed-session-sixty-vi45wxr5/sixty-extended-case/runtime/business.sqlite`。
主库前后 SHA256 均为 `93a61050b0a3dc22a69d424b5182d049f8426807f503ebbae0d50f47ed0ce81e`。
不迁移、不续跑该账户、不改它的代码身份、不把 SQLite 主文件摘要等同于整个目录防篡改。

[check_archived_prototype.py](check_archived_prototype.py) 验证 5 份绑定的完整规范字节、外部范围及原引擎完整结果。
[test_dedup_prototype.py](test_dedup_prototype.py) 覆盖首次、后续、缺日、跨账户／策略／任务／围栏／操作、
内容／引用／长度／摘要／版本篡改、布尔／浮点围栏、畸形范围、兄弟值不等、展开超限及伪造长度。
原型不是新生产模式，不拥有认证权、事务或恢复能力。

## 关联回归

实际命令与结果保存在证据目录的 `final-targeted-result.json`／`final-targeted-output.log`。
该组含本轮 `tests/test_shadow_input_diagnostics.py`、原型及以下原有用例：

```text
tests/test_shadow_inputs.py::test_production_input_exact_bytes_concurrent_repeat_and_report
tests/test_shadow_inputs.py::test_store_budget_exhaustion_rejects_before_reservation
tests/test_shadow_inputs.py::test_scope_immutable_content_and_bounded_encoding
tests/test_shadow_packed_inputs.py::test_authenticated_scope_default_off_and_no_downgrade
tests/test_shadow_packed_inputs.py::test_actual_exact_input_concurrency_gap_reports_export
tests/test_shadow_packed_inputs.py::test_missing_or_changed_bytes_never_fall_back
tests/test_shadow_packed_inputs.py::test_real_credit_and_nonbackfill_remain_blocked
```

后续原型严格类型反例使用新目录复核，权威结果为
`verified-current-prototype-result.json`／`verified-current-prototype-output.log`（20 passed）。
该次独立复跑直接确认当前文件状态；不能把先前证据文件的存在当作本次执行证据。
后端生产诊断代码在 30 项相关回归后未改。

本轮开发证据目录为 `/workspace/cont54-runs/packed-input-scale-20261108T072147Z`：
`baseline.json`、`task.json`、`field-profile.json`、`matrix-analysis.json`、`activity-analysis.json`、
各组监控结果／输出、夹具修正记录、原型记录与最终版本摘要均保留。
独立复核者 `review_action_pit` 只读检查代码、证据与声明范围，不写文件、不代跑测试。
可移植关键结果、方法与驱动保存在本目录，原始现场不纳入 Git。
