# CONT50 缓存容量选项独立只读复核

复核日期：2026-10-16 UTC；复核者：cleanup_review。只读扫描并新增本报告，未删除、下载、重建依赖或启动测试。既有六目录删除授权已耗尽。本报告不是删除授权。

## 结论

保留 pnpm store，不将其 du 的 125,173,760 B 当作可回收空间。唯一可提出的新候选是下述精确 pip HTTP 下载缓存目录，当前独占 allocated 合计 70,291,456 B（约 67.04 MiB）。这是删除前估算，尚未回收；必须等待归档完成后的实际缺口与下一候选完整验收预算，不能声称它已足够，也不能降低既定容量门槛。

候选仅为 `/workspace/c44-install-3/cont44-fresh-bo1ow0ai/cache/pip` 整个目录；不得扩展到其父目录、application、node_modules、venv、日志或任何失败现场、数据库、唯一归档。若最终缺口超过该估算，本单目录方案不足，不应先删再等待下一次清理。

## pip 缓存实际核验

- 根 dev/inode：27/1744632；含根共 533 项（532 后代）。按 dev/inode 去重后 `st_blocks*512` 总量 70,291,456 B。177 个常规文件均 nlink=1，无外部硬链接；余下为目录。没有符号链接或特殊文件。
- 只有 `http-v2` 与 `selfcheck`。88 个 HTTP metadata 与 88 个 `.body` 一一对应，metadata 全部为 `cc=4,` 前缀，并由本机 pip vendored msgpack 成功解析。全部响应 status=200。
- 88 个 body 中：29 个 ZIP 含 `.dist-info/WHEEL`；29 个以 `Metadata-Version:` 开头的包元数据；30 个 gzip body 成功解压解析为含 files 数组的 PyPI simple index JSON。另有 1 个成功解析的 selfcheck JSON，字段 key/last_check/pypi_version。没有发现业务数据库、源码、测试日志或运行现场文件。此分类不等同核验上游真实性或重新验证所有 wheel 安装。
- 路径各祖先均非 symlink，均 dev=27；当前 mountinfo 未发现目标内嵌套挂载。没有现用依赖与该目录共享文件 inode，因为每个常规文件 nlink=1。
- `/proc` 可读 cwd/exe/root/fd/maps 未发现直接指向该缓存的引用。平台 PID 1/2/3/118/172/440，以及当时运行的测试/执行包装 PID 80400/80402/80403/80404/80407/80408/86187 与本次工具包装的 cwd/maps 等有权限盲区，不能表述为全系统无引用。全集运行期间不实施清理；专项批准后仍需在互斥锁内重新核对任务终态、进程、路径身份、成员与容量。

重建依据：旧 application 的 `requirements.lock` 保留，SHA256 为 `c5329987b6daca63c62899f00ca7c8f29f31f6fc2cfaef7311e5d3df6b877bd3`。未来需要重建依赖时，可在另行预算足够的新隔离环境，使用该锁和原验收所锁定 Python/pip 版本执行正常安装并指定独立 pip cache；不在当前应用环境执行重装。HTTP 缓存也可由后续正常安装自然再下载。此次未确认旧环境 Python/pip 的精确版本，不能声称重建已经验证。该锁为版本固定列表，不保证上游未来可获取或 wheel 字节永久相同；删除会失去离线下载副本与历史 HTTP 缓存时间信息，可能增加后续网络下载。不会改动已安装依赖，但不能把功能可重建说成逐字节历史缓存可恢复。

## pnpm store 排除原因

精确路径 `/workspace/c44-install-3/cont44-fresh-bo1ow0ai/cache/pnpm-home/store`，根 dev/inode 27/1744639，allocated 125,173,760 B。6370 个 regular inode 存在外部硬链接，其 allocated 122,232,832 B；没有外链的文件与目录仅 2,940,928 B 上界。旧 `application/apps/web/node_modules` 有 6459 条文件路径与 store 共享 inode，现用 `/workspace/Codex-AG/apps/web/node_modules` 未找到共享 inode。故删除 store 不会释放标称 125 MB，也不值得为约 2.8 MiB 改动保留的旧安装缓存。

v11/files 的 6377 个内容文件均独立 SHA512 核对路径摘要成功（允许 -exec 后缀）；index.db 只读 immutable 打开，package_index 有 73 条记录，其二进制索引未逐条语义解码。projects 下一个符号链接指向旧 application/apps/web。旧 packageManager 为 pnpm@11.19.0；package.json SHA256 `8748c76256a8b79a9b72ddfb675a1d03bd74764a28af0f72cf1f62f15ce62dbc`；pnpm-lock.yaml SHA256 `6c96d958779b817f0bd226ebc41cf0478807729e3474ceb831db2011eb19eef2`。这些支持缓存归属判断，不支持125 MB独占回收主张。明确保留此 store。

## 最小决策条件

主协调者先计算当前全集终态、保全归档完成后的 workspace/tmp 空间与下一完整候选峰值。仅当“最终实际缺口 + 必要余量”不超过 pip 候选可释放量，才向用户请求仅该精确 pip 路径的专项删除批准。执行前复核 inode、完整成员分类、无新增独有内容、进程与保留集；执行后用实际 statvfs 回读预算，不将估算当已释放。当前没有新增批准，本报告不包含删除命令，也未寻找或触碰其他失败现场作为替代。

## 后续指派：旧安装依赖与 store 组合（仅候选调查）

主协调者随后允许只读评估旧 `application/apps/web/node_modules` 与上述 store 的组合，目的是在 pip 不足时取得有依据的备选；不改变当前保留或授权状态。

两精确根合并计数 13,860 条路径，按 inode 去重 allocated 为 **128,225,280 B（约 122.285 MiB）**。全部 regular inode 的 nlink 与两根内路径计数闭合，未发现组合以外硬链接；与现用 `/workspace/Codex-AG/apps/web/node_modules` 共享 regular inode 为零。不能将两目录各自 du 相加，重复计算同一内容块。组合再加上述 pip 的估算为 **198,516,736 B（约 189.32 MiB）**，仍不是已释放空间。

旧 node_modules 根 dev/inode=27/1897342；`.modules.yaml` 指向同一旧 store/v11，packageManager=pnpm@11.19.0、nodeLinker=isolated、virtualStoreDir=.pnpm、layoutVersion=5。顶层只有 .bin/.modules.yaml/.package-map.json/.pnpm/.pnpm-workspace-state-v1.json/.vite-temp，以及 @playwright/@types/@vitejs/lucide-react/react/react-dom/typescript/vite。组合共182符号链接，无特殊文件；旧 node_modules 内符号链接全部解析在其根内，未见嵌套挂载。可读进程引用未命中，权限盲区与前述同类；执行前必须再次复核，不能直接断言无人使用。

旧 package.json 与 pnpm-lock.yaml 的固定 hash 见上节，可用原工具版本在新隔离目录 `pnpm install --frozen-lockfile` 重建安装功能，需上游包仍可获取。**尚未执行重建，也未对每个 node_modules 文件证明它从未被修改或不是独有诊断产物**。因此本组合当前只完成硬链接闭合、安装归属和路径关系核实，未给出可直接删除结论。若确需选此组合，须先确认旧成功安装证据保留契约、检查 .vite-temp 等派生产物以及全部文件与缓存内容/锁定包归属，保留必要清单并专项批准两根。不得据此清理整个旧 application，亦不得影响其中源码、日志、数据库或当前依赖。

## 进一步完整文件归属核验与可决策方案

上节的“尚未逐文件核实”限制经过后续只读扫描得到以下补证，原调查状态保留而不覆盖：

- node_modules 共 6,506 条 regular 文件路径。6,465 条内容 SHA512 命中 store 的内容寻址 CAS（不仅 inode 匹配，6 个 esbuild 独立副本也内容匹配）；37 条生成 shell shim 的 cmd-shim-target 均存在且解析于该旧 node_modules 内；剩余4条恰为 `.modules.yaml`、`.package-map.json`、`.pnpm-workspace-state-v1.json`、`.pnpm/lock.yaml`。未分类 regular 文件为零。
- store 的 6,377 个 CAS 文件全部 SHA512 与目录/文件名匹配，无错配；73 条 SQLite package_index key 的包版本和 integrity 均与原 pnpm-lock.yaml 的 resolution 匹配。index二进制value未语义解码，不声称已将每个包的所有文件重新与上游 tarball 解包比对。
- package-map 中实际存在的73个安装包 package.json name/version 均位于原锁中；另外51个map条目在本机没有安装实体，本报告没有将它们算作已验证安装包。初次脚本遇到缺失平台包而退出，随后显式区分存在与缺失条目后完成扫描，没有启动安装或测试。
- `.pnpm/lock.yaml` 与保留在两候选目录之外的原 `apps/web/pnpm-lock.yaml` 逐字节相等。`.vite-temp` 当前为空，因此没有独有诊断文件需要迁出；若执行前出现任何文件，本结论失效，必须排除此子目录并重算或先单独保全，不能自动删除新内容。

可供用户专项批准的精确两目录为：

1. `/workspace/c44-install-3/cont44-fresh-bo1ow0ai/application/apps/web/node_modules`
2. `/workspace/c44-install-3/cont44-fresh-bo1ow0ai/cache/pnpm-home/store`

建议批准及执行条件：先在两目录之外新增小体积保全，保存上述41条非CAS安装文件、store/v11/index.db，以及目录/symlink元数据、所有常规文件SHA清单、旧package.json/lock与本报告；校验保全后再清理这两根，保全位置不可成为清理范围。这样安装元数据/历史shim不因“可生成”而丢失。CAS内容已核验为锁定安装内容，但清理后仍依赖上游重下，并不等于已实测离线完整恢复。保全大小须实测并从128,225,280 B回收估算扣除，不能把估算净额当实际释放。尚未创建此新增保全，故目前仍不能执行删除。

应保持不动：旧 application 的其余所有文件、pip候选（除非另外批准）、现用repo全部依赖、所有日志/源码/数据库/运行现场/归档。若最终实际缺口可被两根组合净收益覆盖，优先只批准此两根，不额外加入pip。待全集终态、共享锁内重核进程权限盲区与身份/完整清单、无新增文件、保全校验通过以及用户明确批准后，才具备执行条件。本次仍无删除授权且未执行任何清理。

## 已完成小保全与最新三目录待批准范围

主协调者随后明确授权新增保全。已实际写入 `/workspace/cont50-capacity-option-retention`，总 allocated **2,437,120 B**，小于16 MiB限制，写入前后workspace保留超过512 MiB。`receipt.json` 状态PASS；42条非CAS文件（41安装文件+index.db）全内容归档读回一致，13,860项目录/文件/symlink完整清单含dev/ino/nlink/mode/uid/gid/mtime/size/allocated及每常规文件SHA256/SHA512和分类；源随后逐项身份、nlink、size、mtime、SHA256复核未改变。额外保存原package.json、pnpm-lock.yaml及当时报告。

- `non-cas-install-evidence.tar.gz`：647,645 B；SHA256 `721be6213195313587e52b33945564b67cd10280466b72d71bfe35c7d7d38930`。
- `manifest.json.gz`：1,775,674 B；SHA256 `a0e18584cb37ef3d37f9d08b5100a99fdbea51301ae4ee27093f26b3c8bf27c3`。
- 原两根128,225,280 B减去新增保全占用，估算净收益125,788,160 B；如果预算基线已经是保全后的df，勿再次扣除此保全。

根据最新主协调者范围，用户仅需决策下列**三目录**专项清理，而非授权任意容量清理：

1. `/tmp/c50-final-secondary/candidate-1-backend`：成功候选后端展开现场，当前du allocated 5,292,412,928 B（此值仍需执行前独占inode核验）。完整workspace归档 `/workspace/cont50-runtime-retention/candidate1-backend/runtime.tar.zst` 实际重新SHA256核对为 `faf251791d8c146d0cac4b3eb1649a62273c0f3d9470ff301954fb5f684f7b67`，35,417,548 B。独立读回verification.json状态PASSED_PRESERVATION，绑定candidate-1冻结源码458文件与PASS终态，完整成员校验及8样本保全已有记录。此处没有再次大型解包。原件与归档的执行前一致性仍须复核。
2. `/workspace/c44-install-3/cont44-fresh-bo1ow0ai/application/apps/web/node_modules`。
3. `/workspace/c44-install-3/cont44-fresh-bo1ow0ai/cache/pnpm-home/store`。

两个workspace保全目录和全部日志/源码/当前deps均绝不删除；pip不在本次范围。runtime归档只证明文件证据保全，**未验证完整运行重启或SQLite主库/WAL联合恢复**；workspace与tmp均属单环境，不是异地备份，环境丢失可能同时丢失全部本地副本。依赖小保全不含CAS内容，需要网络按锁重建，未实际重建验证。

独立采样df（尚非主协调者定向验证后的最终预算）：workspace available 1,251,004,416 B，tmp available 2,500,689,920 B。仅按上述allocated估算，三根清理后workspace约1,379,229,696 B、tmp约7,793,102,848 B；两挂载不可相互抵算。workspace相对原1.25 GiB门（1,342,177,280 B）仅约37,052,416 B余量，须覆盖后续定向证据/冻结等新占用后再次计算，不能提前承诺预算通过。最终决策等主协调者最新df与完整峰值预算，未满足则不启动全集。目前**没有执行删除，也没有新增删除批准**。
