# 候选3预检

用户于2026-10-19 13:34:18 UTC明确批准仅删除旧v0.52恢复树及修订预算。approved-cleanup-result.json记录实际释放5780025344 B；原件、归档及凭证保护对象未变，压缩归档SHA与只读全内容校验对应。没有追加删除或整体备份。

新工具独立位于/workspace/cont53-candidate3-tools，旧工具与旧capacity-plan不改。harness_prepare修复合法prediction_sessions=null契约；preflight_review非作者复核工具与包链、相对导入和预算门禁，静态GO。启动前与运行中均检查候选预检64MiB子限。capacity_review独立GO：实际回收加回baseline保留历史消耗，总17881886720 B，完整9GiB与约1GiB有限增长余量，不保证再完整重跑。

root实际受监控执行candidate3-nullable-axis：19个合成helper边界＋1组旧真实下载输入只读契约检查，共20项PASS；退出0、产品源输入未变。合法null、显式/未来裁剪轴接受；缺键/空/乱序/重复/非法日期/覆盖不足/原始行或血缘缺失/数量差/未来行/无时区截止/训练expected不一致均拒绝。旧下载包及摘要未改变。这是验收器定向回归，不能计作候选3产品最终结果。

随后必须冻结新工具、预算、候选3打包元数据并单次完整后端、前端/构建、全部48Node＋1Python浏览器、隔离26正2反。两反例属于既有压力包错误锚和重hash伪阈值；不冒称FeatureSet专属反例。所有完整阶段与最终独审通过才发布。
