# P018 最终独立条款裁决

裁决：允许 `blocked → implemented`，严格限定原PRD144–149允许的“明确标注的替代试验环境”安装小试。它不是Windows验收，不是S1全阶段完成，也不是实际市场收益、券商SDK或自足模型训练复现证明。

## 实际证据

`evidence/round-4/clean-install-isolated-dirs.json` wrapper实际exit0、25.798秒。子目录 `clean-install-isolated-dirs/result.json` PASS，337源码全部与冻结清单一致，SHA `8ef079ff48bb9befaf56195892267bf15985ed2446590ffca424d513a227f707`。独立读回337文件及四阶段日志/资源摘要，均一致。安装前无venv/node_modules；安装后venv不继承系统site-packages。隔离目录 `/workspace/cont41-clean-install-_u3u0bcq/checkout` 保留。

| 必需证据 | 实际结果 |
|---|---|
| 替代环境/必要配置 | Linux6.18.44 x86_64、Python3.12.14、Node24.19.0；AMD EPYC9V74，5可见CPU、cgroup4CPU，主机内存18,882,699,264字节/可用16,245,436,416字节，cgroup16GiB，安装前可用磁盘29,782,855,680字节 |
| 官方仓库安装入口/锁 | 未改scripts/install.sh、requirements.lock和pnpm-lock；新目录Python依赖实际安装，前端73包downloaded/reused0并真实build |
| 安装命令与耗时 | bash scripts/install.sh，exit0，23.375秒；Linux wait4最大RSS590,048KiB，50ms采样树RSS最大615,391,232字节 |
| 关键导入 | fastapi/numpy/pyarrow/pydantic/sqlite3及项目评价/比较模块；exit0，0.352秒；独立venv prefix已断言 |
| 微型计算/保存 | 三会话.1、−.1、0，预登记年度会话数3；年化收益−.01、样本波动.1、零跟踪误差IR未知；写JSON及SHA；exit0，0.130秒 |
| 独立进程重读 | 新Python进程验证文件SHA及手算值，exit0，0.065秒；结果原文件已复制入证据 |
| 源不变 | 源/锁/config安装前后字节一致；dist为构建产物，明确单列前后而不误称未变 |
| 失败与修正 | 首次Corepack默认home缓存路径ENOENT，第二次pnpm默认home数据路径ENOENT；前两次wrapper/log及原probe字节完整保留；第三次仅对子进程显式配置新scratch下缓存/数据目录成功，无扩权、无改HOME/锁/依赖版本 |

`preinstall.json`运行版本命令在根目录执行，因根无packageManager，所报pnpm12.11.2不是前端实际使用版本。安装脚本进入apps/web后遵守原package.json的 `pnpm@11.19.0`；`runtime-version-clarification.json`独立只读命令在隔离apps/web确认11.19.0，退出0。此差异明确保留，不覆盖原记录。

## 边界及复现条件

成功路径使用可写隔离COREPACK_HOME/XDG_CACHE_HOME/XDG_DATA_HOME/XDG_CONFIG_HOME/XDG_STATE_HOME/PNPM_HOME/npm缓存及store目录；实际路径逐项记录。未经此配置，当前替代环境默认home路径安装失败。缓存政策公开、实际日志可核，不声称断网/完全无缓存安装。Linux wait4最大RSS是OS计量的最大子进程RSS，不是树同时总峰值；50ms树RSS是观察最大值且共享页可能重复，不能称严格总峰值。共享cgroup峰值只作环境上下文。没有采购或新增凭据。

本小试在根VERSION/RELEASE/README/Plan最终元数据更新前复制；证明的是冻结337源码与锁及微试当时根文件，**不声称根元数据与最终候选逐字节相同**。最终新包、完整后端及浏览器门禁须验证最终候选元数据。Windows/真实用户机器尚未验证，其他相关需求不能随P018自动升级。整个CONT41最终工程验收仍等待root安排的唯一完整回归和其他最终门禁。
