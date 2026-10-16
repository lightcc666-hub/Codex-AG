# CONT49 独立验收（有限工程包 PASS）

状态：本轮 LOCAL_SIM 有限工程包 PASS。工程门禁与 workspace 现场持久保全均已实际完成并独立读回。私有远端同步尚未验收；不代表全部 S1 / PRD 完成。

冻结 445 个源码文件，SHA256 `c6130fbdf3d3334c69b638c7758e2ea192d94198d0192e52fbb391dbe69d3dc6`。本次独立重算全部源码及根 metadata/依赖锁哈希一致；package coordinator 中 3132 项历史证据再次重算全部匹配。原 RELEASE-v48 原件逐字保留，现行字段更新未删除历史键；旧 monthly v1 限制保留，新 period scope 单独陈述。

## 已实证门禁

- 单次最终完整后端：2896 passed，JUnit 0 failures / errors / skipped，2 warnings；pytest 1246.40 秒。非定向结果拼接。
- 前端 44 passed；构建 exit 0；最终发布脚本名单预检 4 passed。
- 完整浏览器：44 个不同脚本、45 个 summary，实际生命周期停止 exit 0。停止后诊断的缺失进程结果不是测试失败，不声称所有子命令都 exit 0。
- 隔离包修复 1：20 个完整用例、269 payload，07:38:41 UTC 完成，coordinator exit 0，source / payload / history / helper 均未变。包 SHA256 `11ab317cb18bb5a997967864696ff3cbf193849e02816848508ca672591a0355`。

包首轮 RESOURCE_OR_ENVIRONMENT_DIFFERENCE 原始失败完整保留。修复仅通过当前认证 API 实际生成 15 个研究输入，追加本次完整浏览器的 5 个下载；独立核验 20 个唯一用例、所有历史与输入文件哈希、单独锚。未改写输入 identity，未削弱产品守卫，也未改原 20 项 harness。包验证复用锁定 Python 环境，未安装新依赖、未启动 API/worker，不能作为独立全新安装或整包迁移恢复证明。

## 有限交付范围

LOCAL_SIM 内现金流、源事件独立重放、固定估值与政策版本、period 收益报告及完整历史核验的本轮工程包。政策真实登记时刻仍 UNKNOWN；不把纯计算结果或历史核验视为实盘/晋级批准。保留旧失败与修正来源，测试通过不代表策略效果。

234 总范围仍为 19 implemented / 185 partial / 26 unimplemented / 4 blocked；不宣称全部 S1 或完整 PRD 完成。Windows、真实行情及券商接口、真实前向观察仍未完成；实盘关闭。过去 v44 临时盘归档丢失的事实继续保留，清单不能替代可恢复归档。

## 历史待办与关闭记录

读取新 workspace verification.json 的真实 PASSED_PRESERVATION，独立核对归档、manifest 与恢复样本哈希/范围，再更新最终有限结论。当前仅静态批准 preserve-runtime-v2.py；不把 staging PASS 或归档计划当作持久保全完成。私有 GitHub 提交与远端读回由 root 后续提供。

归档追加事实：v2 在创建 staging/destination 前因保守 manifest 估计超 48 MiB 而失败，原日志保留；未形成持久保全 PASS。拟 v3 仅修正精确字节估计，原容量上限不变，尚待静态复核和真实执行。

## 最终保全关闭（2026-10-16 07:43 UTC）

v3 实际 exit 0，workspace verification.json 为 PASSED_PRESERVATION。独立读取并计算归档 SHA256 `b87b03bca8fc04bb4df4db6b3e0a6121f7068415e22650affff9d24e4d5fcee2`（35,326,436 字节）、manifest SHA256 `c4a21757257b851d6e8bb5f469a76c015c7ed9ae8a030198f8978bbaf13fe4d2`（45,922,961 字节）；实际解析 130,733 成员、102,261 普通路径、1,210 符号链接、69 硬链接组，与收据一致。8 个 workspace 恢复样本共 3,043,328 字节，其实际 SHA/大小/权限/uid/gid/mtime 与原 manifest 一致。执行 helper SHA 与当前 v3 相同，445 源码及根元数据再次全部匹配。

全 tar 流内容及源前后全量重哈希由已审 helper 的成功执行收据证明；独审未重复解压或重跑全源哈希。源目录仍存在、未删除。持久副本总计 84,361,973 字节，收据结束时 workspace 空闲 592,904,192 字节，保留 512 MiB 门槛。v2 前置失败仍保留，v3 未提高预算上限。

保全只是本地 workspace 副本，不是异地备份。样本恢复不是数据库/WAL 联合恢复、应用完整重启或全系统无写者证明；proc 640 项不可读的可见性限制如实保留。详细独立结果见 `runtime-preservation-final-readback.json`。此前“归档待完成”记录已由本节真实结果关闭。

因此本轮有限工程包验收通过，可进入 root 已授权的私有版本同步及远端读回；同步成功必须另有实际远端证据。

## 私有同步与读回（root，07:45 UTC）

验收提交78080947f81436a12fa3ac423326bd12725a6763已原子同步私有main与versions/v0.49.0-rc.1。再次ls-remote和显式refspec fetch读回，两分支均指向该提交；445源码和冻结metadata逐字重算与最终候选一致，详见remote-readback.json。上文“远端待同步”为当时状态，此记录补足交付事实；运行现场归档未上传GitHub。本次后续补交仅回读文档，不改产品源码、发布元数据或验收结论。
