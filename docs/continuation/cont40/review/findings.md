# CONT40独立执行记录

首轮independent-initial：23通过、无失败/错误/跳过，pytest1.45秒，wrapper2.726秒。仅纯函数与TestClient，未启动真实服务/worker进程。预登记黄金使用独立手工账本，不调用模拟引擎生成expected数值。

取消订单按实际引擎契约filled+remaining+cancelled=quantity；取消后remaining=0，仍以原申请100股进入成交比例分母。此为执行前对真实格式对齐，不修改产品门禁。

root交叉审发现两项需补：source摘要生成时点早于最终nav字段更新；费用总额一致不等于费用分项一致。API作者修复后独立加强原publisher测试的最终report_facts_sha256与engine/input身份断言，另增同总额commission↔tax调换反例。手工成交夹具显式补真实格式fee_components（原首轮只有fee总额与ledger分项），不放宽新校验。定向重验记录见independent-source-fee-recheck；实际结果以其JSON/XML为准，最终全集应含新增24项独立实例。

本轮观察仅限合成分/股/费用事实，不能据此声称真实市场交易、实际冲击、完整往返盈利或策略效果。

定向重验实际3通过，pytest1.40秒、wrapper2.498秒，exit0，无failure/error/skip。分别为原三日黄金、真实TestClient发布拒伪造/最终来源摘要和新增费用分项调换反例。当前独立文件24实例冻结；没有把23首轮+3定向写成完整24全集成功，最终完整后端另核。
