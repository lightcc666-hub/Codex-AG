# CONT44 验收harness静审

本记录只代表代码审查，未执行七门、安装或服务。最终结果必须读回实际证据。

`final-gates.py`按build→frontend→七case隔离重建→安装包→fresh首次安装→完整browser→单次完整backend顺序，subprocess check=True，任一失败停止，不自动拼接/隐式resume。新/workspace目录拒绝覆盖，容量预检8GiB，最终源码及四根payload重验。backend最后真实完整tests且fail/error/skip均0。原运行失败需保留并按具体变化重新决定门禁，不能仅改脚本把失败跳过。

`isolated-reconstruction.py`源阶段用TestClient与真实执行器生成六家族七个已发表包，显式FULL先发生真实最终计算，随后才导出；这不是偷偷执行用户原计划。重建阶段复制冻结源码/锁到新checkout，新venv禁system-site-packages、pip锁安装，-I运行真实统一CLI；audit阻断原仓库和所有合成导出原runtime，sqlite连接双重阻断；外置SHA逐case从源导出单独传入。实际输出必须同时numerical EXACT、governance VERIFIED、whole=false、live=false。FULL必须从重训模型重建。不是OS沙箱/断网证明，没有阻断网络系统调用，不应宣称该脚本证明任意不可信代码安全；其运行对象是项目预审可信源码。

`package-exercise.py`真实恢复历史试用/报告/月评/政策/多旧产物、验证STOP与源事实/凭据保留，使用安装代码HTTP与CLI，导出/读取前后jobs相同。此门复用宿主Python环境，不能代替fresh安装或隔离重训门。保留这一范围说明即可，不需为重复安装增加无效轮次。

`fresh-install-journey.py`源复制排除.venv/node_modules/var/dist，清空继承ASHARE路径令牌变量，隔离缓存，执行原install/start/browser/stop/backup/restore；备份排除凭据，恢复启动产生新凭据，再由普通UI读回原trial/report/jobs及持久STOP，无POST、无FINAL读取。端口/PID身份双核并finally清理，失败保留目录。它使用既有Python/Node/corepack/系统Chromium，是Linux新应用安装，不是空操作系统、Windows或真实数据验收。安装前资源及命令时间/日志摘要记录充足；源码复制清单与冻结源需最终独立逐项读回。

静审发现CAPTURE脚本把Node fetch Response.ok布尔值当r.ok()调用，会导致原STOP后capture TypeError；已报告root，随后只读确认CAPTURE已改为!r.ok；READBACK的PlaywrightResponse.ok()则应保留。未运行失败，不捏造失败日志。当前first-install输出在evidence/final-first-trial-install（不在round-4），最终readback按此路径核验。

`review/final-readback.py`已适配七门、六家族七case、fresh安装/恢复、40browser/208flows、222以上实际包清单（按实际manifest计，不硬编码旧数）、最终collection逐node和旧gzip4字节mtime例外、原发布元数据与234行CSV/JSON。仍等freeze/collection/允许audit范围和实际final记录后才执行；不预先生成PASS。

## 第二候选安装路径失败与显式续行

独立只读核验：失败fresh记录源码与当前第二候选同为 `571fac6f004861a1769fc04b135f03f6c1676cef04feebd38f073266af83119a`；当前源码和四根payload仍匹配冻结。原失败harness逐字节摘要等于失败record的data_input；原wrapper日志摘要相等。差异逐行比较仅workspace_parent由`/workspace/cont44-final-temp-attempt-2`改为`/workspace/c44-install-3`，无产品、断言或流程改动。

保留结果显示依赖安装、原进程start/diagnose均exit0，Chromium进程在创建SingletonSocket时报路径过长、首用browser命令exit1，finally原stop exit0且端口关闭/进程记录清除。没有证据表示业务试用或恢复已通过，此次FAIL保持原样。runtime及全部失败文件保留，不删除。

`continue-after-install-path-failure.py`在启动前重新核当前源码/根payload、前四项check_record PASS同冻结，要求新短目录不存在、最终fresh/browser/backend记录不存在；按fresh完整重装→完整browser→单次backend串行check=True。独立检查当时final-backend.json/xml确实不存在。此为同源工程环境路径错误后继续尚未完成的门禁，不是拼接不同候选或失败后端子集；最终仍要求2579一次完整后端和全部七门真实结果。当前前四项可复用，旧第一候选的证据不混入。
