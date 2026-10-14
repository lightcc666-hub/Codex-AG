# CONT36 / v0.36.0-rc.1：失败归因只追加修订

状态：最终源与元数据已冻结，发布候选验证正在串行执行；尚未发布。不以局部通过替代最终完整验收。

## 用户可完成的操作

原失败旁可见原事实与只追加人工归因链，owner填写归因/适用范围/理由、引用已有固定批次清单并明确确认。DISPUTED暂停同族新评价，后续ANNOTATED仅结束人工暂停；仍需原机器证据、重新明确批准、单独启动。已有任务不被重试或取消。所有声明标记OPERATOR_DECLARATION，引用身份检查不证明解释为真，UNVERIFIED不会变成系统核验，旧FAILED/INCONCLUSIVE与UNKNOWN尝试计数、历史预留不变。

修订头CAS、持久业务幂等及不可变链保留旧声明。轮询不自动改草稿head，冲突要求重新核对。请求结果未知先GET查历史；HTTP缓存与业务提交不同事务，不承诺相同HTTP key必自动成功。

## 原需求口径与v35历史

RQ-E070原文第1366行、RQ-R45第741行。本切片补后续修订及其使用影响；两条仍partial，不覆盖所有失败来源、一般语义检索或跨执行族。234条计数保持17 implemented /185 partial /27 not_implemented /5 blocked，全PRD未完成。

v35唯一状态变化为E070 not_implemented→partial；R45未变。验收前17/184/28/5，验收后17/185/27/5。v35首次完整后端2204通过1失败（清单漏新增browser），定向4通过，最终独立单次2205通过；首次完整browser的永久ID冲突、定向已填充环境重验和最终32脚本137流程记录均保留。v34的2170通过2失败及两修复是另一代历史，不得混写。逐文件确认见planning/v35-history-confirmed.json。

## 工作区与冻结

继续原 `/workspace/Codex-AG`，基线527139597d36865ba3ec04bc5b334724fa81c4a7，版本分支versions/v0.36.0-rc.1；没有重建、覆盖或删除旧工作区。

冻结308源文件，SHA256 `21f2247a03f6c8601828854c57515363cf51147586d2c2657889bdc40a761213`，清单planning/final-source.json；VERSION/RELEASE/README/Plan摘要planning/final-payload-inputs.json。RELEASE是当前候选，指向包外最终验收，不提前声称PASS，原v35副本保存。

## 四轮不同目的的验证

1. 最小链：作者20项，实际CONT35→CONT36双流程10组通过；首次可访问名称错误的日志/截图保留，修复控件后复验，不修改断言。
2. 领域与兼容：组合110项通过，包含独立30项。独立初轮27通过1失败识别索引漂移掩盖异议，修复后29及最后30记录分别保留。覆盖权限、CAS、完整性、原入口门禁、旧审批升级兼容、未知不洗白和迁移来源拒绝。
3. 真实进程：提交前/后os._exit两窗口通过，前者无半条修订，后者已提交可查；原失败、预算与任务数不变。原HTTP key可仍UNKNOWN，未宣称自动重发成功。
4. 最终冻结：evidence/round-4/final-backend、final-frontend、final-build、final-browser、final-package-after-quiet五份必须全部对应同一冻结源码；单次完整后端含VERSION/RELEASE输入。当前尚待完成及独立终审，组合数字不能相加替代全集。

## 包与限制

登记business4→5，catalog2保持。真实工程包仅隔离合成旧schema，保留旧失败/UNKNOWN及源业务事实，实际备份恢复、candidate只读HTTP及worker启停另有最终记录；不是用户安装部署。迁移严格核验相关来源、新审计结构；有marker后丢表拒绝补空，不宣称任意全库损坏恢复。

Windows、真实供应商/券商/模型接口、真实策略效果、至少60真实交易日前向观察分别未验；真实观察0。实盘关闭，不新增付费服务、凭据或权限。读回PASS不等同外部签名信任或生产许可。

最终独立验收及远端同步：待实际证据完成后更新。
