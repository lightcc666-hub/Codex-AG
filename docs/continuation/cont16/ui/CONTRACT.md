# CONT16 UI 契约与范围

创建计划新增可选 portfolio，绑定 policy_id/rules_id/development_account_id/final_account_id/action_version_id/flow_version_id 与显式 exit_policy/schedule。六项版本均为已有不可变对象，界面不自动发布费用或账户。开发及最终均空仓无冻结；as_of 精确绑定各自首测试日末。开发折叠和空档承接状态；最终独立初始账户，不承接开发盈亏。

报告 content.portfolio：protocol_sha256、prediction_batches、prediction_set、arms[candidate/equal_weight/cash]、comparison、phase、final_account_policy。每臂 report、独立 evaluation、coverage、boundaries。UI 从评价器读取比例收益与单位净值回撤，不使用裸 NAV 计算派生收益。

boundaries 展示 date/fold_id/status/reason_code/cash_cents/quantities/ledger_event_count。边界是当日真实结算后状态；新浏览器以账本前缀求和核对现金与每证券股数。固定对照及失败/缺失证据完整保存，不挑收益赢家。

最终任务状态轮询不读取最终报告。仅已有显式「读取已公开最终报告」请求报告，或显式带访问说明下载 bundle；选择冻结仍使用用户已核对的开发报告 hash。网络结果未知保持原请求与幂等键。

仅本地合成研究，真实交易规则/费用未经认证；零外部模型 API 调用不代表总资源成本为零。旧无 portfolio 计划仍仅提供预测诊断。
