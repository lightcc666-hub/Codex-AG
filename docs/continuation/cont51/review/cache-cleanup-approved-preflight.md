# 五根缓存专项批准后独立执行前复核

授权由主代理转达：2026-10-17 07:08:47 UTC，Sentinel_3cbceee9bab4819186b67cf456846361，范围仅cache-cleanup-bounded-plan.json五根。只读原件，未删除或测试；本报告不是执行回执。

当前状态：五根候选独立预检通过。路径、allocated、链接、现用依赖、可见进程及全部常规文件内容摘要与proposal一致；此结论限候选状态，不代替清理器实现审查和锁内最终复核。

| 根（绝对路径） | dev/ino | 独占allocated B |
|---|---|---:|
| /workspace/cont41-clean-install-_u3u0bcq/corepack_home/v1/pnpm | 27/1194556 | 100892672 |
| /workspace/cont41-clean-install-q4u100mt/corepack-cache/v1/pnpm | 27/1186865 | 100896768 |
| /workspace/cont41-clean-install-q4u100mt/xdg-cache/pip/http-v2 | 27/1187843 | 70279168 |
| /workspace/c44-install-3/cont44-fresh-bo1ow0ai/cache/pip/http-v2 | 27/1744633 | 70279168 |
| /workspace/.pnpm-cache/pnpm/v11 | 27/1054393 | 91774976 |

各根及全部祖先无软链接；各根mode16832、uid/gid1000/1000。独立lstat/devino去重合计434122752B，与proposal一致；无软链接、特殊文件、外部硬链接。proposal未记录旧dev/ino，故上述是本次执行前身份钉住，不冒称历史身份比对通过。

现用.venv及apps/web/node_modules全软链接扫描无指向五根；PATH pnpm wrapper位于/opt/codex/runtimes/codex-primary-runtime/dependencies/bin/fallback/pnpm，调用同运行时node/node_modules/pnpm，非候选Corepack。package.json、pnpm-lock.yaml、requirements.lock SHA与前一独审一致。

可读/proc cwd/exe/root/fd没有五根引用。不可读的原后台PID1/2/3/119/169/443仍分别tail/cloud-agent-log/caas-prefix-tra/dockerd/containerd/codex；本调用短命包装1223/1225为codex-linux-san/bwrap。已批准的后台不可见风险继续明确保留，不称全系统零引用；无新可见业务进程引用。执行前应暂停其他终端/安装操作并在共享锁内复核，遇未知新增进程或漂移停止。

清理器须固定精确五路径，锁内比对当前identity/内容/保护集，安全dirfd且不跟随祖先软链接，执行后核保护集与真实df。旧授权不可复用，成功或部分执行必须逐项收据且已消费范围不得重跑。本报告没有审查尚未提供的清理器实现。

内容复算于2026-10-17T07:10:42.483776+00:00完成。原算法为scandir原顺序入stack、LIFO取出，常规文件更新相对路径+NUL+内容SHA256+换行；本次独立实现全文件读回，五根全部匹配：

- /workspace/cont41-clean-install-_u3u0bcq/corepack_home/v1/pnpm：`5e1a1353beb5000c86cceb7f9cb2b567f2521c9f5e10bf7c5e47481afacd07bc`
- /workspace/cont41-clean-install-q4u100mt/corepack-cache/v1/pnpm：`5e1a1353beb5000c86cceb7f9cb2b567f2521c9f5e10bf7c5e47481afacd07bc`
- /workspace/cont41-clean-install-q4u100mt/xdg-cache/pip/http-v2：`32582f13c9185abb8a6233828d6f1c8da37fe6309d02467b2dcf5cb18d1fd7f5`
- /workspace/c44-install-3/cont44-fresh-bo1ow0ai/cache/pip/http-v2：`6644a5b4eaa2db20d82038c80cb9df29ef82b17c11f124e03ac89c2d7130eaa9`
- /workspace/.pnpm-cache/pnpm/v11：`fba85cb8c338c09a08acbf05a6d54efaffab1a128c696ea430232deee07daaa6`

## 清理器实现复核（首读，等待两项补强）

remove_exact已改为从根目录逐祖先O_DIRECTORY|O_NOFOLLOW打开dirfd，枚举与预检精确成员相等后操作，逐项dev/ino/mode核对；执行-start存在即拒绝重入，部分失败亦不得复用授权。review在执行前hash绑定，保护集前后对比，均较前版闭合。尚需显式拒绝Python优化模式避免assert失效，以及对新不可读进程设置已批准后台/本调用祖先白名单而非无限接受。已通知主代理；本段不授予当前实现执行通过。

## 最终实现静审：通过（有界执行条件）

时间：2026-10-17T07:11:56.358967+00:00。已读回最终脚本SHA256 `9b4efcd6f1789b411770675646de686bfe1d0b3707c1465cc0d44c44547f5da6`。两项待补已闭合：main显式拒绝优化模式；不可读进程仅接受原六PID及对应comm、本调用真实祖先链的限定包装，新增未知盲区停止；另已固定五项数量与授权ID。先前“等待两项补强”段为历史审查，不再是当前阻塞。

本精确脚本可在无其他写入/安装/测试的窗口完成一次preflight，再由主代理核对其终态并执行一次已授权清理。条件是五根目标完整内容/身份与预检相等、全workspace非目标保护集摘要相等、review hash未变、无新增引用/未知盲区；任何失败停止，不放宽或自动重试。锁为本次操作锁，不等于其他工具自动参与，主代理必须维持静止窗口。execution-start先于删除排他写入，已有记录拒绝再执行，部分失败授权同样耗尽。执行后的PASS必须依赖保护集不变及真实df，不能仅用预估回收量启动测试。

此静审通过不宣称已经执行删除、完成回收或归档异地保全。本人只读脚本并追加本报告，没有执行清理器。

## Z终态排除补丁复审：通过

独立读取/proc/1234/stat与/proc/1235/stat均为Z，comm分别codex/python。补丁仅在refs读取stat、跳过Z终态或已退出进程，其余未知盲区拒绝策略不变；stat权限异常未被吞掉。移除此唯一新增片段后源码SHA精确恢复上一已审9b4efcd6...，确认无附带改动。Z是已退出待回收进程，不持有运行中的文件句柄，因此此修正没有扩大活动进程豁免。

最新通过脚本SHA256：`75a9e46245787591592a416742c011b82215650bb2af0f2770c941bcdf2a6907`，替代上一版签名；其他执行条件不变。未执行预检、删除或测试。
