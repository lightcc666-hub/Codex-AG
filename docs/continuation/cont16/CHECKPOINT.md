# CONT16 冻结核心检查点

用户可在模型研究页预先选择六个版本和调仓/退出协议，真实运行逐折训练→无标签OOS逐日预测→candidate/同池等权/cash连续成本账本→独立评价，再冻结模型、单独请求最终评价。开发跨fold连续保留现金、持仓、权益、挂单、累计费用和退出状态；最终使用另一份事前登记独立现金账户。界面显示三臂费用、连续边界、coverage和不可变下载。诊断标签是否成熟不决定交易日期，最后无标签日期也有预测或明确排除。

161源文件SHA `34941bfce391ebe681ffcbedfa534643a5ccfe01169bc21b5288dc74364f16ea`，相对CONT15新增6修改4。完整998后端（含11独立QA）、10前端及生产构建通过；16浏览器脚本81记录流程（含2组API检查，非81纯UI），完整命令耗时153.547秒/177.241秒。领域66、权限恢复41、独立11均为998子集。四轮实际最小链、金融/PIT、权限恢复、最终集成；完整失败日志保留。

独立黄金场景：跨折买500+500股同logicalorder最低费5+0，分红/入金之后退出卖500+500费7.25+2.25，末现金14990.50/总费用14.50；固定NONE末NAV15000/费5，cash15005/费0。送股应收250→到账1250股份，NAV15000守恒。上述为合成手算，不是市场绩效。

真实独立红：新FINAL推理helper虽自摘要一致却未绑定plan/config，修复后原5例通过；上层原API已有验证，未宣称可绕过API。初API测试将canonical默认字段与raw请求比较、初engine测试误写ledger_replay字符串及首UI定位器失败均有记录，修正夹具/定位而未放宽金融预期。

Q15–Q21仍partial，234项12完成/176部分/41未实现/5阻塞。本轮闭合受限OOS成本链软件子集，不把旧协议统一、完整搜索/压力/三态决策、完整年化/IR等指标、规范化和多修订适配、研究bundle干净重建软件缺口改称仅缺真实经验。详见review/clause-assessment.md及NEXT-SLICE.md。缺真实数据/账户规则权威、前向观察、Windows、外部模型/券商条件另列，blind_test:false、fresh_unbiased_evidence:false、INCONCLUSIVE保持。

私有补丁已实际应用CONT15源基线155→161精确一致，见/workspace/deliverables/ashare-cont16-source-identity.json；source-only基线不是安装包。Library核心里程碑更新必须完成另行累计包clean install/restore并通过独立release审核后才执行，结果以实际writeback为准。原Drive ZIP不改，公共仓库不推送，不启用实盘或付费。
