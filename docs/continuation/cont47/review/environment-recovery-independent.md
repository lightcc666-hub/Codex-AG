# 环境恢复后的独立事实核对

只读检查，不运行测试或最终验收；现有候选2完整后端由root唯一运行，未干扰。

已读root恢复记录environment-recovery-20261015.json并重新核验其preserved_files全部SHA一致。原candidate-2浏览器仅4份summary、coordinator未有终态，因此是中断未完成，不是完整浏览器PASS。原记录不改；最终读回脚本已将浏览器门禁单独指向 `evidence/candidate-2-browser-recovered/round-4`，仍要求完整43脚本、15新流程及正常关闭。其它门禁继续candidate-2路径，不能把原4份拼接为全集。

历史损失必须单独披露：此前已真实校验的v44归档 `/tmp/cont46-retained-runtime-archives/cont44-final-temp-attempt-2.tar.zst` 当前不存在。原SHA为867c3b5fb013717892b0975339491e331d175b6a8f14adacb275840b8360fc9f，285610458字节；验证manifest/receipt仍在，只能证明当时验证发生，不能代替丢失的归档内容。原目录此前经授权删除，因此当前不能恢复整个v44原运行目录；不声称“所有原始运行证据完整保全”。本次未删除或替换源/工作区；关于/tmp被环境初始化的原因依据root恢复记录，不声称独立证明基础设施内部原因。

容量最小方案为删除集合空：root恢复观测workspace1044217856 + tmp9441312768字节；独审读取时workspace1043787776 + tmp9160552448字节，后端正在消耗/tmp，不能把时点变化误报为重复测试或需要清理。两者合计均高于6GiB且单盘余量超过0.5GiB，无必要新增归档/删除。后续仍监控当前运行容量，但不因旧阻塞继续执行已无必要的清理。

最终核验输出将明确历史归档当前可用性与不可声明完整原runtime恢复的限制。工程测试通过不能消除此历史恢复能力损失，也不能假装缺失tar仍能按manifest重建。
