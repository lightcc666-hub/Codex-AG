# 候选2后端全集与六旅程实际证据独审

cleanup_review，2026-10-16。只读核验原始XML、日志、终态收据、冻结文件与补验源码归档；未重新启动测试或改冻结文件。此时浏览器仍由root原进程执行，不作其通过声明。

结论：候选2单次完整后端 **2953通过、0失败、0错误、0跳过**，独立XML逐testcase计数与suite声明相等；日志耗时1350.71s，XML记录1350.694s，协调过程12:22:42.510573至12:45:15.266468 UTC、exit0、PASS、capacity_aborted=false。两条warning分别为Starlette使用的anyio弃用别名，以及重复RELEASE.json负例触发zipfile警告。该结果属于修复后的同一候选2，未拼接候选1成绩。

后端XML SHA256：`61c5746f7e24627cac9871e50770cf3c8e04bc3809085eb838b10f13294a821b`。

六项补验另一次 **6通过、0失败、0错误、0跳过**，XML逐例核实CSV/Parquet黄金值、两页确认后第三页故障新进程续作、发布提交前崩溃、EXTEND边界与重放、来源过期、旧实验报告不变。日志及XML均6.50s，协调12:45:28.186154至12:45:35.076887 UTC，严格在后端终态之后；exit0、PASS、无termination_reason、frozen_inputs_unchanged=true。它是额外六旅程证据，不将2953与6相加冒称同一次全集。

六旅程XML SHA256：`f85244fc941ef921ce5b5165c1832859409ba9c29ffed28c9651020a05906ea5`。补验source.tar.gz实际打开，337成员名单精确等于result.files且每成员hash相符，归档SHA256 `f96eea58f0f5a0665386aebdc0057c51ae1b401505e3aecfdf99fd1d9d6a1794`。记录峰值tmp13,385,728 B/workspace1,105,920 B，低于256MiB/2MiB；双reserve满足，无容量中断。

冻结实际SHA256 `b443c76325243850bc4ad188ceb1b75c4a20a1d8b6ac16107547b6fec4ca28bb`；重枚举完整458源文件名单及内容与freeze.files相等，重算源码身份 `4248105afc544a5206436634089ee594e9f03a906189c6d06d0191a1e4eefa29`。另外9元数据、5harness、272package输入当前hash全部匹配。后端payload_inputs全部读回匹配；source/payload/history/helper/dist不变标志均true。收据绑定的候选1归档、清单与verification三份外部保全文件当前hash全部吻合。

本次验收范围仅工程后端全集及补验。浏览器全集、21项隔离包和候选2双根归档尚待各自终态及非作者验收；不据此声明全包已发布。真实行情授权UNKNOWN、Windows和真实接口未验、前向观察与实盘条件不因工程测试改变。合成故障注入不等同供应商真实超时资质。
