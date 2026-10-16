# Candidate2 harness 与清理终态独审

审查者：cont50_contract（五个候选2 harness 非作者；cleanup.py 作者，不将本报告冒称其独立代码审查）。结论：审阅范围内无阻塞，可由 root 在预算门通过后冻结并顺序执行。此结论是静态审查，不是任何候选2测试通过声明。

## 身份与验收

- 候选2使用独立 final-source-candidate2.json、candidate-2/round-4 和新运行目录，旧 candidate1源码、元数据、dist及证据由精确SHA保留映射绑定。旧2950通过不等于候选2最终通过。
- RELEASE prior_release_metadata继续指向v49历史文件；prior_candidate_metadata另指candidate1原始RELEASE。没有把上一候选冒充上一发布。
- runner拒绝非candidate-2身份和已有运行输出；枚举源码检测新增/删除，前后绑定源码、元数据、锁、harness、package inputs和保留证据。完整后端命令执行tests目录，浏览器执行完整validate-release.py；独立release roster预检含XML精确测试名单和无失败/跳过检查。
- build产生当版dist全成员size/SHA清单，browser/package在前后绑定dist清单及成功build coordinator。不能以旧构建文件替代。
- 输入准备强制当版15个API新导出加6个当版浏览器下载；包验收精确21命名项、六研究族及新增数据连续性项，独立anchor、源码hash、输入hash前后绑定。保留旧输入只作历史证据，不拼接旧通过。
- 包验收解包逐成员校验与当前源码一致，CLI从解包目录导入，保持复用锁定Python环境、未新装依赖、未执行包升级/恢复的明确限制。business5→6和ledger2→4只在包声明，不能冒称该harness执行过迁移。

## 容量与运行限制

后端入口要求workspace≥1.25GiB、tmp≥6.75GiB及合计≥8GiB，保留归档预算；执行期间每秒观察，640MiB触发保全停止，退出低于512MiB不能PASS。这是轮询而非配额。导出额外限制runtime256MiB/output64MiB。包入口tmp≥1GiB/workspace≥0.625GiB。

非backend runner按work挂载轮询，包实际写tmp，包脚本自身仅入口容量门；root仍须以阶段预算监控tmp，不将此实现描述为全挂载硬配额。冻结与运行由root串行调度，不能并发修改输入。全量最终数量、无失败/跳过、浏览器全名单与21项结果仍须在实际终态独立检查；本静审不提供完成证据。

## 清理实际结果核对

已读取preflight-result和cleanup-receipt，并重新计算receipt中的四项输入SHA全部一致。preflight完整132650成员、69组硬链接、8样本内容/元数据及新恢复8文件均通过；依赖13860成员、42非CAS保留文件通过。清理receipt仅含12:10授权三根，均REMOVED，无partial或unexecuted；保护集28449文件摘要不变。tmp实际回收5292412928字节，workspace净回收128094208字节。结束空闲workspace1375854592、tmp7782395904字节，准备余量后双门通过。授权已用尽，不能重跑或增加删除。

清理代码独审来自cleanup_review签名；本报告对实际receipt复核不替代该非作者审查。保留归档仍是单环境副本，完整运行重启/SQLite-WAL恢复未验证，host/wrapper进程可见性仍有限。

## 审查绑定SHA256

- `freeze-candidate2.py`: `bf98fcac78d9ed9b4937494328481dbb90b0eda79dc7e76eff9e5eab2c5ce49e`
- `final-runner-candidate2.py`: `6f2395fcf5b8dde5ca7bbb5174fd61b04241657a1ca0ce592b7943015f882dea`
- `prepare-final-package-inputs-candidate2.py`: `8cf570ba42a965cd7ed973f8f81f3ae3e80b3a5a4c75a36e148ad6803c8dc9c7`
- `export-current-package-inputs-candidate2.py`: `904d1142b120616319938997b45938ac9057611891234fdde93d6ea01f3280e1`
- `package-exercise-candidate2.py`: `fd0beff872cdb8f5dda51690ac358463c8e906030296a4ad233e1dfed9b236fa`
