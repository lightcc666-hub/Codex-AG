# candidate-2 双挂载运行现场保全计划

状态：PREPARED_NOT_EXECUTED / INDEPENDENT_REVIEW_REQUIRED。仅新增本方案与 `preserve-runtime-candidate2.py`；未归档、未启动或中断测试，未修改源码/元数据/冻结harness/历史证据，未删除。真实执行只由root在后端终态和全部测试/服务停止后进行。

## 绑定与完整范围

本轮读回协调收据仍为RUNNING，开始时间2026-10-16 12:22:42 UTC。不得此时归档活动库。

| 成员 | 实际原目录 | 新持久目录 | 新暂存目录 |
| --- | --- | --- | --- |
| secondary | /tmp/c50-candidate2-secondary/candidate-2-backend | /workspace/cont50-runtime-retention/candidate2-secondary | /tmp/cont50-runtime-retention-staging/candidate2-secondary |
| primary | /workspace/c50-candidate2-final/candidate-2-backend | /workspace/cont50-runtime-retention/candidate2-primary | /tmp/cont50-runtime-retention-staging/candidate2-primary |

原目录由candidate-2协调收据`temp`和`secondary_temp`核实。primary目前含py和tmp，不假定为空；最终逐项扫描必须覆盖它。两个成员都成功才可称“双挂载运行文件现场完整保全”；只归档secondary不能作此声明。pytest跨根链接保持原链接文本，不跟随；两个恢复根及原绝对位置关系应同时保留说明。

每个持久目录分别生成 `runtime.tar.zst`、`source-manifest.jsonl`、`verification.json`、原冻结/终态证据副本及恢复样本。原件、两个暂存目录、所有既有candidate-1/49档案一律保留。

固定源码：458文件，`4248105afc544a5206436634089ee594e9f03a906189c6d06d0191a1e4eefa29`。

- candidate-2 freeze文件SHA256：`b443c76325243850bc4ad188ceb1b75c4a20a1d8b6ac16107547b6fec4ca28bb`。
- 参考旧脚本SHA256：`4fd6d4ca56ac84dd351613342e47ab03d92602667a74178e34a11e8e5be809a5`。
- 新脚本SHA256：`80a9407d288810c200c783ca29d5a4abfb191f0f06a38c5c3ad59052a6aba1fb`（仅AST检查，无执行）。
- 尚无candidate-2档案hash：只能在实际生成、完整验证并持久复制后记录，不能提前填写。

## 精确预算

根复核发现旧保全helper单成员上限320MiB（压缩256MiB＋辅助64MiB），与全阶段规划的**两根保全合计256MiB**不同；该helper安全上界不能冒充已批准归档预算。本次纠正为两根固定分额、每挂载合计不超过268,435,456字节，不能借另一挂载闲置空间提高workspace支出：

| 成员 | 含目录分配的总份额 | 辅助上限（含清单/样本/收据） | 压缩硬上限 | 目录余量（已在总份额内） |
| --- | ---: | ---: | ---: | ---: |
| secondary | 234,881,024（224MiB） | 67,108,864（64MiB） | 166,723,584（159MiB） | 1,048,576 |
| primary | 33,554,432（32MiB） | 16,777,216（16MiB） | 15,728,640（15MiB） | 1,048,576 |
| 合计 | **268,435,456（256MiB）** | 83,886,080 | 182,452,224 | 2,097,152 |

secondary manifest<=48MiB，primary<=6MiB；两成员各样本<=8MiB，实际辅助总量另做严格检查，不能把各子上界相加后突破成员辅助份额。持久复制按实际文件分配块取整加目录余量验证；源不删，暂存副本同样分别受上述份额约束。

首次开始时两盘各自最低门是 `268,435,456 + 536,870,912 = 805,306,368字节（768MiB）`，其中512MiB reserve不变。第二成员在第一成员已持久PASS后只要求其自身剩余固定份额＋512MiB，不重复要求已经消费的那份空间。任一成员超过自己份额就保留partial并停止，不自动借额、调高预算或删除任何目录。

依据：实际candidate-1持久输出86,230,059字节，归档35,417,548字节，辅助约50,812,511字节，明显低于secondary新224MiB总份额与159MiB压缩上界。primary当前仅见py/tmp结构，不能因此假定最终为空；32MiB能否满足仍由终态metadata预检和实际输出判断。这些历史数值是可行性依据，不是对新数据压缩率的保证；若无法守住硬上限则准确报告失败，不降低保全完整性。

本轮只读df：workspace可用1,358,987,264字节、tmp可用7,388,614,656字节，但后端仍增长，执行前必须重测。root估计终态tmp约2GiB不作为事实值。保全不启动新全集，后续正式测试仍保持原workspace1.25GiB/tmp6.75GiB验收门；本次未提高全阶段归档256MiB预算、未从浏览器/包预算挪用空间。

## 停机、核验与失败保留

1. root确认既有后端进程已终态，协调收据为PASS或FAIL、finished_at存在、exit_code为整数，两个root与固定freeze匹配。失败测试也允许保全，但不改写为测试PASS。
2. 同一个 `/workspace/c48-verify.lock` 互斥；可见pytest/API/worker/浏览器验证进程存在即拒绝。对两个源根都检查cwd/fd/maps引用，留存不可见PID/权限限制。`--quiescent-ack`是root对已停止写入的确认，不是绕过进程检查；当前不可见宿主进程不能被报告为“全系统已证明无引用”。
3. 不跟随源symlink；成员inode/大小/权限/uid/gid/mtime/链接和每个普通文件SHA纳入清单；外部普通硬链接拒绝，要求独立方案。
4. tmp压缩流完整验证所有成员及内容/元数据，重复源hash扫描；真正写workspace前核分配预算；复制后全部hash/元数据、源不变性和进程引用再核对，fsync持久副本并最终写PASS收据。
5. secondary仍要求恰8个独立普通文件恢复样本。primary若普通文件少于8，要求恢复所有普通文件（每个<=2MiB、总<=8MiB），不够可恢复条件就失败；只有最终无普通文件时，明确记录 `NO_REGULAR_FILES_FULL_STREAM_ONLY`，不能虚报8个样本。完整目录/符号链接结构仍由全流逐项验证。
6. 任一成员失败就保留所有partial与原件，双根整体仍未完成；不以另一个成员成功掩盖。

## root在独审后可用的命令（当前未执行）

默认无`--execute`只输出PLAN。真正执行须串行运行两条：

```bash
.venv/bin/python docs/continuation/cont50/planning/preserve-runtime-candidate2.py --member secondary --expected-source-sha256 4248105afc544a5206436634089ee594e9f03a906189c6d06d0191a1e4eefa29 --expected-source-files 458 --execute --quiescent-ack
.venv/bin/python docs/continuation/cont50/planning/preserve-runtime-candidate2.py --member primary --expected-source-sha256 4248105afc544a5206436634089ee594e9f03a906189c6d06d0191a1e4eefa29 --expected-source-files 458 --execute --quiescent-ack
```

独审重点：两个root绑定与同锁防并发、两根合计256MiB最坏预算、primary不足8样本的准确声明、原硬链接拒绝、所有旧档案不触碰、终态run及freeze身份、两份持久PASS后才算完成。归档只证明文件证据保全，未打开数据库/重放WAL/恢复服务，不证明完整运行重启。workspace与tmp属于同一执行环境，不是异地备份，环境丢失可使全部同机副本消失。

最终独审脚本 SHA256（12:33 UTC）：`8d8a3af8050d9823c3097fb71bd4ae8fd32b3a1d64ec669c7d9cdf09a8d60244`。此前脚本摘要为修订历史；执行以独审记录和此最终摘要为准，当前尚未执行归档。
