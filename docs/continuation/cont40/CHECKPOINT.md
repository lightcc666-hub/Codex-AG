# CONT40 / v0.40.0-rc.1

状态：四轮工程验证与最终冻结五项门禁通过；独立综合证据读回通过，私有main与对应版本同步并读回通过。

用户现在可在单组合报告查看换手、已扣账本费用占比、现金/集中度、股数成交比例和日量参与率；逐日分母与来源可核算。订单数、有成交订单数、成交笔数分别显示。完整往返周期及胜率未定义则UNKNOWN；费用比例不冒称反事实收益拖累，未平仓仍在净值中。

R41已由CONT39最终按原条款关闭软件流程，原JSON记录不变。Q19仅扩充单组合指标范围，仍partial。234条状态为18 implemented /185 partial /26 not_implemented /5 blocked；JSON与CSV现按同一234条导出。旧CSV原字节保存在planning/requirements-csv-before.csv，不回写旧验收。

轮1作者初14通过、修正后16通过；UI类型检查与集成构建通过。轮2独立23项首次通过，补最终来源摘要与费用分项反例后定向3项通过，最终24独立实例全部纳入全集；周边44项通过。轮3实际API/worker/UI九流程10.952秒通过，导出/刷新/查看者只读/每日分母独立核算，进程端口清理。

轮4同冻结332源码SHA `999509c5a9ce056fe6a0ca716587dafd1aaa0ce912dc9201eb4b23183b5ca4d6`：单次完整后端2448通过，0失败/错误/跳过（24独立+16作者）；包装953.287秒。前端10通过、构建通过，完整浏览器37脚本180流程；隔离包210项，无schema迁移，组合报告/指标/来源与旧文献历史/UNKNOWN/STOP/原事实保持。五项记录及日志在evidence/round-4；没有用子集合并替代全量。

本片静态复核修正最终NAV字段更新前生成来源摘要的问题，增加同总额费用分项伪造拒绝，按实际取消数量事实明确守恒。实际命令失败若有详见DEFECTS.md与原日志，不删除失败证据。

包 `/workspace/Codex-AG-artifacts/0.40.0-rc.1-engineering-portfolio-transaction-metrics.zip`，SHA256 `da0ab4b6c6096961bc97b56f8d8efa1f67dcb274a3adf740b1f5674e27c713b4`；工程隔离安装不是用户生产部署，trusted=false保留。

Windows、真实外部接口、真实策略效果分别未验；真实前向0天，实盘关闭。Q19完整统计/预测诊断/退出归因与真实容量尚未闭合，见review/clause-gaps.md。无新增凭据、付费或扩权。

[最终独立验收](review/acceptance.md) · [综合证据](review/final-evidence-verification.json) · [完整矩阵](../../requirements-audit.json) · [失败与修正](DEFECTS.md) · [下一切片](NEXT-SLICE.md)

用户要求本版后先交付阶段计划，不自动继续零碎开发。已提供[具体交付阶段与9工作包](../../PROJECT-DELIVERY-PLAN.md)及[234条主责映射](planning/234-work-package-map.json)；不承诺无依据的固定剩余轮数。

工程提交 `82a6f76b44e4b64a47f47a6b35e666e54c940455`，私有main与versions/v0.40.0-rc.1一致；精确提交逐文件读回517项通过（332源码、210包内容与文档/证据去重），见[evidence/remote-readback.json](evidence/remote-readback.json)。此后只提交发布回执，最终回执提交的完整远端读回保存在 `/workspace/Codex-AG-artifacts/v0.40-final-remote-readback.json`。
