# CONT43 独立验收草案

状态：PENDING_BACKEND。独立审查人 `/root/independent_qa`。最终单次完整后端仍在运行，当前不能标记最终通过或推导2530项已通过。最终只读终审脚本尚未执行。

本次范围为既有WALKFORWARD DEVELOPMENT报告家族的两个组合用户包：正式成本后与固定成交路径税费前诊断、未知/同源/外部参考分轨、FIFO分币成本/完整与未平周期、截止持仓和退出证据、追加月度观察及同版隔离重训报告复现。月评不是批准，价格参考不等于总收益基准，初始声明不等于券商成本，金额解释不等于退出因果效果。

已独立核对五项完成证据：final-build、final-frontend、final-isolated-reconstruction、final-package、final-browser均通过check_record且绑定同一356源码冻结 `a20a1e1566c1f85ded77cf51e5af680baf5a654cd7dab729cc8142939e0f750e`。包222个payload逐文件与当前工作区字节一致，ZIP 1,348,268字节、SHA256 `7142d41bd16734241316a89e68688a89defe5ee28c59b599a3877f9437c38697`。浏览器39脚本/201流程通过，生命周期记录确认停止、端口关闭及进程记录清除。全新锁定Python环境实际重训报告，全部重建checks MATCH，禁止所有SQLite连接与原仓库/导出源访问，无访问尝试；保留DEVELOPMENT合成Linux边界。

领域证据：58项统一领域测试通过（独立22+作者9+旧27）；随后发现新增日订单prefix会恢复已因时点问题清空的orders，新增3个反例实际1通过/2失败，修复后三项通过。该产品修复经root独立读回。本轮独立总25项，最终全集必须包含当前25项；不拼接旧58与新3当作最终全集。其余初轮产品失败与测试wrapper误期保留在round-2完整原记录。

需求矩阵只容许P002/Q19/Q20/Q21/Q23/Q24/Q32范围证据更新，不提升任一状态；Q22、R41、P018整行保持原状。最终CSV/JSON逐条校验待终审。当前根发布元数据摘要保持冻结，旧v42 RELEASE逐字节匹配固定parent7099a67，六项本轮失败与旧CONT34历史证据摘要已核。

剩余边界：不等于全部S1或234条完成；Windows、真实行情资格/许可、真实影子有效交易日、策略获利能力、退出因果效应、其它研究家族和完整治理复演未由本轮证明。真实交易保持禁用。本轮没有部署用户安装，也没有付费服务、新凭据或扩权。

支持证据：`pre-final-readback.json`、`round-2-findings.md`、`collection-binding.json`与冻结源对应各final记录。待后端结束后执行final-readback，才可形成最终有界结论。
