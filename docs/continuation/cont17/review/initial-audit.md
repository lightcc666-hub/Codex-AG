# CONT17 独立发布与指标初审

审核身份：`/root/resume_release_audit`；2026-10-09。只修改独立测试与本review目录，未修改实现或历史交付。读取AGENTS、Plan/PRD相关发布验收条款、agents三份协作文件、ADR001、CONT16暂停记录、发布验证器、Linux/Windows安装器、当前研究指标模块。

## 暂停基线核实

原有累计包安装记录真实为Linux fresh install exit0、23.936秒。clean-backend.log结尾为400 passed、KeyboardInterrupt、61.58秒；不能将核心998项通过改写成该clean包完成全量验收。CONT16 publication-acceptance明确只批准核心/证据子集，不批准累计安装包。Windows及真实市场准入仍未验证。

## 已复现的发布器缺陷

1. ASHARE_RELEASE_VAR指向既有用户运行目录时，start因已有记录失败，finally仍调用stop。独立替身记录实际调用start/stop/diagnose，证明可能停止非本次创建的服务；需要在任何生命周期命令前拒绝既有目录或建立不可混淆的所有权。
2. stop之后processes.json仍在但诊断返回1、端口已关闭时，验证器仅登记process_record_removed=false仍退出0。需让残留进程元数据导致验收失败。

`tests/test_cont17_release_independent.py`：4项独立测试。原代码2 PASS/2 FAIL，失败日志`release-independent-before-defects.log`。替身只用于验证监督器的动作与退出判断，不能替代真实启动/浏览器验收。第一次执行遇到socket被沙箱拒绝（`release-independent-before.log`），之后把socket显式纳入替身，未修改产品或降低断言。

## 指标独立算例

`tests/test_cont17_metrics_independent.py`：6项实际通过，见`metrics-independent.log`。两期注册年频率使用2方便精确手算：收益[.1,-.1]复利-.01，样本标准差sqrt(.02)、年化标准差.2；候选[.2,0]对照[.1,0]财富差.1、相对财富收益1/11、年化跟踪误差.1、IR1。另覆盖常数超额零分母、未注册/样本不足、日期不齐、非EXACT/重复日期。

模块算术初审未发现缺陷；该结论不覆盖尚未完成的不可变协议绑定、权威账本来源及UI/干净安装集成。后续最终独立验收须引用冻结源码与真实最终运行证据。测试不证明策略盈利、市场指数IR、完整RQ-Q019或全项目完成。

## 修复后复核与取样区间

Root修改发布器后原独立4项断言全部通过，见`release-independent-after.log`。新增17号真实浏览器脚本后，独立测试精确断言17个调用且最后为`browser-metrics-test.cjs`，最终4 PASS见`release-independent-final.log`；未削弱所有权及残留断言。

初始时点核查实际调用现有连续组合黄金场景：账户初始2025-01-02收盘，评价日收益只含01-03、01-06、01-07、01-08；无初始日零区间混入n。原始点与结果见`session-count-check.json`，独立永久回归新增到指标测试，最终7 PASS见`metrics-independent-final.log`。模拟器从start+1枚举会话，评价器只将SESSION_END写入unit_nav_points。四个完整收盘区间、注册年期数4，净收益10000/10005−1按n4计算。

整合代码审查确认：MetricsSpec在不可变plan的config中登记；无portfolio时拒绝登记；research_metrics.py纳入code_identity；_execute从三条实际模拟且独立evaluate_portfolio的结果取值；对照EXACT才传入匹配日期序列；_publish重算整个权威结果；最终job仍只返回密封提示。当前评价器EXACT与strict_drawdown_eligible具有同一条件。未见上述整合绕过。

发现整合测试的“self-consistent”哈希只对portfolio而非完整calculated重新摘要，与生产算法不一致；已向root请求增强伪造回归。此项影响测试说服力，未发现实际发布器绕过；最终验收前需读取修订测试及运行结果。
