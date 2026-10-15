# J3 输入纠正（未重跑）

原 `account-integration-attempt1.log/.xml` 保留不改：81项中80通过、1失败，exit1。失败发生于先确认L100后尝试BUY100股×9元+5元佣金的905元预约，HTTP409 `LIFECYCLE_LIABILITY_CASH_PROTECTED`。这是真实新增风险预算保护，不是结算执行缺陷。

独立算式：C1000−L100=900元可新增风险，905>900，原测试无法合法到达目标“已有预约后支付费用”状态。将该结算测试输入改为先预约905，再确认随后获知的费用L100；此时物理可用现金1000−905=95，NAV仍为1000−100=900（冻结不重复扣除）。结算100>95必须409 `INSUFFICIENT_CASH`，账户与事件不变。原NAV900与预约905期望不降低，并加确切错误码、可用95及状态/事件不变断言。

另立 `test_j3_prior_liability_protects_budget_against_new_buy_risk` 保留原先L后BUY序列，明确期望409 `LIFECYCLE_LIABILITY_CASH_PROTECTED`、无订单/冻结/事件变化。只改验收输入与新增断言，未改产品。Python AST检查通过，未自行运行产品测试；80通过不能与后续定向结果拼作最终全集。

原测试文件SHA256：`948c52ea0488830d32ddc5cef822980fd6ebc1f4d94d3c5dacc1a409d4f25ee7`。
