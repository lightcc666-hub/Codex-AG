# candidate-2 同冻结浏览器环境修复重跑独审

结论 **GO，仅允许补充manifest所列完整browser重跑**。不重跑已通过后端，不代表浏览器已通过。仅写review，未改冻结产品/测试/harness，未运行测试。

旧browser-cont34-library-index.cjs使用repo/.venv/bin/python，而新依赖实际在/workspace/cont52-venv，路径不存在导致seed失败。环境修复仅添加repo/.venv指向同一既有venv；独立确认链接目标及requirements.lock全部版本零差异，verify_freeze仍完整通过。原失败runtime、截图、日志和FAIL收据保留。

补充ops协调器与冻结runner逐差异核对：仅接受browser phase，命令仍/workspace/cont52-venv/bin/python scripts/validate-release.py，固定新work与round-4-browser-retry1 evidence，保持互斥锁、已有进程检查、27.5GiB累计/逐盘reserve、完整source/freeze/dist前后核验。执行前后另核ops自身、supplement、原runner、原失败receipt、锁文件和venv target。已补强复制build证据的原件/副本逐项hash前后验证。

ops SHA256=48bfb96bae45387141c9ad514c42d865dad514f09194ad32fbfe6d3928e4ff7a；supplement SHA256=84a294d1c78ad0b52cb80cbe428be69546bd977b9e5bf75ea29faaac23f1e665。原runner、失败receipt hash独立匹配manifest。4份build/dist收据原件与retry副本逐字匹配，语义BYTE_IDENTICAL_COPY_NOT_NEW_BUILD；不能冒称重新构建。

完整47 Node+1 Python从头执行，不拼接失败运行前段通过数；新收据绑定同candidate2 source01ff915d…a002及freeze5e0ffa96…f13f，同时记录补充ops/manifest身份。最终报告须明确浏览器第二尝试和环境修复。后续package inputs使用成功retry目录真实导出，不修改原失败收据。

当前free12265381888B覆盖10.75GiB=11542724608B剩余完整预留。负责人补充原失败runtime85700KiB+evidence59596KiB约149MB均保留；重跑及包仍受原0.5GiB阶段累计和全部恢复预算，超项即停止重估。新补充操作未扩授权，不删除任何现场。
