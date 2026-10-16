# CONT48 包验收脚本修复复核

日期：2026-10-16 UTC。复核者：campaign_contract。结论：此前提出的三项问题在当前脚本源码层面均已闭合。仅只读审查并写本记录；未执行准备器、包脚本、runner或任何测试/服务，不打断正常运行的最终后端。

| 问题 | 本次核对结果 |
|---|---|
| 浏览器证据与当前冻结/包源码未绑定 | 两脚本按与runner相同的SCOPE/EXT完整枚举文件，精确核对freeze.files并重算source_sha256，能发现新增/删除。prepare要求browser execution/coordinator均等于当前freeze；package要求inputs.source_sha256相等。准备写入前、构包前及验收末尾复核源码与freeze文件字节。 |
| 准备器和输入清单未钉住 | runner payload_inputs现含prepare-final-package-inputs.py、package-exercise.py和runner自身；package阶段必须显式--inputs，限定仓库证据路径，核输入源码摘要，再保存清单字节SHA并在结束重读。prepare生成的观察证据也包含final-source文件字节。 |
| Python优化关闭验收断言 | package-exercise.main在操作前显式拒绝not __debug__或非空PYTHONOPTIMIZE，不依赖assert执行此门禁；因此不会在-O下绕过关键验收。prepare自身采用显式check，不受-O移除影响。 |

版本、18例完整名单、固定历史campaign的2假设/1逻辑运行属于既定证据输入断言；本复核未发现为通过而缩减分母。依赖复用、非独立新venv、未在包脚本执行迁移/备份等边界仍明确。

此结论只关闭上述静态设计缺口，不代替即将完成的同源码后端、最终浏览器下载、独立包CLI运行和发布读回结果；不宣称完整S1/真实数据/Windows/前向验收。

| 审查文件 | SHA256 |
|---|---|
| `docs/continuation/cont48/evidence/prepare-final-package-inputs.py` | `ad5a76c46f5120598d8bc776c5f27c9e9b663e910713b721a020eea5dde23c74` |
| `docs/continuation/cont48/evidence/package-exercise.py` | `7895960abd38bc5290bb87c6622a88b45bf1ed7b45473507af914f5686a4db21` |
| `docs/continuation/cont48/evidence/final-runner.py` | `f323eeaaa937fa523947f7746ec4c36b648c3a8e756f799e413285b08a2b7b3d` |
