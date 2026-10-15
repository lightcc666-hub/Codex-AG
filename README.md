# A股量化研究与交易系统 · v0.47.0-rc.1（验收状态见 [CONT47 检查点](docs/continuation/cont47/CHECKPOINT.md)）

# 衡川 · A股量化研究工作台

可运行的本地中文研究软件：数据快照、日线基线回测、岭回归因子研究、技术资料与证据、独立影子账本、后台任务、持久风控停止与一致性备份。

**交付口径：研究与手工影子模拟。PRD 全量产品尚未全部实现或验收，实盘固定关闭。** 详见 `docs/requirements-audit.json` 的逐项审计与 `docs/TEST_REPORT.md` 的真实验证记录。演示数据不能证明策略有效，模拟订单不代表真实成交。

## 安装与启动

推荐 Python **3.12**、Node **24**、pnpm **11.19.0**。已在 Linux 替代环境实际安装运行；Windows 脚本提供但尚未在真实 Windows 机器验证。不需要 Docker、数据库服务器或付费 API。

当前 `release-manager.py` 受管升级、回滚与恢复控制器明确拒绝 Windows，仍需安全锁、文件/进程适配和真机验收。下列 PowerShell 脚本是原 checkout 研究入口，不代表新发布控制器已支持 Windows；详见 [Windows 首发差距](docs/continuation/cont30/WINDOWS-GAPS.md)。

Windows PowerShell：

```powershell
# 已安装 Python 3.12 / Node 24 后，在解压目录中运行
# 如果尚无 corepack，请先 npm install -g corepack
.\scripts\install.ps1
.\scripts\start.ps1
```

Linux：

```bash
# 如果尚无 corepack，请先 npm install -g corepack
bash scripts/install.sh
bash scripts/start.sh
```

启动脚本会同时启动 API 与独立研究 worker，在本机控制台显示登录令牌。浏览器打开 `http://127.0.0.1:8000` 并粘贴令牌。令牌仅保存在当前浏览器会话；勿分享 `var/auth_tokens.json`。数据默认存于项目 `var/`，可用 `ASHARE_VAR_DIR` 指向独立本地目录。

停止进程：运行 `scripts/stop.ps1` 或 `bash scripts/stop.sh`。这与界面中“停止新增风险”不同；后者是持久业务状态，重启不会解除。

## 第一次完成研究

1. 数据中心 → 创建演示快照。界面始终标明“合成数据”，也可上传自己有权使用的 CSV/JSON。
2. 策略实验 → 创建实验 → 选择快照、基线、持有期限、退出规则及成本 → 确认创建 → 启动回测。
3. worker 真实执行后查看成本后净值、成交、受阻原因、基线对照和完整配置。可导出 JSON、CSV 和可审阅报告。
4. AI研究中的“有界退出规则研究”允许最多8个白名单参数候选，保留负结果和失败，不能自动选择实盘策略。“本地模型实验”可训练白名单价量因子上的岭回归模型。它使用训练期标准化、带隔离的时间切分及验证集选参，结果仍为研究证据不足，不会自动晋级。
5. 技术资料库支持登记来源、许可、版本原文、人工译文、精确段落证据及追加评审；授权文本和PDF可排队解析，保留页段定位及公式待核验标记。六源文献适配器、受控获取和外部翻译代码有独立离线测试，默认远程关闭，真实接口未验收。未知许可不等于允许下载、解析或翻译。
6. 组合与卖出 → 创建影子账户。订单与对账页面可录入本地模拟委托、唯一成交、部分成交、撤单和对账。金额按分核算，买入100股单位，T+1可卖批次，所有数据与真实账户隔离。
7. 风控与运行页面保存停止、恢复理由和任务状态；设置与审计页面创建一致性备份并下载清单。

## 开发与验证

```bash
.venv/bin/python -m pytest -q
cd apps/web
npm run dev
npm run build
```

前端开发服务为 `http://127.0.0.1:5173`，代理 API 到8000。Windows将Python路径替换为`.venv\Scripts\python.exe`。独立worker请通过管理脚本启动，手动启动需要仅给其 `ASHARE_WORKER_TOKEN`；worker不会自行读取所有者令牌文件。

OpenAPI：`http://127.0.0.1:8000/api/docs`；所有业务路径均为`/api/v1`，除health外需Bearer令牌，写请求需`Idempotency-Key`。请求超时后重用原键查询结果；`OUTCOME_UNKNOWN` 时核对业务对象，不能盲目更换键重试。

真实浏览器验证脚本：`node scripts/browser-test.cjs`，要求已经启动服务并安装Chromium。可通过`ASHARE_BROWSER_URL`、`ASHARE_BROWSER_VAR`、`CHROMIUM_PATH`指定环境。首次安装浏览器也可用 `pnpm exec playwright install chromium` 后指定对应路径。

## 关键目录

| 目录 | 内容 |
|---|---|
| `AGENTS.md`, `agents/` | 项目级指令、真实Agent任务契约与依赖图 |
| `PRD.md`, `Plan.md` | 输入需求及计划；PRD由上传的docx提取 |
| `apps/api/`, `services/worker/` | FastAPI、数据/资料/研究/账本与独立worker |
| `apps/web/` | React、Vite、TypeScript中文前端 |
| `tests/` | 领域黄金数据、故障注入、独立审查、真实HTTP/worker测试 |
| `docs/evidence/` | 五轮命令、退出码、源文件/依赖摘要与浏览器证据 |
| `docs/requirements-audit.json` | 234项需求逐条状态及具体缺口 |
| `docs/operations.md` | 备份、恢复、停止及升级边界 |

## 已知边界

- 尚无真实行情、券商或外部模型调用的验收证据；未使用用户账户报单、采购、付费升级或公开部署。
- Qlib/VeighNa真实同条件对照、LightGBM、完整证券主数据/交易日历/历史规则、公司行为账务和校准成本、分钟研究和真实前向影子并未全部实现。
- 外部文献及文档能力按对应模块文档区分“适配代码已实现”“离线夹具验证”“真实接口未测”；自动模型输出始终需要质量复核，不等于论文已复现。
- 回测成交依赖明确保守日线假设；手工影子账本不模拟真实撮合、排队、市场冲击。至少60个真实交易日的影子观察尚未发生。
- API分角色、可信函数白名单已实施；当前worker与API仍是同一OS用户，强文件/网络/凭证沙箱尚未建立，因此不运行未知论文或仓库代码。
- 本版仅支持单API写入进程、本地SQLite；默认备份同磁盘，需另复制到其他故障域。Windows、新机迁移回滚与生产RPO/RTO未完成验收。

## CONT-02 续开发检查点

数据中心新增“证券主数据与交易日历版本”：可导入清楚标记的合成夹具或自行授权的JSON，查看永久证券ID、历史名称/状态、沪深逐日日历与来源声明。导入日线时选择参考版本，后端拒绝未知证券、闭市日期、缺失交易日及状态/时点不一致，报告固定对应版本。旧导入路径仍明确为未绑定、未核验。该功能不代表已有真实供应商数据或完整历史交易规则；来源与历史可用时间仍需外部证据。

本地 `status/diagnose` 现在检查真实进程、API和worker心跳；证据可用 `scripts/check_evidence.py`核对当前源码/依赖锁/日志。该历史检查点见 `docs/continuation/cont02/CHECKPOINT.md`；该历史发布阶段的验证与剩余需求见 `docs/continuation/cont17/CHECKPOINT.md`；当前候选请从本文首行版本说明进入。原始RELEASE元数据保存在docs/releases/original-delivered-RELEASE.json；历史docs/evidence保留为最初输入构建的记录，不能代替本次证据。


## S1 日线研究旅程（CONT41）

在已验收的Linux环境通过 `bash scripts/install.sh`、`bash scripts/start.sh` 启动。数据中心选择明确合成或合法授权快照，在因子/模型研究创建固定预测，再进入“预测组合研究”发布并选择账户、政策、费用、公司行为和模拟资金流版本，计算目标。

点击“以当前目标预填比较草稿”，填写假设、结束日期、方法实际已知时点、两类退出及重采样协议；如登记描述性统计，显式填写每年会话数与最低样本，不默认252。登记后再明确运行，查看五臂成本后报告、日周月观测收益、未知原因和固定来源，下载证据索引；“复现固定比较”创建新尝试，刷新只恢复所选研究。来源撤回后禁止新运行，旧报告保留。

短窗口、缺失基准、非精确估值及零跟踪误差保持UNKNOWN；历史迁移仍是POST_HOC，不冒充盲测。证据索引不是含原始授权数据的自足恢复包；完整ReportPolicy、目标Windows、真实行情覆盖/效果与前向观察仍分别验收。阶段合同、最终验证和影子启动缺口见 [CONT41](docs/continuation/cont41/CHECKPOINT.md) 与 [影子准备清单](docs/continuation/cont41/SHADOW-READINESS.md)。

## CONT42：开发期报告、核账与隔离复现

在“AI研究”选择已完成连续组合开发运行的滚动计划，进入“开发期日周月研究报告”：普通表单保存周期政策、核对并绑定版本，选择组合臂与日期，预览来源/覆盖后生成报告。禁用周期保留旧报。账本损益分解列出价格、分红、应收股份、费用及外部流，UNKNOWN不补零；金额贡献不当成可加收益率。

下载整链包后，在同版代码和锁定依赖的隔离目录执行 `python scripts/replay-report-bundle.py report-bundle.json --expected-sha256 <独立保存的可信摘要> --output attempt-1.json`。输出文件须为新路径以保留每次尝试。软件会实际重训并核验账本，然后重建固定报告；下载并不代表通过。当前只覆盖合成 WALKFORWARD / DEVELOPMENT，FINAL、完整治理及研究准入不重建，其他家族不因此具备此能力。

当前候选的冻结完整验证与独立验收以[CONT42检查点](docs/continuation/cont42/CHECKPOINT.md)为准；元数据指向验收证据，不在生成时自称通过。旧版本与历史失败原件保留。真实影子入口仍仅合成/历史，真实模式需独立开发验收；实盘关闭。


## CONT43：周期报告与持仓退出解释（历史版本）

从已完成的DEVELOPMENT研究进入日周月报告，普通表单固定政策、截止、参考及初始成本声明；预览后生成不可变报告，核对税费前后展示、FIFO持仓周期/退出阻塞与成交，再追加月度观察。正式评价始终成本后，税费前仅固定成交路径诊断；月评审不授予晋级。操作见[运行说明](docs/continuation/cont43/RUNBOOK.md)。

v43最终冻结验收见[CONT43独立记录](docs/continuation/cont43/review/acceptance.md)，不以既有v42结果代替。历史报告不回填；真实基准资格未知、初始成本未知及未平仓保留。只支持有界开发期家族重建，whole_experiment_reconstructed=false。19/185/26/4状态不变；真实影子守卫及实盘关闭，Windows、真实接口、策略效果与60有效交易日独立待验。


## CONT44：首次合成试用与统一复现

安装启动后，在首页选择“开始首次合成日线试用”。填写现金与最大持有会话数，预览并确认固定合成协议，登记后明确运行开发期研究；完成后生成持仓/退出月报。刷新可重查已有试用，失败或来源撤回时不自动重建。详细步骤和恢复说明见[CONT44运行说明](docs/continuation/cont44/RUNBOOK.md)。

“统一复现”支持六类现有日线家族，分别展示数值重建与捕获治理事实核查。下载时独立保存SHA256，上传文件不会自动信任内嵌摘要。已有WF FULL只允许显式API/CLI核查，不创建FINAL或新的批准。完整实验重建仍为false；真实基准/授权未知保持UNKNOWN，Windows和真实前向另验。最终通过状态以[独立验收](docs/continuation/cont44/review/acceptance.md)为准，历史发布语义和原失败证据保留。


## CONT45：统一评价与有限研究版本治理

打开“统一研究评价”，选择已发表合成来源和带时区的诊断截止时点。收益统计与预测分组默认不启用；显式启用后属于事后诊断，不追认原实验预注册。账本入口共用净值、成本、持仓周期定义，模型和旧规则入口保留实际层级及缺失原因。分组标签均值不是可成交收益，金额归因不是因果效果；真实基准资格保持UNKNOWN。

在同页登记固定研究版本并显式提交受限研究使用审查。选择该版本进行评价时，暂停、退役或来源撤回会阻断新的使用；未选择版本是已有历史结果诊断，不代表旧worker全部纳入新审批。离线包验证旧批准只证明捕获的历史事实，不恢复当前权限，也不授予影子或实盘。导出时独立保存SHA256。最终验收和完整内部余项见[CONT45合同](docs/continuation/cont45/CONTRACT.md)及[检查点](docs/continuation/cont45/CHECKPOINT.md)。


## CONT46：跨计划研究预算与固定比较集合

启动路径沿用本页本地安装和服务启动步骤。在“研究集合”选择已有合成/授权历史快照，登记固定成员及共享预算；先预览历史占用，再显式确认登记。在比较研究与滚动研究创建页面分别绑定成员，必须全员实际计划清单冻结后才可启动首个任务。失败、取消不退回逻辑预算，物理重试单独记录；历史未登记及跨数据修订搜索保持UNKNOWN。

集合报告保留未运行、失败和缺失成员；固定假设分母与计算额度分别展示。区块重采样只提供名义诊断区间，不输出已校准显著性、赢家或自动晋级。导出历史核查包时独立保存SHA256，离线核查不会恢复来源权限或重新执行完整原实验。当前真实影子适配器、Windows、真实行情授权及前向观察仍分别待验收，实盘关闭。详见[合同](docs/continuation/cont46/CONTRACT.md)和[检查点](docs/continuation/cont46/CHECKPOINT.md)。

## CONT47：本地账户成本、权益与净退出闭环

操作见[运行说明](docs/continuation/cont47/RUNBOOK.md)，最终验收见[检查点](docs/continuation/cont47/CHECKPOINT.md)。新固定FIFO账户可登记明确来源转入、经owner确认的参考成本补偿、负债确认与结算、现金分红/待交付股份、多原因净退出与PendingExit、本地异步未知/待撤查询；不可变月报与观察支持独立锚离线重放。参考成本可负但不改现金、数量或净值，金额归因不是因果效果。

账本正式schema由0迁至1，经注册迁移保留旧事实；旧库不静默升级。相邻声明会话且无外部流的合成月度链可计算复合收益，缺价/陈旧/缺日/外部流保持UNKNOWN，不替代完整资金流TWR或真实月历。真实行情资格、Windows及真实前向观察未验，实盘硬关闭。当前候选元数据不宣称已通过；以修正后同源单次全量和独立验收为准。

发布开发门禁（本轮Linux验证）：冻结前运行 `scripts/release-preflight.py --output-dir <仓库内新证据目录> --basetemp <新临时目录> --lock-file <共同验证锁>`，完整执行独立浏览器清单/顺序/失败清理/令牌脱敏检查。预期清单独立维护，不从产品脚本生成；最终协调器拒绝缺失或过期的同源码预检证据。快速预检不能代替完整后端回归。
