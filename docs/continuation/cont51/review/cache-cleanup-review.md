# CONT51 缓存清理候选独立审查

2026-10-17 UTC。仅只读检查，新增本报告；未删除、安装、启动测试或修改产品。结论：以下五根作为**等待用户专项批准**的有界候选合理，可覆盖现有完整预算并留约175.5MiB余量；不是已授权执行或已回收声明。

| 精确根 | 独占allocated B | 用途 |
|---|---:|---|
| /workspace/cont41-clean-install-_u3u0bcq/corepack_home/v1/pnpm | 100892672 | 旧隔离安装的pnpm工具分发缓存 |
| /workspace/cont41-clean-install-q4u100mt/corepack-cache/v1/pnpm | 100896768 | 旧隔离安装的pnpm工具分发缓存 |
| /workspace/cont41-clean-install-q4u100mt/xdg-cache/pip/http-v2 | 70279168 | pip HTTP下载缓存 |
| /workspace/c44-install-3/cont44-fresh-bo1ow0ai/cache/pip/http-v2 | 70279168 | pip HTTP下载缓存 |
| /workspace/.pnpm-cache/pnpm/v11 | 91774976 | npm registry响应元数据缓存 |

独立walk采用lstat/st_blocks，按dev/ino去重，不跟随软链接。五根均无符号链接或外部hardlink；两Corepack各1343文件，pip各176文件，registry127文件。合计434122752B。旧pnpm store有大量外部hardlink，125MB表观仅约2.9MB可独占回收，应保持排除。不得扩展到父目录、node_modules、源码、运行数据库、日志、失败现场或任何归档。

两Corepack均含11.19.0、12.11.2；当前PATH的pnpm为 `/opt/codex/runtimes/codex-primary-runtime/dependencies/bin/fallback/pnpm`，脚本实际调用同运行时node/node_modules/pnpm/bin/pnpm.mjs，包版本11.25.0，不引用旧Corepack路径。项目apps/web/package.json声明pnpm@11.19.0；不能以当前11.25.0可执行存在冒充已验证版本一致或锁定重建通过。

两pip目录各88份cc=4缓存元数据且每份都有.body；不是已安装site-packages。registry127文件全部为metadata/metadata-full下JSONL，不是CAS包文件或node_modules。移除后未来离线安装/registry元数据离线命中能力减少；在线可重新获取但依赖registry可用性，响应字节和时间戳不保证复原。

重建依据为保留项目packageManager与apps/web/pnpm-lock.yaml，必要时在独立新缓存根准备指定pnpm版本并按冻结锁安装；pip根据requirements.lock重新下载/安装到独立根。此处只描述路径，不执行命令。缓存不保证恢复历史可变registry响应的逐字节状态，若要保留这一历史内容则应先独立保全，不能称纯缓存删除后历史证据完全等价。旧Corepack分发可按各自版本重新获取，并核对既有完整性记录；不得借机升级当前依赖。

读取时锁文件SHA256：
- apps/web/package.json：8748c76256a8b79a9b72ddfb675a1d03bd74764a28af0f72cf1f62f15ce62dbc
- apps/web/pnpm-lock.yaml：6c96d958779b817f0bd226ebc41cf0478807729e3474ceb831db2011eb19eef2
- requirements.lock：c5329987b6daca63c62899f00ca7c8f29f31f6fc2cfaef7311e5d3df6b877bd3

进程检查：可读/proc cwd/exe/root/fd无五根引用。PID1/2/3/119/169/443相关引用不可读，comm分别tail、cloud-agent-log、caas-prefix-tra、dockerd、containerd、codex；另两个短命包装进程随后退出。没有把权限盲区当成零引用证明，也未扩权。专项执行前必须重新核进程、root identity、逐文件清单与hash、独占链接、保护集及容量；无法解释的活动引用或漂移应停止。全局metadata根可能被未来pnpm命令再使用，执行窗口须没有安装进程。

最后测得workspace可用1109946368B，加五根434122752B，预测1544069120B；减完整预算1360003072B后余184066048B（约175.5MiB）。该预算仍含准备17MiB、证据512MiB、归档256MiB、reserve512MiB，未降低门槛。仅前四根342347776B也超过当前缺口，但余量约87.9MiB；五根增加约87.5MiB可重建元数据余量，避免刚过门后再次卡住。预估回收仅在目录身份、链接关系和进程状态复核不变时成立，最终以删除后的真实df为准。tmp独立预算不变，不跨盘抵扣。本报告和其他小文档落盘会令free略变，执行前重测。

已读主代理cache-cleanup-proposal.json；大外链扫描记录自身已保留并占容量，不纳入删除候选。上述五根与主代理最终cache-cleanup-bounded-plan.json路径及合计一致。所有既往删除授权已耗尽，本方案需要新的精确专项授权；本轮只交付决策材料。
