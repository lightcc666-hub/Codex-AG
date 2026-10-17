# 八组精确预算与 r3 有限配置

只读核量全部八组后调整内部配额；成员份额及总256 MiB不变，双512 MiB reserve不变。r2保留，round1-attempt2成功输出/收据不改不重跑。secondary r2本次在输出目录创建前拒绝，尚未创建两secondary目标。

|组|成员总MiB|精确manifest B|精确aux预估 B|新manifest上限MiB|新aux上限MiB|archive上限MiB|
|---|---:|---:|---:|---:|---:|---:|
|secondary|124|50319048|64717390|49|64|59|
|primary|48|1941625|10048511|7|12|35|
|round1|8|45281|3279006|1|5|1,269,760 B（旧失败占用已扣）|
|round2|12|658494|3944293|1|5|6|
|round3|28|4817896|8413695|5|9|18|
|exports|16|154133|3337160|2|6|9|
|package|16|101927|3303515|2|6|9|
|bootstrap|4|2473|1611904|1|2|1.75|

aux预估含样本、两个64KiB收据槽、该组原始record+r2 freeze、全局身份文件与7个64KiB明细预留。非bootstrap目录预留1MiB，bootstrap256KiB。实际执行仍重新测量、要求aux/成员allocated/总allocated同时守门，不能因当前测量通过跳过检查。

授权无落盘流式压缩计量（未产生新归档）：secondary完整tar→zstd→wc为35,630,770 B，17.62秒，exit0，低于59MiB；round3只排除下述唯一socket后为6,602,867 B，1.65秒，exit0，低于18MiB。两组均设120秒限时；未解包、未写源，未启动测试。其余六组压缩未重新测量；实际归档仍有硬上限，不能声称未来必然全部成功。

唯一socket：/tmp/cont51-round3/browser-preflight/temp/org.chromium.Chromium.phGwgb/SingletonSocket。类型Unix socket，mode0700、UID/GID1000、size0、dev33/ino31814；完整纳秒mtime/ctime等在round3-socket-readonly-observation.json。当前/proc/net/unix无该路径，可见进程引用为空；宿主/祖先权限盲点仍存在，因此不是全系统无引用证明。

root明确批准该唯一精确路径例外：manifest保留type=s与完整lstat，固定身份匹配并首尾核验；tar成员集合严格等于完整manifest减显式excluded_nonarchivable_entries，不允许忽略任何其他特殊文件。原socket不删除、不打开、不连接；IPC缓冲/会话状态不捕获，不承诺socket恢复。receipt明确归档可归档文件字节与全部目录项元数据；全运行重启仍未验证。

r3兼容旧peer严格限制：只允许round1-attempt2成功收据SHA256=9e72e03c24956a4dc089f3991088c4de4bbfad2be237e43881748f077f37c6c5及已执行r2 helper SHA256=0e8ee712eb581a403ef8461b8f05b82368cdbe7799145e6547c2f00c768fca11。该成功peer保留r2原始标识；仅全局身份中的helper字段允许对应版本不同，其余字段完全相等，并重新核所有archive/manifest/6sidecar/复制文件hash与预算。没有迁移、补写或覆盖旧收据。

旧round1失败展开输出也仍精确保护并计入原8MiB，不能用成功新attempt掩盖原失败。当前所有改动仅planning新r3与小测量证据，不改冻结源码/5harness；等待backend非作者审查，未执行r3归档。

r3 SHA256：`7b213f95e9efcd13b31520965551243c40ca7024ed1f07c92b264e15a31743fe`

最终非作者独审通过：cont50_contract已读全部8组测量和两份压缩流量证据，并实核r2成功receipt双份字节/hash及helper身份；socket唯一例外和IPC边界通过静审。最终r3 SHA256：`7b213f95e9efcd13b31520965551243c40ca7024ed1f07c92b264e15a31743fe`。未执行r3归档，停止编辑。

测量辅助副产物说明：只读调用旧helper元数据函数时Python生成planning/__pycache__/preserve-runtime-candidate1-r2.cpython-312.pyc（106,516 B）。该文件在planning目录，不在任何原始运行根或归档输出中，未改运行数据；已保留不删除。后续静态工具使用python -B避免再生成。
