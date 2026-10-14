# CONT41 缺陷与失败保留

- QA41-01：独立首轮15通过/1失败，失败EW残留EXACT评价被误用作统计基准；作者加完成态和精确资格检查，定向复核3通过。原失败JSON/log/XML保留，最终全集另验。
- UI41-01：root静态审查发现原始JSON编辑到null、含null数组或嵌套对象时显示组件可能崩溃。新增安全显示投影；保留原始请求文本，不隐式纠错；2项前端解析反例通过，真实浏览器链另验。未编造实际崩溃日志。
- ENV41-01/02：首次隔离安装Python成功但corepack默认缓存目录ENOENT；第二次配置corepack后pnpm默认数据目录ENOENT。两次真实失败与当时脚本字节保留。第三次仅新scratch显式COREPACK/XDG/PNPM缓存环境，未改HOME、依赖锁或扩大权限；结果见clean-install-isolated-dirs。
- AUX41-01：root读成功probe结果时误访问hardware.node_version键产生KeyError，实际结构是hardware.runtime_versions；随后正确读回。仅辅助读取命令失败，不是安装/计算失败，未重启安装。

全部当前失败与历史CONT34的2170通过/2失败、两项metadata定向记录均保留，最终不能拼接计算通过数。

- DOC41-01：提交前git diff --check发现CSV导出的CRLF被Git判为尾空白；当前CSV仅归一为LF，234条内容与状态不变。该文件不在源码或包payload范围，最终源码/元数据不变；通知独审读回新CSV摘要。

- 原始下载证据例外：staged diff检查仅对evidence/round-4/browser-final/raw-original-download.csv的241个CRLF行报尾空白。该文件是浏览器原字节下载证据，必须保留，不做换行归一。排除此单一原始证据文件后其余staged diff检查通过；不是忽略源码空白或修改原始数据。
