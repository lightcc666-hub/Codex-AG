# 从已检查的合成样本到模拟结果

新增 `POST /api/v1/data/checked-sample-imports` 把已有离线检查接到正式原件保留、标准化和快照发布。返回的 `dataset_id` 可直接用于既有模型训练和 `/shadow-observations`，不再需要手工重新录入样本。它只接受自有合成数据；真实供应商样本仍只能用离线检查入口。

数据中心现有“检查并导入合成研究样本”面板，提供四份文件选择、明确研究声明、错误和结果；不是一键策略。最短可用路径仍是已安装的Linux研究版：登录→已有首次试用→研究报告；需要使用自己的合成样本做paper时，走下面的API链。Windows首次可用仍须接回原线程时钟/安装成果并真机验证；真实行情影子仍缺供应商授权和真实接收器。

## 中文界面入口

数据中心 → 检查并导入合成研究样本 → 填写名称并选择样本、参考日历、许可说明、声明四份原件 → 明确勾选研究使用声明 → 检查并发布。选择或名称改变会取消勾选，系统不改写原件摘要。大小/摘要错误在提交前提示，服务端业务错误保留请求标识及下一步提示。

成功后可查看快照与质量结果、前往AI研究训练模型，或“带入快照，配置模拟运行”。后一入口只预选观察快照，仍需明确创建/选择账户和策略；逐日结果与报告使用原有页面。写入未确认时禁止改文件，沿用原请求确认；不要刷新页面后换请求绕过。没有执行浏览器验收，已有类型检查、构建、Node与服务端渲染测试，以及下述Node至实际loopback API联合验证；均不等同浏览器验收。

## 导入请求

请求需要owner或researcher认证及 `Idempotency-Key`。查看者及worker不能导入，后续模拟账户操作仍仅owner。全请求JSON上限10MiB，含base64开销；单文件各自上限不是可同时用满的总额度。示例仅构造请求文件，不提交授权或自动发送：

```python
import base64, json
from pathlib import Path
folder = Path('your-self-authored-sample')
body = {
    'name': '我的合成研究样本',
    'sample_base64': base64.b64encode((folder/'sample.json').read_bytes()).decode(),
    'reference_base64': base64.b64encode((folder/'reference.json').read_bytes()).decode(),
    'license_evidence_base64': base64.b64encode((folder/'license.txt').read_bytes()).decode(),
    'declaration': json.loads((folder/'declaration.json').read_text(encoding='utf-8')),
    'research_permission': 'SELF_AUTHORED_SYNTHETIC_RESEARCH',
}
Path('checked-import-request.json').write_text(json.dumps(body), encoding='utf-8')
```

`research_permission` 是独立的研究使用声明，只有数据作者确实允许时才能填写。已有 `OFFLINE_SAMPLE_CHECK` 声明或成功报告不自动赋予研究使用许可。三份文件摘要仍必须与declaration完全一致；未知许可、空来源、损坏字节、真实数据声明均拒绝。

使用现有认证客户端向该接口提交请求文件，保留幂等键。成功响应含 `dataset_id`、`reference_version_id`、`raw_file_id`、`normalization_id`、`evidence_sha256` 和查询链接。相同请求同键返回同一结果；不同请求不能复用键。连接中断先用同键查询/重试，遇到PENDING按原有请求恢复约束处理，不盲目换键。领域层相同原件和转换会复用已有快照。失败可留下不可变参考记录或原件，但不会因此获得运行准入；不要手工清理它们。

## 后续既有接口

1. 用过去训练时段的独立样本导入训练快照，创建模型实验，让现有research worker完成实际计算。不要拿包含未来样本的训练模型做历史前向声明。
2. 用观察样本导入另一个快照。复用现有投资组合策略、规则、公司行为和现金流版本，明确各项合成假设；本接口不替用户选择资金和风险规则。
3. owner调用 `/shadow-accounts`，明确 `mode=BACKFILL` 和模拟初始现金；配置 `/report-policies`，再通过 `/shadow-strategies` 绑定模型、规则、参考版本及每日计划。
4. `/shadow-observations` 接受新 `dataset_id`；按交易日调用 `/shadow-runs`。通过 `/daily-runs` 查询每日结果，同日重复请求不重复记账。
5. `/reports` 创建DAILY报告，`GET /shadow-reports/{id}`读回；`/shadow-reviews`明确显示真实有效观察日为0。

本轮可执行集成例在 `tests/test_checked_sample_import.py::test_checked_import_to_actual_paper_run_and_report`：实际上传过去90行训练样本和240行观察样本、真实模型计算、创建账户、两日模拟、成交、同日重放、报告读取。使用HTTP TestClient和实际服务处理代码；未使用浏览器或外部行情，也不是独立网络服务进程验收。

导入保留准确样本、参考文件及许可声明包，并把声明包摘要写入原件许可字段。运行准入重新验证这些文件及有效期，绑定实际单位、参考版本和格式；缺失、损坏或复用其他单位/参考版本均关闭运行。许可仍是自有数据声明，不是已核验供应商授权。`license_authorized=false`、真实观察关闭、真实日增量0、实盘关闭。

新守卫加入代码身份：旧冻结策略不跨代码版本静默恢复，需保留旧记录并登记新的策略版本。完整3301项回归针对代码3850a5d3；本功能另有定向回归和独立反例，不冒称新版本已再次完成全套。

联合验证补充：已用Node组件处理器和实际api.ts连接隔离loopback后端完成请求发布及错误重试，再执行模型、paper与报告。未知请求绑定发起身份；切换身份或重试收到401/403不能清除原未知状态，需恢复原身份并确认。此结果仍不代表浏览器或Windows验收。

训练快照衔接：导入成功后的模型入口现在携带精确dataset参数，不与既有模型实验id混用。模型页不再自动取列表第一项；未找到或未加载的目标禁止创建，手动换快照会清除研究视图和预测确认。带入快照不证明满足历史训练截止条件，仍须核对未来信息与保留集。

安全完整性补充：直接API也限制声明64KiB和证据2MiB；checked入口在累计请求超过10MiB时停止读取。原件目录与文件符号链接拒绝，读取有容量上限。当前是角色共享工作区，不是多租户私有账户隔离；同键并发验证范围为单API实例。

## 每天查看纸面对账

在“日线影子运行”选择原模拟账户及其冻结策略，到“逐日运行与持久控制”查看“逐日纸面对账”：按交易日列出运行状态、核对结论、现金与净资产（元），并显示阻塞原因及下一步提示。完整订单、成交和账本仍在下方原始记录中。

“账本核对一致”只表示服务端已完成本系统合成账务核对，不是券商或真实成交确认，也不证明策略有效。“缺失日账务核对一致”表示缺失日记账恢复，不补造当日决策或成交。失败、运行中、字段缺失或对账证据不足时不会显示通过；应先核查原任务和账户健康状态，不另建账户规避问题。未决运行不凭超时自动接管。

该显示复用原有 API 与访问控制，不增加真实有效观察日、不授予数据许可。团队使用的数据套餐及许可仍需单独确认；供应商未接入，实盘保持关闭。当前验证为合成 API 调用与服务端静态组件渲染，未验证浏览器或 Windows 原生界面。
