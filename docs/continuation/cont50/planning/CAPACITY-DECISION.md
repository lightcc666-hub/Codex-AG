# CONT50 容量专项方案（仅待批准，未删除）

当前可调用工具没有本工程环境volume/resize扩容操作；wait_for_environment只等待启动，Sites环境变量/部署不是本机扩容。未调用宿主mount、resize、采购或增权。无法据此断言平台后台永远不能扩容；管理员提供保留现环境的额外容量仍为无删除首选。

## 两个挂载必须同时解决

|挂载|当前可用B|方案后估计B|整包规划门B|超出规划B|
|---|---:|---:|---:|---:|
|/workspace|551378944|1372172288|1342177280|29995008|
|/tmp|3219103744|8279040000|7247757312|1031282688|

规划仍8GiB，包含每挂载512MiB保留空间。tmp仅删下述成功现场可释放5,059,936,256B，但workspace仍短790,798,336B；仅批准tmp项不足以开全集。两项组合都获专项授权且执行后两个df门均满足，才可按计划继续最终验收；当前没有删除授权。数字为当前inode独占allocated估计，overlay/open-files可能影响实际回收，不能当已释放。

## A：只评估一个成功运行原始副本

- 唯一目录：`/tmp/c49-final-secondary/candidate-1-backend`，130733成员，unique allocated 5,059,936,256B；regular外部硬链接0。
- 必须保留：`/workspace/cont49-runtime-retention/candidate1-backend/`全部内容，尤其runtime.tar.zst、source-manifest.jsonl、verification.json与recovery-sample；tmp staging同样不在清理范围。
- 归档35,326,436B，SHA256 `b87b03bca8fc04bb4df4db6b3e0a6121f7068415e22650affff9d24e4d5fcee2`。
- 07:56 UTC新一轮只读核验：全部当前源内容/hash/元数据与清单一致，全tar流内容/成员/元数据/69硬链接一致，8个已实际恢复的样本再次核对bytes及元数据；没有新增或独有源文件。既有样本总3,043,328B；本次不重复解包。
- 文件证据保留等价有完整流核验支持；不等于完整应用可原样重启。未打开数据库做WAL联合恢复、未重建完整运行。inode/ctime不是tar可恢复的原身份。
- 可见进程cwd/open files/maps未见引用；6个宿主管理进程不可检视，590僵尸另列，不能证明所有命名空间无引用。执行前需重查文件身份、归档hash及引用，出现活动引用即停止。
- workspace和tmp仍同环境，不是异地备份；环境重置/丢失可能同时丢失。源码在私有GitHub不等于运行数据库已异地保存。未获可用异地通道，不能宣称已有第二异地副本。

## B：workspace仅五个纯依赖/缓存子目录

|精确路径|独占allocated B|用途/重建|
|---|---:|---|
|`/workspace/cont41-clean-install-dsgc3e5l/checkout/.venv/lib/python3.12/site-packages`|263467008|旧Python依赖；保留checkout/锁后用Python3.12.14建venv并按requirements.lock安装|
|`/workspace/cont41-clean-install-q4u100mt/checkout/.venv/lib/python3.12/site-packages`|263471104|旧Python依赖；保留checkout/锁后用Python3.12.14建venv并按requirements.lock安装|
|`/workspace/cont41-clean-install-_u3u0bcq/xdg_cache_home`|162123776|旧pip/pnpm/corepack缓存；由保留锁和pnpm@11.19.0重新下载/安装生成|
|`/workspace/c44-install-3/cont44-fresh-bo1ow0ai/cache/xdg/pnpm`|91828224|旧pip/pnpm/corepack缓存；由保留锁和pnpm@11.19.0重新下载/安装生成|
|`/workspace/c44-install-3/cont44-fresh-bo1ow0ai/cache/corepack`|39903232|旧pip/pnpm/corepack缓存；由保留锁和pnpm@11.19.0重新下载/安装生成|

合计820,793,344B；root再次扫描五目录确认普通文件无外部硬链接、无特殊文件及.log/.db/.sqlite/.sqlite3后缀，目录元数据摘要保存在capacity-proposal.json。两旧venv的requirements.lock SHA256均为 `c5329987b6daca63c62899f00ca7c8f29f31f6fc2cfaef7311e5d3df6b877bd3`，pyvenv.cfg均Python3.12.14；锁/源码/安装日志/现场数据库均在此精确范围外。
现有活动checkout的.venv与node_modules完全保留。旧site-packages移除后该两个旧环境不能直接运行；这是可按锁重建的依赖功能，不保证历史安装环境逐字恢复。重建需要时间、可用发行包和网络，未来离线或上游不可用可能失败；本方案不自动重装、联网付费或引入凭据。
不纳入c44 cache父目录，因为内含独有npm日志和pnpm索引数据库；不纳入node_modules，约122MB外部硬链接导致单删无法按du全额回收。不纳入任何失败现场、唯一归档、未提交源码或日志。缓存索引/授权范围不再自动扩大。

## 最小决策与执行门

请用户仅对 A 的一个精确目录和 B 的五个精确子目录作新的专项批准，或选择无删除扩容。批准A不授权B；任何额外路径都不在范围。当前只完成只读核验与方案，没有执行删除。
实际执行前仍应固定获批路径/元数据、保护集hash和同一协调锁，保持服务/测试停止；不允许symlink跳出或跟随链接。执行后读回各挂载df和保护集，若任一预算门不满足，停止且不自动追加清理。
低占用设计已继续，DATA-PAGE-CONTRACT-DRAFT.md记录内部模型、游标/发布恢复与PIT不变量及5项独审冻结门。它仍是待实现设计；没有启动测试、没有改变真实行情UNKNOWN或实盘关闭。

归属补查：dependency-provenance.json实核两个site-packages各30份RECORD、2957个带hash文件全部一致，1576个无hash派生pyc各有保留源，未归属文件0；pip缓存88对HTTP body/CacheControl metadata和1份selfcheck，pnpm两处各128份JSONL皆标准registry/锁验证缓存，corepack确认pnpm11.19.0及安装记录。RECORD和缓存格式仅证明本地工具归属，不是上游真伪或绝无秘密证明。原c44 xdg父目录因包含dconf/user与fontconfig明确移出审批范围，只保留pnpm子目录；这两处配置/字体缓存不删除。
