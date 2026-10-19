# 候选2包准备失败与修复提案

2026-10-19，终审 BLOCKED / NO_GO。harness_prepare（包工具非作者）与preflight_review只读复核，capacity_review独立重算容量；均未改冻结输入、未运行重验。

失败点 `/workspace/cont53-tools/package_tools/feature_inputs.py:30` 将可选 `prediction_sessions=null` 错判为缺失。实际下载包保留207条预测原始行、69个日期、3条特征血缘和3条预测；MODEL输入/expected与COMPARISON内训练分支完全相同。export使用manifest.get('session_dates')，在线/离线feature_set_rows都明确在None时按原始行日期推导轴。相关产品及工具文件与冻结摘要一致。本次是验收器契约误判；包尚未通过，不能据浏览器EXACT宣称隔离包通过。

`candidate-2-package-fix-proposal.patch`是具体、尚未应用且尚未执行验证的修复提案。保留原包null和外部摘要，不改任何产品输入；要求会话轴键存在，允许None或规范有序唯一ISO日期列表，推导/裁剪后轴必须非空且覆盖全部原始预测日期，血缘条数等于预测条数。保留原始行与血缘非空、独立锚、模型输入/expected等值及后续实际解包CLI重训→逐行预测/血缘→目标→五臂七场景重算要求。

后续需要验证合法nullable轴、合法显式轴、缺键/空轴/乱序/重复/非法日期/未覆盖行日期及血缘数量错误，随后重新冻结工具和打包元数据并完整重验。候选2失败原件不得改写。当前容量NO_GO，未应用提案、未启动第三候选。harness_prepare明确记录此前审查遗漏了nullable轴契约。

远端已由root只读回查：main及versions/v0.52.0-rc.1均为ea858a75fabec9aa7d2e64c5f71b0e450c771718；v0.53及CONT53工作远端分支尚不存在。本轮不发布。
