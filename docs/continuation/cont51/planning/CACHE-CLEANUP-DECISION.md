# CONT51 一次性缓存清理候选（待用户专项批准）

仅方案，未删除、安装、重启测试或开发。旧清理授权全部耗尽，本方案不继承旧授权。

## 精确边界

|候选绝对路径|独占分配字节|
|---|---:|
|`/workspace/cont41-clean-install-_u3u0bcq/corepack_home/v1/pnpm`|100,892,672|
|`/workspace/cont41-clean-install-q4u100mt/corepack-cache/v1/pnpm`|100,896,768|
|`/workspace/cont41-clean-install-q4u100mt/xdg-cache/pip/http-v2`|70,279,168|
|`/workspace/c44-install-3/cont44-fresh-bo1ow0ai/cache/pip/http-v2`|70,279,168|
|`/workspace/.pnpm-cache/pnpm/v11`|91,774,976|

合计434,122,752B（414.01MiB）。逐根lstat、设备/inode计数，未跟随目录链接；五根均没有外部硬链接、符号链接或特殊文件。原pnpm store表面125,177,856B但独占仅2,945,024B，已排除，绝不把共享块当可回收。

只限这五个根，不含父目录、checkout、requirements.lock、pnpm-lock.yaml、npm日志、pip/selfcheck、历史数据库、运行目录、存档或当前.venv/node_modules。完整目录内包文件包含第三方软件源码，是可重装分发内容，不是项目源码。若需执行，必须再次核验本清单和进程，出现变化即停。

## 重建依据与会丢失的内容

前两根为旧隔离安装Corepack缓存，各含pnpm11.19.0和12.11.2，两根内容摘要一致。重新取得这两个固定版本可恢复工具功能；旧checkout/apps/web/package.json保留packageManager pnpm@11.19.0及锁文件。当前pnpm位于/opt/codex/runtimes/codex-primary-runtime/dependencies/bin/fallback/pnpm，指向/opt中的已装工具，不引用这两根。无需为本轮验收重装这些旧缓存。

两根pip/http-v2仅HTTP下载缓存（各88对元数据/body）。分别保留原checkout/requirements.lock及c44 application/requirements.lock，SHA256均c5329987b6daca63c62899f00ca7c8f29f31f6fc2cfaef7311e5d3df6b877bd3。未来按锁版本从获准原索引重新安装即可重新建立缓存；本轮不下载、不更改索引。锁文件没有为所有下载提供原始HTTP缓存逐字节恢复保证，原缓存header/过期状态/时间信息将丢失，未来索引可用性未知。此方案不声称已验证网络重装或原运行现场等价恢复。

最后一根仅pnpm registry元数据JSONL（metadata与metadata-full），不含安装依赖或包store；重新解析允许的registry元数据会重建缓存，最新元数据可能不同，原HTTP/缓存状态不能逐字节重建。项目锁仍保留，sha256 6c96d958779b817f0bd226ebc41cf0478807729e3474ceb831db2011eb19eef2（旧cont41 checkout/apps/web/pnpm-lock.yaml）。未来安装可能重新访问网络，离线缓存命中能力减少；当前已安装依赖不删除。

五根无完整归档，本方案依据它们是可重建下载缓存/分发软件，不冒称有精确档案恢复。若用户要求连历史缓存字节都必须保留，则这五根也不可删除，容量阻塞保持。

## 进程引用与保留风险

可见cwd/exe/fd/maps中未发现候选路径引用。部分后台PID权限不足，无法给出全系统零引用证明：本轮见tail、cloud-agent-log、caas-prefix-tra、dockerd、containerd、codex。未扩权检查。授权后仍需执行前重查；本次没有运行项目测试/服务。块回收量按独占st_blocks计算，overlay底层可能有差异，只有实际删除后的df才是可用空间事实，不预先声称已回收。

## 完整工作包预算与一次性余量

06:31:55 workspace free1,109,950,464B；按独占块预计清理后1,544,073,216B。CONT51完整workspace预算含准备为1,360,003,072B，预计另余184,070,144B（约175.54MiB）；后续小文档导致几KiB变化，执行前重测。tmp free9,441,300,480B，完整预算含准备8,338,276,352B，另余1,103,024,128B。预算覆盖前三轮累计定向现场、一次最终同版全集/浏览器/隔离包、完整保全及512MiB底线；超出预算的缺陷重跑仍需重新核算，不承诺无限失败。

本候选集以完整预算之外再留至少128MiB余量为规划目标，避免仅释放刚好足额；这不是降低或改写原门槛。在上述五个已核验缓存中，最大的四根合计363,843,584B仍不足同时覆盖当前缺口和128MiB额外余量，所以选五根为这组安全候选中的最小数量。不会顺带清理第六根。若全部新归档在测试终态后写，640MiB运行停止线已由归档阶段预算覆盖；若提前归档另据阶段复核。

用户决策：是否专项批准仅清理表列五根？本消息及本文件均不是批准，批准前不执行任何删除。独立复核见../review/cache-cleanup-review.md。
