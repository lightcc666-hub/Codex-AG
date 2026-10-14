# CONT39 文献可比性卡：浏览器验收脚本

交付脚本：`scripts/browser-cont39-library-comparability.cjs`。本代理只执行了授权的 `node --check`（退出0）；**没有启动浏览器、真实服务或测试套件**。实际运行由root监督。预期9条流程，以真实运行summary为准。

输入沿用 ASHARE_BROWSER_URL、ASHARE_BROWSER_VAR、ASHARE_EVIDENCE_DIR。所有资料由脚本通过原API自建：一个自著合成条目、固定原文版本、三个实际段落的精确引文证据、一个既有七维NEEDS_EVIDENCE评审。不依赖旧浏览器脚本数据，不伪造真实论文或收益，不需要外部服务。

真实UI流程：

1. 首卡全部14字段UNKNOWN，逐项缺失理由，费用不补零。
2. 明确采用当前头追加金融修订：CN_MAINBOARD/DAILY及来源报告IC 0.01→0.03、净收益0.02→0.01；读回并显示合法负面来源观察，明确非本项目实测。
3. 从原文证据锚点展开精确引文，内容与固定原段落相同。
4. 再追加US_EQUITIES/MINUTE修订，并移除不属于该段落的金融指标；UI选择两张固定卡比较，市场/频率blocker、费用UNKNOWN、ranking_allowed=false、INCONCLUSIVE及两列均保留。
5. 明确改为ENGINEERING_TOOL，投资专属字段N/A并给理由，其余UNKNOWN；只登记解析成功率0.80→0.95，不要求收益。
6. 四次保存均追加，旧content_sha256、fields、metrics不变，前序关系可核查。
7. viewer读历史200，写入403，head仍4。
8. 刷新恢复全部历史，原七维评审内容hash、资料状态/等级与任务队列不变。
9. STOP不变、live_enabled=false、无浏览器pageerror。

场景中的指标均为“原文报告的自著合成数值”，不是本系统执行投资回测/解析性能测量，更不是策略有效性证据。示例B明确不沿用A的指标；工程卡切用途后清空金融草稿，避免隐含迁移。

产物：`cont39-library-comparability-browser-summary.json`、成功截图，失败时独立截图。summary记录实际条目/版本/证据/卡ID、历史hash、比较结果与实际flows；不输出登录令牌。不改validator或共享测试文件，root自行接入完整套件。
