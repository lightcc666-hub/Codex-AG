# CONT38 验收：PENDING

范围：既有日线规则实验的服务端口径比较、保留失败/未知列和显式成对统一口径重评。RQ-P038、RQ-Q20、RQ-P036 仍 partial；不代表全 234 条完成。旧实验与原报告保留，不自动启动新实验，不升级研究结论或实盘权限。

职责分离：`/root/revision_ui` 生成前端并对其未生成的 API/权限/事务代码作补充独立复核，见 `api-secondary-review.md`；root 审 UI 和集成；`/root/final_qa` 编写 25 个独立反例，因模型容量工具失败中断。不得把 UI 作者的代码自检称为独立 UI 审核，也不代签中断代理的最终验收。

当前最终源码冻结 323 文件，SHA256 `2399d3a84e01270226a99346b4cd1be4bf6dbd702caf69e75caabbf50dfacd8c`。单一完整后端、最终浏览器与安装包等五项证据未全部核齐前，保持 PENDING。2359 是当前收集数量，不是已通过数量；25 是独立测试用例数量，不与其他轮次相加。

最终以 `final-readback.py` 对 `round-4/final-build/frontend/package/browser/backend` 同一冻结源码、根payload、实际ZIP逐文件、单全量JUnit、新11流程与旧容量/进程退出安全证据核对结果为准。CONT38失败索引独立保存，历史版本链接保持；元数据语义已核对，见 `metadata-semantics.md`。

Windows、真实供应商/授权市场数据、策略效果与真实前向观察均另验；当前用合成数据验证工程行为，实盘关闭。
