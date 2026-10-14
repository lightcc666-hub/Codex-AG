# CONT39 本版本发现与修复

## 实施前独立审查

发现复用review表将干扰旧评分首评兼容：root按kind隔离旧首次判断；独立测试将验证。新审查按API追加并核摘要，不宣称旧表拥有全表不可变触发器。

历史原文读取错误可能遮蔽资料详情；新可比性历史组件独立读取，失效证据只显示动态复审覆盖而保留原审查内容。

本文件持续追加实际失败、修正和验证，不删除失败原日志。

## 执行环境与独立首轮

07:24–07:25 UTC环境切换时root终端工具短暂不存在，实际错误TypeError: tools.exec_command is not a function。07:25:13实查原工作区与所有改动在、无pytest/verify进程；不重建/不重复开测，见planning/environment-recheck.json。

独立首轮以pytest入口运行发生ModuleNotFoundError、退出4；保留independent-initial记录后改用同venv python -m pytest。该次33通过1失败：独立测试误要求旧item_detail接口过滤新kind，合同仅要求旧UI过滤，API保留带kind的历史；按合同调整测试并继续新增反例，不改产品行为迁就测试。详见round-2原日志和独立review。

root静态复核发现新UI由UNKNOWN切REPORTED仍发送missing_reason空字符串，违反API要求null；已交由UI作者修正，未以放松服务端校验处理。

最终包首次失败：隔离夹具含两段相同source identity/v1创建，第二次不同正文被IMMUTABLE_VERSION正确拒绝，未进入包安装/真实服务。保留final-package-initial JSON/log及package-exercise-before-dedup.py原字节，删除重复创建/重复读回段，保留两卡与证据/未知/负面观察和原事实读回。重复写入来源未证实，不断言是环境重连造成。产品源码/根元数据/包字节未改变，续跑包与尚未启动的完整浏览器/后端。

独立扩展42实例中41通过/1失败，译文夹具遗漏原文数字被正确拒绝；消重并使用保留原文本的合成译文后39项通过。未保存消重前源码字节，不补称其原件可恢复；原42项JUnit、日志与verify源摘要保存。最终包原脚本则在去重前完整保存。

冻结前收集2408 nodeids；初始expected-test-count的nodeids摘要未包含文件末尾换行，root在最终读回执行前静读校准为实际保存文件字节摘要。只修证据索引，不改源码、测试用例或根发布输入。

最终独立读回首次因预收集/执行的旧gzip.compress参数ID中的mtime不同退出1；精确核2407节点相同、唯一两项gzip头除mtime四字节外全同后通过，见review/readback-nodeid-difference.json。该文件为事后工具异常记录，不冒充原始console日志；未改产品或测试，未补跑全集。

提交前默认git diff --cached --check将浏览器保留的原始下载CSV的CRLF标为行尾空白；CSV为精确保留原件，未改字节。按core.whitespace=cr-at-eol核验该工程提交通过；此项为文本格式诊断，不是测试失败。
