# CONT52 candidate-1 冻结身份独立读回与最终检查单

只读审查，未启动测试、未修改源码/测试/冻结元数据/harness；本文件是非冻结review记录。

## 已核冻结

调用只读verify_freeze完整核对当前source/package/harness/metadata与frozen-source副本，全部匹配。源477文件，source_sha256=`cd76133cb2e3251d084d0ede3d23adcdbf6b321d83e1f9aefa1e5ca4805c04b5`；freeze文件SHA256=`c251392855fc7489e6660a848291a50f29225944c23c52be76273f7cd242dd8a`；冻结时code_commit=`ed6e3423d79c5089444e1037024af3826942ad57`。

package输入280、harness10、显式metadata9；合并副本513文件。VERSION=RELEASE.version=0.52.0-rc.1，RELEASE源hash及477数量相同。元数据冻结README/Plan/交付总计划/RUNBOOK/版本说明与锁文件；候选说明明确尚不声明最终通过。源码集合含新stress/progress/progress_schema以及独立/真实进程/迁移测试。

完整AST解析validate-release.py的subprocess.call得到47个Node脚本+1个Python诊断脚本，顺序与tests/test_cont17_release_independent.py独立名单完全一致，48个路径全部在源清单，新脚本名browser-cont52-stress.cjs已包含。此前41仅统计browser-前缀且.cjs后缀，漏掉6个cont45–cont50脚本，已更正；那不是完整集合。详见independent-browser-roster.json。包工作流固定原23+新增压力24正例、两否定案例；business write7/read[6,7]和精确comparison-execution-progress-v1的6→7声明已在被冻结harness中。

读取时后端协调器RUNNING、pid4889，命令完整pytest tests，无-k/-m裁剪，源/freeze摘要与以上一致。此记录不是后端完成或通过声明。已有开发通过数不计最终全集。

## 最终接受检查单（待真实收据逐项关闭）

- 后端：同freeze一次完整运行成功；JUnit实际tests/failures/errors/skipped逐项解释，日志hash及退出码匹配；失败/修复保留，冻结后产品变化必须另候选。
- 前端/构建：完整测试与生产构建实际成功；dist全部文件hash及source/freeze receipt绑定。
- 浏览器：47个Node+1个Python脚本完整最终运行；生命周期start/diagnose/stop、失败证据、实际系统Chromium154版本与锁Playwright1.56.1边界；新压力正常旅程、下载与错锚点结果存在。
- 包：15当前API导出+9最终浏览器输入与独立锚点；24具名正例逐项运行与2负例，原23不减；提取包成员内容与包hash校验；明确复用venv而非新依赖安装。
- 黄金/身份/权限/恢复：本候选独立测试覆盖精确费用/股数/延迟、阈值等于/越过/零分母、完整35槽、旧基线、stale fence/取消/HTTP指纹/历史篡改、bootstrap丢表拒绝与正式6→7；真实kill收据保持控制租约过期边界。
- 保全：停止写进程；覆盖全部新运行（开发失败/收集失败/最终/包）与仓库CONT52证据，额外输出根全部清点；持久归档和完整恢复逐文件内容/元数据/链接核验，非空文件真实存在。socket限制、portable元数据范围及文件恢复≠应用恢复明确。
- 资源：按修订1/1/7/2/3/8/2合24GiB累计核峰值、两盘分别reserve；不删除现场、不把重试预算重置。
- 最终一致性：再读verify_freeze、各相位source/freeze、元数据和包内容；证据链接均存在。接受报告可新增，不能改冻住版本说明把旧通过数带入。
- 发布：仅在上述通过后按授权提交私有版本分支/main，读回完整commit SHA与VERSION/RELEASE/发布说明；远端private/权限与当前HEAD收据单列。

全项目边界维持234项19/185/26/4、真实前向0/至少60交易日、真实来源授权/接口/Windows待验；数值PASS不授予策略或实盘资格。
