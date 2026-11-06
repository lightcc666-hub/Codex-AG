# 官方元数据来源：实际网络与访问规则核验

基线 b685f70774c5664f60757d02433317a3c561bb89。2026-11-06 UTC，当前Linux项目环境。未修改生产代码、持久环境、DNS、代理、CA、订阅或凭据；没有浏览器操作。检查只在独立分支 continuation/public-source-probe-20261106 留存证据，不推送。

## 实际项目网络结果

使用现有 search_records / SafeHTTP，临时内存配置 remote_enabled=True、metadata_only=True、keys={}、contact_email=None。未调用from_env读取用户凭据到请求，固定查询 portfolio，单源max_results=1/max_requests=1/max_attempts=1/max_seconds=12。保留trust_env与现有DNS/IP/TLS守卫，没有更换传输路径、重试拒绝或使用文档检索通道代替API运行。

| 来源/正式主机 | 项目环境结果 | HTTP请求/响应字节 | 解析/接收时间 |
|---|---|---|---|
| arXiv / export.arxiv.org | DNS_FAILURE，0.036s | 0 / 0 | 未运行/不存在 |
| Crossref / api.crossref.org | DNS_FAILURE，5.023s | 0 / 0 | 未运行/不存在 |
| OpenAlex / api.openalex.org | DNS_FAILURE，0.017s | 0 / 0 | 未运行/不存在 |
| GitHub / api.github.com | DNS_FAILURE，5.023s | 0 / 0 | 未运行/不存在 |
| OpenReview / api2.openreview.net | DNS_FAILURE，0.034s | 0 / 0 | 未运行/不存在 |
| Semantic Scholar | 未尝试API：官方产品/许可页读取403，条款核验受阻 | 0 / 0 | 未运行/不存在 |

前四项开始于05:30:35 UTC，最后一项OpenReview结果05:30:56 UTC。日志的evidence_mode=LIVE_REQUEST只表示未使用MockTransport的执行模式，**不表示成功访问真实端点**。所有已试源都在DNS校验阶段失败，未抵达HTTP层。不能将此归因为供应商HTTP拒绝、代理错误或订阅限制；现有程序只保留DNS_FAILURE，未获得更细根因。结果generated_at是失败报告生成时间，不是来源接收时间，没有补造retrieved_at。

没有导入真实元数据、保存论文/摘要全文、建立资料作业/目录记录或更新real_endpoint_verified。原始失败证据在results.json、openreview.json及probe.log。probe.py仅记录本次四源命令，不自动运行。当前持久配置读回仍remote_enabled=false、metadata_only=false（后者兼容默认）。

## 官方访问规则核对

以下通过文档检索工具读取，是文档核查，不是当前项目网络连通证据，也不是对用户全部用途的法律许可判定。仅概括与本次最小匿名查询直接有关的条件；原文日期和服务政策可能变化。

- **arXiv**：旧API要求全机器合计每3秒至多一请求、单连接；不能增加机器绕过。API与论文许可分开。官方入口要求使用arXiv数据时致谢。此轮只进行一次DNS失败尝试。来源：[API条款](https://info.arxiv.org/help/api/tou.html)、[API入口](https://info.arxiv.org/help/api/index.html)。
- **Crossref**：公共REST可不注册查询；多数元数据可再用，但部分摘要仍可能受版权保护。匿名公共池可用，polite池需要提供真实邮箱，本次未提供邮箱或进入该池。来源：[REST文档](https://www.crossref.org/documentation/retrieve-metadata/rest-api/)、[池说明](https://community.crossref.org/t/rest-api-pools-which-to-use-and-when/15317)。
- **OpenAlex**：所读官方页面更新时间2026-11-03，说明少量基础查询可无key，游标翻过第一页需要key；无key与有key预算/限速不同。不能沿用旧的“所有请求强制key”或“完全无限免费”说法。没有申请key、发邮件或购买额度。来源：[认证与限制](https://help.openalex.org/api/authentication/)。
- **GitHub**：公共数据允许匿名REST，基础额度60请求/小时/IP；搜索另有更严格额度。仓库元数据访问不等于仓库代码许可或执行许可。来源：[官方限速说明](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api)。
- **OpenReview**：所读条款更新2026-11-05，元数据适用CC0声明，但读权限仍受readers/nonreaders控制，文章许可分开；只使用公开读取入口。没有登录、获取个人档案或尝试非公开对象。来源：[条款](https://openreview.net/legal/terms)、[API2文档](https://docs.openreview.net/reference/api-v2)。
- **Semantic Scholar**：官方搜索结果能显示API产品与License Agreement入口，但直接读取两个页面均返回403。未改域名/通道重试该拒绝，不把搜索摘要当作完整许可确认；因此未继续试API，也不标条款通过。受阻地址：[许可页](https://www.semanticscholar.org/product/api/license)、[产品页](https://www.semanticscholar.org/product/api)。

## 后续衔接

当前直接阻塞是项目环境对五个官方主机的DNS解析。需获准的环境运维恢复正常解析后，重新进行同样的小请求；本轮未要求关闭代理/CA/DNS校验。获得实际响应后才能核验现网schema、响应摘要与接收时间。文档可访问不能替代这一证据。

Semantic Scholar另需官方许可页恢复可读或提供可信条款原件，再确认允许用途。其他来源的批量、商业再分发、全文及第三方处理仍应分别审核，当前未赋予这些权限。离线合成适配及人工审查仍可使用；不启用自动策略提升、真实行情或实盘。

离线关键回归：8 passed、68 deselected、0 failed/skip，1.49秒；六源合成解析、默认关闭与元数据导入/人工审查。命令为 `.venv/bin/python -m pytest tests/test_connectors.py tests/test_literature_metadata_review.py -k "six_real_adapter_shapes or disabled_config or metadata_only_search"`，显式ASHARE_VAR_DIR与basetemp位于全新public-source-probe-20261106目录。offline.log保留全部输出；68项为本轮主动未选，不记通过。未改生产源码，不重复长套件或重建前端。
