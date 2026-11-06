# 资料候选到人工审查：本轮结果

基线 `4b28c7c0ba7d1667903a3b86867026b74d440bb5`，分支 `continuation/library-candidate-workflow-20261106`；Linux，本项目独立 .venv、锁定前端 pnpm 11.19.0。原线程17个未迁出提交仍不在此基线；待批准推送的 fc7ee98d 与 84314530 引用未变。本轮不推送。

## 盘点与选择

实际已有 library / library_acquisition / library_retrieval：资料元数据、许可、版本及授权原件处理；library_governance：七维评分、未知原因、版本接入卡、采用申请和角色分离审批；library_lineage：运行前/回溯关联、来源变更与撤稿影响；comparison_research：固定多臂实际回测、不可变报告、统计缺口及来源守卫；models：本地 ridge 真实计算。不能把旧规划文档中的“待实现”全部当成当前缺失。

最高优先且可独立完成的断点是资料页中的执行与评价衔接：原界面能绑定但不能在该候选旁运行、读报告、带入同一卡/比较/策略身份。此次复用既有服务和报告组件补齐，未添加自动批准器、外部下载器或新候选框架。正式绑定仅 MODEL / PORTFOLIO，其余模块保持已有阻塞。

## 实际行为

新增 LibraryCandidateRun，用户显式选已关联候选→现有 runs API→读取工程状态、全部尝试和已发布报告→显式带入原治理表单。预填仅身份，风险/成本/结果/证据级别仍人工核对。报告 ID / 清单摘要与冻结关联双匹配，未知来源或资格失败不放行。工程成功不覆盖 INCONCLUSIVE。

新增合成 API 旅程先登记自写方法与证据、可信本地模型接入卡及运行前关联，再领取队列任务，由单独 Python 子进程调用真实 execute_comparison，发布服务重新校验报告。五臂完成，研究结论 INCONCLUSIVE；研究者申请、所有者批准后仍为 APPROVED_RESEARCH_ONLY，shadow/live false。另一反例确认来源人工拒绝后不能运行。FastAPI TestClient 承担请求传输，不冒充部署后的网络/浏览器验收。

## 独立审查与缺陷

/root/review_action_pit 发现并实际复现未知结果跨身份重试会发第二身份请求。修复为 pending 保存原发起身份，恢复该身份前不调用 API；不能把该反例说成已产生重复后台任务，PRIMARY 本身复用首任务。另修复执行按钮未校验详情 ID/摘要问题。审查报告见 independent-review.md，失败与最终日志都保留。

首次 pytest 直接脚本调用因模块搜索路径缺失，未进入测试；改为 .venv/bin/python -m pytest。证据文件整理命令末尾误留 `.tail=unused`，shell exit 127；此前 Python 写入已完成并核对，无项目或数据更改。没有将这两个命令失败计作测试通过。

## 验证与边界

统计与命令见下方最终记录。前端仅 Node 渲染/实际 TSX 处理器及类型检查，不调用浏览器。前端源码和产物摘要见 frontend-source-build.json；未改变依赖锁。Vite 仍有大于500KB分块提示，Python 有既有依赖弃用/字段提示。

全部运行目录是 /workspace/cont54-runs/library-candidate-* 下新建合成测试环境，没有用户数据、真实账户或行情，没有下载/执行论文软件，也没有调用外部模型。未做Windows原生或浏览器验收；真实有效观察日为0。未验证真实论文复现、策略盈利或自动学习改善。外部合法来源、提案生成/反馈、独立评价运行边界及全自动研究全链仍需分别验收；此次仅为用户可操作且可核验的有限候选研究闭环。

操作说明：[中文流程](../../LIBRARY_CANDIDATE_WORKFLOW.md)。

## 最终记录

| 组 | 结果 | 耗时 | 日志 |
|---|---|---|---|
| 新旅程 + library_governance + library | 50 passed，0失败/跳过 | 101.16s | backend-final.log |
| cont24_governance / cont24_independent / cont25_independent | 46 passed，0失败/跳过 | 114.76s | lineage-final.log |
| 独立新增处理器反例（合并验证） | 3 passed，0失败/跳过 | 0.79s | independent-integrated.log |
| 前端全部 Node 测试 | 79 passed，0失败/跳过 | 3.97s | frontend-tests.log |
| TypeScript + Vite | exit 0 | Vite 2.76s | frontend-build.log |

后端/独立合计99项（上述三组不重叠），未重复完整长套件。初始新旅程2项及独立首轮3项不重复加总。前端产物为 index-Da8MG_FM.js。

命令均在工作树根：`ASHARE_VAR_DIR=<全新隔离目录>/bootstrap .venv/bin/python -m pytest <表中测试文件> --basetemp=<全新隔离目录>/pytest -q`。前端在 apps/web，使用 `/workspace/cont54-runs/research-delivery-81f817c2/corepack/v1/pnpm/11.19.0/bin/pnpm.cjs` 执行 `run test`、`run build`。完整失败/成功日志均保留；不是基于旧版本的通过声明。
