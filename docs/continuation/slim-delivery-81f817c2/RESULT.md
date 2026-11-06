# 精简候选目录安装、构建与真实研究验收

应用源码仍固定81f817c2b43c6d344f56d007e21fe104ef2ec3a0；新目录/workspace/research-slim-81f817c2。源清单来自上轮297文件，每一源文件先核对SHA256。只覆盖本轮交付文档，未修改应用代码或旧checkout、旧运行数据；未创建项目备份/归档，无上传/push。冻结84314530不变；前轮默认合成var可能初始化记录保留。

## 清单闭包修正

派生清单manifest.json共294文件、4,607,688字节。移除开发AGENTS/PRD/Plan和历史docs，根README替换为自包含操作说明；apps/web/README去掉旧浏览器验收措辞；保留两离线工具说明，补入上轮遗漏的docs/OFFLINE_SAMPLE_CHECK.md，修正离线研究说明链接。示例README所需文档现在存在。最终Markdown本地文件链接检查0缺失；未宣称锚点/外部网站都验收。

附REDISTRIBUTION.md，明确没有授予项目开源或公开发行许可。THIRD_PARTY_NOTICES.txt保留官方锁定安装包的React19.3.0、React DOM19.3.0、Scheduler0.28.0、Lucide React0.468.0、Vite6.4.3许可证全文及摘要；不是网络摘抄或自编许可。Python解释器、wheel、venv、node_modules不在清单；若未来捆绑这些组件须另做完整许可清单。最终bundle全部代码的许可溯源与项目发行授权仍待确认，本次记录不能替代权利人决定。

## 仅精简目录实测

精简目录开始时只有清单文件，无.git、tests、历史docs、venv或node_modules。新Python3.12 venv从官方PyPI按requirements.lock安装，pip check通过；新Corepack缓存与pnpm store，精确11.19.0、官方npm registry、冻结锁文件安装成功。npm run build包含类型检查及Vite构建，成功。构建后全部294文件SHA256仍与清单一致，三份dist字节完全相同；锁文件无变化。

离线样例实际80会话、54笔模拟成交，0真实观察日，不建立账户/业务runtime。外置验证脚本在其他cwd执行未确认、重复输出、混用输入三负例：均退出2并返回预期错误码，旧报告字节不变，无无效输出或runtime。验证脚本位于证据目录，没有临时把tests补进精简目录来使验收通过。

实际manage start→diagnose→合成数据→实验→独立worker回测→报告→stop→start→diagnose→相同报告/任务列表→stop成功；80净值点，worker身份与管理记录一致，job SUCCEEDED。重复启动拒绝，匿名/jobs拒绝；第一次stop后端口释放且原PID身份不再运行，重启报告SHA256与jobs完全一致，最终进程记录移除，服务均停止。所有新数据位于/workspace/cont54-runs/slim-delivery-81f817c2/managed-runtime，登录令牌未写入验收日志或交付清单。

本轮安装/构建/关键路径未发现新的运行必需文件缺失；缺失项是有意不交付的开发测试套件、完整源码历史和历史证据。npm test不是精简版本验收命令；不会虚报完整后台功能或所有维护CLI均在精简树实测。未运行浏览器，未运行Windows，未接真实行情/实盘。

原始安装日志pip.log/pnpm.log、全报告与合成runtime留在本轮运行目录。没有为留证再次复制依赖或数据库。manifest与verification/lifecycle结果作为小型交付证据提交；没有归档或外发。

独立/root/review_action_pit复核：294项bytes/SHA全部一致；289个标注81f817c2来源文件与git show逐字比较无差异，余下4文档覆盖层及1第三方通知；7个本地Markdown文件链接有效；5包许可证原文、摘要、版本元数据一致，无新增敏感项或许可夸大。复核指出运行后目录含清单外__pycache__/pyc、tsconfig.tsbuildinfo、.venv、node_modules：**以后只能按294项清单交付，不能递归复制或打包整个验收目录。** 本轮未把这些安装/构建产物加入清单。
