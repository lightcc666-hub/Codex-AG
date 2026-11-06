# 公开文献元数据检索与人工审查切片

基线 `92847933a1db70ed8815a66aa379e5f15f017134`；分支 `continuation/public-literature-review-20261106`，Linux独立项目 .venv，pnpm 11.19.0。既有待确认推送的 fc7ee98d 与 84314530 保持冻结，原线程未迁出17提交未合并。本轮不推送。

## 已有能力与实际增量

核对 connectors / library_retrieval / library_governance 及中文 LibraryRetrieval：六源公开元数据适配、远程配置、固定目的地、预算/分页、队列发布、显式选中导入、资料证据和人工评分均已存在，未重新造采集器。`.agents`目录在当前工作树不存在；沿根AGENTS及既有研发/权限/验证约束，完成独立复核。

新增可配置 `ASHARE_CONNECTORS_METADATA_ONLY`：remote总开关仍默认关闭；metadata_only只收紧原件下载，不启用网络。守卫覆盖下载入队、执行旧排队任务和底层fetch，在DNS/HTTP/新资产创建之前阻断。模式未设置时兼容原行为；只有false/0明确关闭该约束，空值/拼错failclosed。已发布本地资料可读，未删除。模式切换不取消已在途HTTP，部署变更须先正常停止资料worker，详见操作说明。

新候选审查展开区展示来源/URL/版本、摘要、原始发表时间、接收时间、结果生成时间、许可及用途权利/原始字段摘要。外来内容作为转义文本，未生成链接访问或执行动作。新record的retrieved_at在HTTP完整返回后、解析前捕获，同页共用；不是可信服务端回执或历史available_at。旧记录不补造，缺摘要不编写。顺带修复检索任务表读取嵌套request.query，避免关键词为空。

没有自动导入、下载全文、代码运行或策略晋级。用户仍明确选择导入，再进入已有人工评审页；未知许可保留UNKNOWN，不因公开可读而赋予下载等权限。

## 真实运行范围

合成arXiv响应经过实际连接器解析、队列领取/围栏发布、选择导入、源记录持久化及人工NEEDS_EVIDENCE评审。source URL/摘要/发表时间/原始hash/接收时间/请求证据绑定保持一致，导入前无评审，原件五用途权利仍UNKNOWN。网络使用固定MockTransport；FastAPI TestClient作为请求传输。不把它称为真实来源、真实部署HTTP或浏览器验收。

执行结束只读核验当前进程配置：remote_enabled=false、metadata_only=false（后者未配置，保持兼容）；没有实际启用远程、改网络/安全设置、创建凭据、访问外部端点或下载软件。依赖锁未变。

## 验证

| 组 | 结果 | 耗时 | 证据 |
|---|---|---|---|
| 新用例+connectors+cont24_retrieval+cont23_acquisition | 123 passed；0失败/跳过 | 49.27s | backend-final.log |
| 独立复核新增用例 | 11 passed；0失败/跳过 | 2.42s | independent-final.log |
| 全部前端Node测试 | 81 passed；0失败/跳过 | 4.31s | frontend-tests.log |
| TypeScript/Vite构建 | exit 0 | Vite 2.88s | frontend-build.log |

两组后端合计134项，不重复计入首轮新增8项通过。保留既有Starlette弃用警告、Vite大于500KB分块警告。最终前端index-B0SK_M7E.js及源码摘要见frontend-source-build.json。

独立复核 /root/review_action_pit 检查只读模式绕过、旧任务、空值/拼错、解析时点及许可语义，无剩余阻断。建议将接收时间提前到解析之前已落实。独立首轮失败属于测试把save_metadata=ALLOW也判成违规，修正测试只约束下载/本地解析/第三方/翻译/再分发五用途UNKNOWN，未修改生产许可来通过测试；失败日志与说明均保留。

命令：在工作树根显式 `ASHARE_VAR_DIR=<新隔离目录>/bootstrap .venv/bin/python -m pytest <上述测试文件> --basetemp=<新隔离目录>/pytest -q`。隔离根为 `/workspace/cont54-runs/literature-metadata-regression` 与 `/workspace/cont54-runs/literature-review-independent-20261106`。前端apps/web通过已安装精确pnpm11.19.0执行run test/build，无浏览器。

## 仍缺条件

六源当前认证政策、速率、真实端点和代理链尚未实测，真实使用需要获准部署配置与来源可用性验证；阻断时不切换网络或账号绕过。OpenReview锁定SDK未接，跨来源共享限速/日预算未完整；OpenAlex本适配未返回的摘要仍明确缺失。真实全文权利、方法复现、自动提案反馈与完整P5未因此完成。Windows原生/浏览器仍未测，真实行情、前向观察和实盘仍关闭。

操作及配置语义见 [连接器说明](../../connectors.md)。
