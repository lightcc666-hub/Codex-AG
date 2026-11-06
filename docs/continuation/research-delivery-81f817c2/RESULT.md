# 精确Linux研究候选与新目录验收

被验收源码固定为81f817c2b43c6d344f56d007e21fe104ef2ec3a0。新detached worktree：/workspace/research-candidate-81f817c2；记录与新合成运行目录：/workspace/cont54-runs/research-delivery-81f817c2。交付证据在独立continuation/research-delivery-81f817c2分支提交；不能把证据提交当作本轮已测源码。冻结84314530未动，无push/upload，无项目备份或归档；未接旧运行数据。新源码checkout约6.3GiB，主要包含仓库已有历史材料；未额外复制成打包目录。独立venv约252MiB、node_modules约121MiB、全新合成runtime约2.3MiB。默认var未初始化，前轮可能初始化记录保留。

## 安装和版本证据

Python3.12.14，新venv从https://pypi.org/simple按requirements.lock安装全部29项；pip check通过。Node24.19.0，Corepack使用精确pnpm11.19.0，https://registry.npmjs.org，--frozen-lockfile；未安装浏览器。前端npm run build包含tsc与Vite，成功。构建后git status干净，三份已跟踪dist与本次重新生成字节一致；清单仍按本次实际文件记录摘要，不只以“已跟踪”当同源证据。

安装失败证据保留在上述运行目录：pip.log记录首次在checkout未完成时requirements.lock尚不可见；pip-retry.log成功。pnpm-install.log记录Corepack默认缓存不可用；pnpm-retry.log记录默认pnpm store不可用；pnpm-final.log成功。修复仅将COREPACK_HOME、XDG_CACHE_HOME和--store-dir定向到本轮可写隔离目录，未改HOME、全局配置、安全或网络设置。依赖锁未更改。没有重建或清理原环境。

## 实际使用与错误路径

新环境offline-research --example成功生成80会话、54模拟成交报告；保持0前向日、实盘false，无账户。demo-summary.json为脱敏结果，完整报告仅保留运行目录。后端17项通过、前端73项通过；覆盖不确认、原件损坏/缺许可、输出已存在、示例与自定义输入冲突。没有执行整套长后端或浏览器。

新runtime执行manage start→diagnose→合成数据→实验→独立worker回测→报告查询→stop→start→diagnose→同报告读回→stop。实际worker身份与管理记录一致，SUCCEEDED，80净值点；第一次停止后PID身份不再运行且端口释放；重启后报告SHA256及任务列表完全一致；最终进程记录移除。重复start拒绝，匿名/jobs返回401/403。所有本轮服务已停止。脚本捕获并丢弃start的合成登录令牌，不把令牌写入证据；runtime中的生成凭据不在交付清单。

## 可交付清单与敏感信息

delivery-manifest.json：297个文件、4,908,625字节，精确提交与逐文件SHA256。包含运行源码、必要配置/锁、合成示例、精选用户说明及本次重建dist；排除根/嵌套tests、浏览器工具、历史证据、缓存、数据库、凭据与旧发行清单。排除明细22,162项仅留运行目录excluded-files.json，避免重复记录庞大历史路径。inventory.py可重算。

高置信度私钥/AWS/GitHub令牌模式及禁止路径扫描无命中，独立/root/review_action_pit只读审查未发现实际凭据/供应商文件；扫描不是无泄露证明。仅合成许可文字与来源声明，不能当真实行情授权。

完整新checkout已验收，**尚未生成/安装仅含297文件的精简副本**，不把完整树验收冒充精简分发验收。当前仅准备清单，未创建归档，也未外发。README部分历史证据链接不在精简清单中；公开发行前需收敛文档链接及依赖再分发声明。根目录无LICENSE/COPYING/NOTICE，不能擅自添加许可或宣称开源授权；私有交付也不自动免除第三方许可核对。

Windows原生安装/持久化/ACL/监督恢复未验，门禁关闭；真实行情、影子、实盘关闭。原线程未推送改动未包含；本候选不替代原成果。下一步是按该清单完善精简交付闭包和许可说明，再做精简目录使用验收；外发仍等待已有确认。
