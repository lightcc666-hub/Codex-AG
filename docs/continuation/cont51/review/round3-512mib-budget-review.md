# Round 3 有界预算调整独立意见

结论：当前容量支持将 **round3累计上限** 从256 MiB明确调整为512 MiB；不降低final tmp7 GiB、workspace1.25 GiB，不删除、不挪最终预留。此意见不是启动测试或修改执行器。

只读取样（2026-10-17 UTC）：

|项目|字节|
|---|---:|
|tmp available|9,060,573,184|
|workspace available|1,542,086,656|
|round1 已占用|13,619,200|
|round2 已占用|76,201,984|
|round3 已占用|290,906,112|
|round3 新累计512 MiB上限|536,870,912|
|round3 还能新增|245,964,800|
|新增耗尽后 tmp available|8,814,608,384|
|final tmp7 GiB预留|7,516,192,768|
|上述预留之外剩余|1,298,415,616|
|workspace 超过1.25 GiB的余量|199,909,376|

已占用的round1/2/3已体现在df available中，不能重复扣减；它们完整保留。若还允许round1/2各用满原256 MiB，它们另外需447,049,728 B，扣后仍有851,365,888 B超过final7 GiB。此计算没有授权回头增加轮次或重测。

实际 recovery-repair1 已停止：exit_code=-15、CAPACITY_OR_TIME_ENVELOPE、elapsed46.8166秒、source_unchanged=true、terminal_budget_ok=false。原累计256 MiB门禁真实生效；1秒观测加终止期间已超调至277.43 MiB。输出只有9个点，不能当作全部用例通过，也不应从点数猜具体用例身份。

执行建议：仅round3显式512 MiB，round1/2仍256 MiB；起跑检查 tmp_free >= final7 GiB + max(0,512MiB-current_round3_allocated)，持续与终态继续保留final7 GiB，累计所有attempt不能每次重置512 MiB。维持时间600秒、证据16 MiB、最终记录64 KiB、workspace1.25 GiB门槛以及现有失败保留和进程组终止。不得借参数普遍提高任意轮预算。

下一次先根据终态日志/JUnit/现场确定尚未完成的case，精确选择新attempt；若不能确定，则标记UNKNOWN并安排必要重测，不能拼装冒称单次完整通过。当前剩余约234.57 MiB只能容纳约4个48 MiB现场并留少量余量，artifact病例真实占用未知；故512 MiB是容量可行的上限方案，不是所有剩余case必然完成的承诺。再次触上限保留并停止，不自动再提预算。最终冻结候选仍须完整全集单独运行，任何定向分段不能替代它。

本次仅写此意见；没有修改runner、启动测试或删除文件。

记录取样时间：2026-10-17T07:33:12.128529+00:00
record SHA256：`e7eda83a2fa0de4263eee04b0038a8f7d8d06270469c470135b0db12cf61bebc`
