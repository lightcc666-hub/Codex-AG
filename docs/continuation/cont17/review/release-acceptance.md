# CONT17 v0.17.0-rc.1 独立发布验收

审核者：`/root/resume_release_audit`。结论：**PASS_SOFTWARE_LINUX_ONLY**。批准用户已授权范围内，将本候选的已验证源码、锁、构建和脱敏证据同步至对应私有GitHub；最终提交/版本分支和逐文件远端校验由root完成后记录，本文件不预先声明GitHub写入成功。

## 发布身份

实际逐文件比较主工作区、`/workspace/cont17-clean-restore/ashare-research-system`和上传暂存目录，三处168个源码均等于冻结清单，源码SHA256 `506e9c8e811eb143b210659d9fda437076a023d1eca6169ab1fa46e2285f59c9`。依赖锁与三个构建产物三处字节一致，完整逐项摘要见`release-independent-check.json`。

- requirements.lock：`c5329987b6daca63c62899f00ca7c8f29f31f6fc2cfaef7311e5d3df6b877bd3`
- pnpm-lock.yaml：`6c96d958779b817f0bd226ebc41cf0478807729e3474ceb831db2011eb19eef2`
- 构建index.html：`bcbfe8a1e2494b3f813a48752fb3b57889853111b59c0d079fd75a276713c5e3`

README、VERSION、RELEASE与中文版本说明指向0.17.0-rc.1，保留原始交付元数据，解释历史暂停/继续与候选状态，未将全PRD、Windows或盈利标为通过。旧README根RELEASE归属表述已更正。

## 真实最终验证

独立核查round3/4共11条运行记录，源码、依赖、日志完整性均PASS，退出均0。主环境后端1048通过；干净安装环境最终后端1048通过（217.87秒）、前端10通过。主环境与干净环境分别17个真实浏览器脚本，逐份summary均PASS、page_errors为空，各84个记录流程，包含2组API检查；不称84纯UI，也不把重复两套合计168新场景。两套lifecycle末尾均进程记录移除、端口关闭。独立16项与本切片50项均是1048子集。

fresh安装记录真实为从无venv/node_modules目录执行安装器，28.634秒、退出0。之后修复源码同步到同一新装环境，最终168源码逐字节重新核对并执行上述全量复测；安装器及依赖锁未变。**本次批准“新安装环境中的最终源码复测”，不声称最终打包ZIP从未修改地重新安装，更不虚构ZIP摘要。** 这关闭先前暂停的Linux软件候选验收缺口，不代表任意新机器迁移/回滚或Windows验收。

## 当前证据与承接

独立inspect_index在主目录及暂存目录均PASS：19条有效、12条完成需求有证据、0问题；索引JSONL SHA256 `7167447499dce7b2cf154be540ba0f57a61645f01de4e6cb081bbb6eb30472a4`。当前真实认证报告读取/刷新/下载3流程另验，不加到84；下载Markdown摘要 `33f733b75361a9b101be6fd0359c65b26a76328048d2d66be7ac11e95e1828ce`与summary一致。

核心签核保持原字节，SHA256 `029c6356db2eee946852fa0a20d68dcd5ccd35d9234ce225f86c0ef26251eaf7`。65风险记录、234需求路由及3冲突的承接边界见mapping-acceptance.md，不声称本轮重新验收全部需求。矩阵仍12完成/176部分/41未实现/5阻塞，RQ-Q19保持partial。

## 上传暂存清理与最终提交门

第一次独立扫描实际发现暂存副本含旧基线运行生成的var凭证/数据库及缓存，已立即阻止将整个目录视为可上传；仅记录路径、未读取或输出令牌值。root仅清理上传暂存副本，原研究数据保留。原扫描存publication-independent-check.json，处理路径存staging-cleanup.json，不能把首次失败记录删成通过。

清理后只读复核`stage-sanitization-check.json`：2394个清单文件加manifest，共2395文件；全部路径/字节数/SHA与当前v0.17清单一致，无重复路径、无var/凭证/数据库/依赖/缓存等禁止项。此为签核前暂存快照，签核及审计文件加入后root须重新生成最终清单、扫描禁止路径并逐文件验证远端树；禁止在已清理暂存目录执行测试或运行服务再带入新生成数据。原始Drive ZIP字节保留，未替换Library。

本次仅合成研究软件候选。真实行情/市场基准、外部模型/券商、付费服务、Windows实机、真实前向影子观察与实盘授权不在通过范围；实盘保持关闭。年化诊断不构成策略盈利或晋级结论。后续按剩余需求继续推进。
