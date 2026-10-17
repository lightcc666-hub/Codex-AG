# CONT51 运行前预测诊断：研究试用说明

本包允许普通用户在 MODEL 与 WALKFORWARD 两个入口，先明确预测诊断协议、预览输入与预算、确认创建，再运行任务、查看固定诊断并下载统一复核包。仅研究试用，实盘关闭；`PRE_RUN_FROZEN` 不等于历史盲测，`COMPUTED` 不等于策略通过。

本文按当前实际 UI、CLI 与最终验收记录编写；不启动服务、不重新执行验收。当前发布、保全及剩余事项以 [CHECKPOINT](CHECKPOINT.md) 为准，不把软件验收通过等同私有发布或完整保全完成。

## 启动与进入

沿用仓库 [README 安装与启动](../../../README.md#安装与启动)。已安装依赖的 Linux checkout，在仓库根目录运行：

```bash
bash scripts/start.sh
```

该脚本调用 `.venv/bin/python scripts/manage.py start`，管理 API 与独立研究 worker。浏览器打开 `http://127.0.0.1:8000`，粘贴本地控制台提供的适当角色令牌，进入“AI 研究”。首次安装按 README 的 `bash scripts/install.sh`，不要把已安装环境重复安装当作恢复步骤。默认运行目录为 `var/`；隔离试用可按 README 使用 `ASHARE_VAR_DIR`，不要指向或覆盖验收现场。

本包实际浏览器以 owner 身份执行；其他角色不能据此获得写入许可，界面出现权限拒绝时保留错误，不更换为更高权限令牌绕过。令牌不放入报告、复核包或共享日志。停止本地进程使用 `bash scripts/stop.sh`；停止进程不等于解除持久 STOP。

Windows checkout 的 PowerShell 安装/启动说明仍见 README，尚未完成目标 Windows 真机验收；受管发布控制器的 Windows 限制未由本包解除。软件不要求付费模型、行情或券商凭据。

## MODEL 正常路径

1. 在“本地模型研究”选择模型训练快照、可选研究视图与发布模型配置，或明确单次因子、回看和标签期限。合成与授权导入标识保持可见；参考与标签证据缺失不能当作市场事实齐全。
2. 勾选“MODEL启用运行前预测诊断”。填写问题、假设、主要诊断（IC、RANK_IC、GROUP_STABILITY、MISSING_RATE）、分组数、分数方向、截面与组样本下限、评价截止时点。截止必须带时区，例如 `2023-05-01T15:05:00+08:00`；示例不替用户决定合适截止。
3. 可添加显式起止日期窗口，最多 24 个。未登记窗口不宣称跨窗口稳定性；默认展示的数值是可修改的协议参数，不是策略建议。
4. 点击“预览MODEL运行前协议”，展开“MODEL固定预览：协议、输入身份及预算”，核对 proposal、input_identity、budget、预览摘要与 `NOT_ESTABLISHED` 盲测状态。勾选“MODEL确认当前运行前预览”，再点击“创建本地训练实验”。创建固定协议，不自动训练或批准晋级。
5. 在对应实验行点击“启动训练”，等待真实持久任务。结果区显示“MODEL固定预测诊断结果”，核对 protocol_sha256、subject_id、run_id、population_sha256、固定截止及诊断/排除覆盖。没有结果不是零；`INCONCLUSIVE` 保留。
6. 点击“下载MODEL固定预测诊断复核包”，保存实际下载文件，并另行保存界面显示的认证导出摘要。进入“统一复现”，上传该文件、手填独立可信 SHA256，点击“明确执行复现核查”。

## WALKFORWARD 正常路径

1. 在同一“AI 研究”页面的“按时间滚动开发与最终保留集”选择原始快照及可选视图，填写或导入实际滚动计划 JSON。页面提示列出的 name/question/hypothesis/model/plan/uncertainty/method_known_at/historical_claim/research_source/max_seconds 仍须按原契约填写；本包没有自动推断折叠与保留集窗口。
2. 按需要明确选择已有组合、指标、压力、研究门槛、候选治理及研究集合绑定。它们仍按原门禁执行，不能用预测协议替代预算或集合成员绑定。计划 JSON 中 prediction_protocol 与 expected_preview_sha256 不覆盖本页显式协议选择。
3. 勾选“WALKFORWARD启用运行前预测诊断”，填写同类协议字段。开发期截止与窗口须适合实际计划；不会为了得到较好诊断而自动使用最终区间。
4. 点击“预览WALKFORWARD运行前协议”，核对完整输入与预算，勾选“WALKFORWARD确认当前运行前预览”，点击“登记不可变滚动研究计划”。登记不运行开发或最终评价。
5. 核对当前选中计划身份和详情已就绪后，点击“运行开发折叠”。查看固定协议与开发报告内 prediction_evaluation，核对同一主体、任务及协议摘要，保留失败、未成熟和缺失样本事实。
6. 点击“下载WALKFORWARD固定预测诊断复核包”，另存认证摘要，并按统一复现入口或下述 CLI 核验。

以上两条下载路径固定 `DEVELOPMENT`。页面原有冻结验证选择、明确请求最终保留集评价及 FULL 下载是不同的显式操作，本流程不自动执行。曾经访问最终集的记录和历史方法知识污染不因新建协议、重命名或换数据快照而清除。

## 编辑、拒绝与恢复

- 编辑任一创建输入、协议方向、窗口、截止、配置或集合绑定后，原预览确认失效，必须重新预览；即使改回原值也不能复用旧确认。预览期间迟到的旧响应被作废，不用于创建。
- 无时区截止、非法窗口或样本下限等由服务端拒绝。保留错误；修正输入后重新预览。服务端发现输入依赖或摘要变化也会拒绝旧预览，不以手填一个新 hash 绕过。
- `SEALED_HOLDOUT_ACCESS` 是封存守卫。规则跨快照和名称按日期区间判断，换名或证券不能绕过；不要删除封存记录。实际验收使用自有合成数据，并保留先前所有失败。选择独立研究时段不证明历史未暴露或具备真实盲测资格。
- 来源撤回、STOP、权限拒绝或预算不足时，先查看实际状态及错误。既有历史可读不等于允许继续运行；失败/取消不抹去尝试和占用。MODEL 不因本协议获得 WF 研究集合共同预算。
- 响应未知时先刷新查看已有任务/计划，保留原请求身份，不换输入盲目重建。WF 出现原请求重试提示时使用该入口；不要把页面刷新或重启服务当作完成恢复。后台恢复由既有持久机制处理，用户应核对权威结果而不是仅相信通知消息。
- `COMPUTED` 仅说明已执行诊断；样本不足、常量分数、标签未成熟、缺失与排除有各自事实。不要删除坏日期、改截止后冒充原评价，或把不可计算显示为 0。
- 错误锚或篡改包的统一核验可能以 HTTP 200 返回业务 `REJECTED`；必须读结果状态、差异类别及原因，不能以 HTTP 成功或文件成功下载认定核验通过。

## 同版隔离目录离线核验

把实际下载的完整包和独立保存的摘要带到具有同版源码、锁定依赖的隔离目录，在该目录根执行现有 CLI。无需 API、worker 或原运行数据库。以下文件名是用户自存文件名；`独立保存的64位摘要` 必须替换，不能直接抄包内自称摘要作为独立信任来源。

```bash
.venv/bin/python scripts/replay-experiment-bundle.py model-bundle.json --expected-sha256 独立保存的64位摘要 --output model-replay-attempt-1.json
.venv/bin/python scripts/replay-experiment-bundle.py walkforward-bundle.json --expected-sha256 独立保存的64位摘要 --output walkforward-replay-attempt-1.json
```

CLI 的真实参数只有输入包、`--expected-sha256` 与 `--output`；没有自动恢复权限或自动升级参数。文件上限 16MiB，输出必须为新路径，原失败结果不覆盖。退出 0 对应 `EXACT`；同时阅读数值、治理与限制字段，`EXACT` 不是全实验重新执行、市场效果或实盘许可。

本版 23 项隔离包验收实际包含原 21 项及当前 MODEL/WALKFORWARD 两个运行前协议包，完整清单与命令见 [final-package.json](evidence/candidate-1/round-4/final-package.json)、[package-result.json](evidence/candidate-1/round-4/package-results/package-result.json) 和 [包验收脚本](evidence/package-exercise.py)。其真实入口为：

```text
.venv/bin/python docs/continuation/cont51/evidence/package-exercise.py <新archive路径> --inputs <冻结trusted-package-inputs.json> --output-dir <新证据目录> --execute
```

这是维护者的冻结版本批量验收工具，不是普通用户复核一个文件的必要步骤；它要求已完成的冻结证据与容量门禁，拒绝覆盖旧路径，本文不要求重新运行。上述两条单包 CLI 即为普通离线核验入口。浏览器实际下载及外部锚记录见 [cont51-browser-summary.json](evidence/candidate-1/round-4/browser/cont51-browser-summary.json)，不是凭文件名编造成功。

## 旧流程与未完成范围

不启用新协议时仍走旧创建流程；旧结果可进入“统一研究评价”做明确标注的事后诊断。不能把旧实验补贴为运行前冻结；新建同配置也不恢复盲测资格。数值归因不是因果效果，预测诊断不是成本后交易收益。

本包未完成整个 S1 或全部 234 条需求。真实行情/基准授权、Windows 真机、真实影子适配、策略有效性和至少 60 个有效交易日的前向观察分别待验，外部资格未知仍为 UNKNOWN。不得自动批准晋级、启用实盘、购买数据、增加凭据或扩大权限。后续有限交付与验收状态以 CHECKPOINT 及项目交付计划为准。
