# 成本合同一致性独立审查

现有实现独立4项通过（0.04秒，first.log），未确认同一合同下影响公平性的确定误算。测试 tests/test_independent_cost_contract.py，全新合成数据、纯计算，无外网/浏览器/真实交易。

手算证据：1万元单笔、佣金0.03%最低5元、过户0.001%，separate模式quant HistoricalFees与portfolio金额分单位换算后相同：佣金5、过户0.10、印花买0/卖5。portfolio按逻辑订单累计最低佣金，3000/4000/3000三次成交应扣5.03/0.04/0.03，总5.10；实际simulate_target用10005.10本金，买1000股10元，末日现金0、净值10000，明细一致。quant按每模拟成交最低佣金，与该累计订单规则不同；不能把两者总费用不同直接当bug。

确定能力缺口：portfolio ExecutionRule没有transfer_fee_treatment，始终另加transfer_rate。当前严格schema拒绝included_in_commission未知字段，没有静默接受后双扣的证据。应称“无法表达已含合同”，而非已实现合同计费错误。

建议最小可追溯增量：字段默认separate兼容；显式included保留应计过户额及实际另扣额，清单/规则摘要/比较身份绑定。佣金已含时要校验累计commission_paid覆盖逻辑订单累计应计过户费，不能要求每笔增量佣金覆盖当笔过户（例第二笔佣金增量0，但此前5元已覆盖累计0.07元）。跨规则切换是否允许需明确，规则源/时间及四舍五入语义不能默默改变。不得将transfer_rate=0猜成已含。

调用核对：comparison各臂使用同一rules调用simulate_target；walkforward连续引擎在同simulate_target中保留fee_states，shadow/paper通过该连续引擎复用，不是逐日独立重置最低佣金。本轮没有证明全部账户协议或券商实际归并方式。

命令：
```sh
ASHARE_VAR_DIR=/workspace/cont54-runs/cost-contract-review-20261106/var .venv/bin/python -m pytest -q tests/test_independent_cost_contract.py --basetemp=/workspace/cont54-runs/cost-contract-review-20261106/temp
```

最后一个测试刻意固定“当前不支持included”的基线；若后续获准实现该合同，须改为新合同验证而不能误用此基线阻止功能演进。

## 新归并合同实现复核

已获主线程实施后追加独立审查，最终8 passed（0.04秒，final.log）。最后schema拒绝旧基线测试已替换为新合同测试，first.log仍保留原4项结果；bundled.log保存首次新合同7pass。

验证新增：默认separate序列化不添加字段，显式separate与默认完全相同；included字段进入摘要并可重建。真实partial simulate按3000/4000/3000成交分别扣5/0/0，总5；应计过户累计.03/.07/.10，实际额外扣0；本金10005末现金0，重复完整计算逐字相等。累计state经JSON数值规范往返后第二笔佣金0仍由前笔累计5元覆盖应计过户，不误拒绝。累计佣金不足拒绝，有佣金已付后切合同拒绝。

确认缺陷与修复：初版切换门禁只查看commission_paid，首笔佣金0但已付过户.10时同order切included未拒绝。独立反例switch-first.log实际DID NOT RAISE。主线程修复所有正notional成交state持有treatment标记，守卫同时识别标记和旧state的paid commission；最终8项包括此反例通过。没有修改旧费率或单笔费用算法。

恢复验证边界：独立覆盖费用state序列化往返、完整simulate确定性重算，不冒称实际paper恢复包进程验收；该集成回归由主线程继续。fee_contract正确声明RULESET_DECLARATION_NOT_BROKER_VERIFICATION，未把声明合同当券商验证。
