# CONT52 新环境独立预检

审查身份：/root/preflight_review，2026-10-17。仅读取新环境仓库与现场；只新增本报告，没有安装、运行测试或修改产品，没有访问旧环境。

## 结论

**范围兼容；新环境容量可支持受约束工程包，但当前依赖和执行合同尚未闭合，产品实施启动门禁暂未通过。** 可继续锁定依赖安装与新合同/新runner准备；不能以旧容量缺口或正在安装日志宣称已全部就绪。该结论是本次观测时点，不阻止负责人完成后更新独立读回。

实际HEAD `d4ec721189138f2c3bec80bd12d766f1ac0d3fd3`；相对已发布 `e783d3bb5dc88d36f5c9adbcf6bfb19f443064b0` 仅新增11个CONT52规划文件，无产品变更。初始工作树已有负责人创建的 `docs/continuation/cont52/evidence/`，保留。已读AGENTS、相关PRD Q15/Q19/Q20/Q21/P059、Plan末段、PROJECT-DELIVERY-PLAN、ADR001、agents角色/工作流/任务schema及CONT52规划/独审；234矩阵及其快照口径19/185/26/4不变。

## 逐盘容量

首次实时free：workspace32,018,042,880 B；tmp9,438,969,856 B。安装进行中的后次free：workspace31,835,328,512 B；tmp9,418,084,352 B。两盘不可互相抵扣。已有源码、Git及归档占用已反映于free，不再重复扣除。

原完整预算workspace1,360,003,072 B、tmp8,606,711,808 B是旧已装好依赖环境的最低包络；后次tmp仅比它多811,372,544 B，不能当成新功能无上限预算。需额外计依赖、浏览器、增长、失败/重试保留与非空恢复，不可只对旧缺口做减法。

建议负责人在新合同采用workspace新现场根，并预留24 GiB完整包络：依赖/工具3 GiB、前三轮累计现场3 GiB、最终后端8 GiB、浏览器/隔离包2 GiB、完整持久归档3 GiB、非空恢复副本3 GiB、最低reserve2 GiB。总25,769,803,776 B，低于后次workspace free，余6,065,524,736 B；这是启动前建议上限预算，须由实现合同确认，不能保证所有未知增长。tmp独立预留下载/临时2 GiB和reserve1 GiB，安装后重新测量。所有成功/失败/重试计入各阶段累计，不随attempt重置。达到上限保留原件停止重估，不删除、缩减验收或自动重试。

归档必须覆盖本轮全部测试现场并在workspace保留；完整校验内容/元数据/链接、实际非空恢复样本与应用恢复分开结论，socket不可恢复须披露。压缩后体积不能事先保证；超过3 GiB归档预算即重新检查整体余量。

原v51 final-runner不可原样执行：写死 `/workspace/cont47_temp_plugin.py`、历史external_preserved_files，后端要求distinct filesystems并采用CONT47_SECONDARY_TEMP分配。CONT52需要新runner与新冻结清单；可使全新现场在workspace受单盘预算监控，不得修改历史runner或访问旧环境补路径。单盘方案应明确剩余空间检查与不删除语义，保留512 MiB最低/640 MiB提前停止作为底线，并采用更大新预算reserve。

## 依赖实况与剩余核验

本机Python3.12.14、Node24.19.0与ADR一致。requirements.lock为精确版本，pnpm-lock.yaml版本9.0并含完整integrity；packageManager=pnpm11.19.0、Playwright1.56.1。读取时Python安装日志仍在下载pyarrow，无成功完成收据。pnpm首次可用性日志因默认 `/home/agent/.npm/_cacache` 不可创建而失败；应使用workspace内显式缓存位置，不改用户HOME。command -v仅返回平台fallback脚本，不证明pnpm11.19.0已工作。

必须取得：官方源锁定安装退出码、pip check及锁版本逐项比对、pnpm准确版本与frozen-lockfile成功、浏览器实际可启动/动态库可用、安装后逐盘free。不得将这些未完成事项计为已验；本审查未自行安装或触发浏览器。

## 五臂与验收范围

独立源码确认ComparisonInput已有两退出、bootstrap/metrics/benchmark/max_seconds，缺压力/数值筛查；execute_comparison只执行一次compare_targets与evaluate_comparison。ARM_IDS为candidate_none、candidate_max_holding、candidate_drawdown、universe_equal_weight_none、cash；七场景不能通过WF三臂runner替代。原输入缺省/hash兼容、两退出与现金臂、失败/不适用/未执行全保留。

八旅程作为启动合同：端到端登记/执行/导出/离线复核；独立3–5日手算；阈值等于/越过/零分母/样本不足；适用性拒绝；身份及旧版兼容；权限/篡改；真实进程中断与取消/预算恢复；最终冻结同源后端全集、完整前端/浏览器、旧包及新包、独审和保全。四轮目的分离，冻结后产品变化重新最终验收。threshold_screen PASS不改POST_HOC/UNKNOWN/INCONCLUSIVE，不代表盈利或实盘许可。

实时待办：负责人完成依赖收据、冻结新容量布局与执行合同后再读回放行。此处是pending门禁，不是自动审核拒绝；无删除请求。真实数据授权、Windows、真实接口、60交易日前向观察仍未解决，实盘关闭。

## 依赖完成后复审：CONDITIONAL GO

负责人采纳上列24 GiB workspace分项预算与tmp 2 GiB下载+1 GiB reserve，并明确新runner、新路径、持续保留、不复制全历史。该分项现作为本预检冻结预算；产品测试增长超过分项先重新预算。最新实际free：workspace31,585,247,232 B、tmp9,436,209,152 B，分别覆盖25,769,803,776 B与3,221,225,472 B完整预留；不以两盘求和抵扣。

独立读回python-install.log成功安装；本审查实际运行只读 `pip check` 返回“No broken requirements found”，importlib.metadata对requirements.lock全部29项逐项比对零差异（负责人此前消息称32项，实际锁文件为29项）。frontend-install.log显示依赖成功且pnpm11.19.0，Playwright1.56.1保持锁定。pnpm初始缓存失败原日志仍在。

锁配Chromium141下载返回403 Domain forbidden，安装已失败，不重试/不绕过。已安装系统Chromium154.0.8037.57由锁定Playwright1.56.1启动并读取DOM，browser-smoke-r2.log有实际文字与版本；首次smoke路径失败也保留。此为浏览器执行可用性，非锁配浏览器通过或全前端验收；最终报告必须注明系统Chromium，完整原浏览器套件仍须实际执行。

最终预检判定：**CONDITIONAL GO，可进入新产品合同冻结与实施。** 容量门禁已满足拟定完整包络，基线产品兼容成立，核心锁定依赖可用；产品实现合同仍须先冻结场景/阈值/身份/失败语义与八旅程，再开始产品改动。最终运行必须用新runner与冻结身份、独立路径，实际增长监控/停止/保全不变。测试未运行，不能将本预检当CONT52产品通过。
