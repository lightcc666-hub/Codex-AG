# CONT36 / v0.36.0-rc.1：失败归因只追加修订

状态：最终冻结版本的完整后端、浏览器、前端、实际包与独立终审通过；本切片已同步私有仓库并完成远端读回，完整PRD仍未完成。

## 用户可完成的操作

原失败旁可见原事实与只追加人工归因链，owner填写归因/适用范围/理由、引用已有固定批次清单并明确确认。DISPUTED暂停同族新评价，后续ANNOTATED仅结束人工暂停；仍需原机器证据、重新明确批准、单独启动。已有任务不被重试或取消。所有声明标记OPERATOR_DECLARATION，引用身份检查不证明解释为真，UNVERIFIED不会变成系统核验，旧FAILED/INCONCLUSIVE与UNKNOWN尝试计数、历史预留不变。

修订头CAS、持久业务幂等及不可变链保留旧声明。轮询不自动改草稿head，冲突要求重新核对。请求结果未知先GET查历史；HTTP缓存与业务提交不同事务，不承诺相同HTTP key必自动成功。

## 原需求口径与v35历史

RQ-E070原文第1366行、RQ-R45第741行。本切片补后续修订及其使用影响；两条仍partial，不覆盖所有失败来源、一般语义检索或跨执行族。234条计数保持17 implemented /185 partial /27 not_implemented /5 blocked，全PRD未完成。

v35唯一状态变化为E070 not_implemented→partial；R45未变。验收前17/184/28/5，验收后17/185/27/5。v35首次完整后端2204通过1失败（清单漏新增browser），定向4通过，最终独立单次2205通过；首次完整browser的永久ID冲突、定向已填充环境重验和最终32脚本137流程记录均保留。v34的2170通过2失败及两修复是另一代历史，不得混写。逐文件确认见planning/v35-history-confirmed.json。

## 工作区与冻结

继续原 `/workspace/Codex-AG`，基线527139597d36865ba3ec04bc5b334724fa81c4a7，版本分支versions/v0.36.0-rc.1；没有重建、覆盖或删除旧工作区。

冻结308源文件，SHA256 `c384e26f26de43ab28d6bb333eda245044e34a7873d6c3a5f0f2c7a4e738d201`，清单planning/final-source.json；VERSION/RELEASE/README/Plan摘要planning/final-payload-inputs.json。RELEASE是当前候选，指向包外最终验收，不提前声称PASS，原v35副本保存。

## 四轮不同目的的验证

1. 最小链：作者20项，实际CONT35→CONT36双流程10组通过；首次可访问名称错误的日志/截图保留，修复控件后复验，不修改断言。
2. 领域与兼容：组合110项通过，包含独立30项。独立初轮27通过1失败识别索引漂移掩盖异议，修复后29及最后30记录分别保留。覆盖权限、CAS、完整性、原入口门禁、旧审批升级兼容、未知不洗白和迁移来源拒绝。
3. 真实进程：提交前/后os._exit两窗口通过，前者无半条修订，后者已提交可查；原失败、预算与任务数不变。原HTTP key可仍UNKNOWN，未宣称自动重发成功。
4. 最终冻结：evidence/round-4/final-backend、final-frontend-observed、final-build-observed、final-browser-observed、final-package-observed五份必须全部对应同一冻结源码；单次完整后端含VERSION/RELEASE输入。最终单次完整后端2257项全部通过，0失败/错误/跳过；前端10项、33浏览器脚本142组流程、构建及实际包通过，独立终审PASS。组合数字没有相加替代全集。

## 包与限制

登记business4→5，catalog2保持。真实工程包仅隔离合成旧schema，保留旧失败/UNKNOWN及源业务事实，实际备份恢复、candidate只读HTTP及worker启停另有最终记录；不是用户安装部署。迁移严格核验相关来源、新审计结构；有marker后丢表拒绝补空，不宣称任意全库损坏恢复。

Windows、真实供应商/券商/模型接口、真实策略效果、至少60真实交易日前向观察分别未验；真实观察0。实盘关闭，不新增付费服务、凭据或权限。读回PASS不等同外部签名信任或生产许可。

最终独立验收见 [acceptance.md](review/acceptance.md)，机器核验PASS。工程提交 `1fdcb02c7a4ddf5f0210580e70ab90db0d50df93` 已原子同步 `main` 与 `versions/v0.36.0-rc.1`，实际 fetch 后读回308源文件、196包payload（去重含证据共358项）SHA一致，见 [remote-readback.json](evidence/remote-readback.json)。随后仅提交本检查点、任务完成状态及读回证明；最终文档提交的外部读回记录保存在 `/workspace/Codex-AG-artifacts/v0.36-final-remote-readback.json`。

## 首次整套浏览器的未重现超时

原最终browser前32脚本通过，CONT33在12秒内未出现受限文字而失败；后台已持久受限并阻止worker，完整后端未启动。复制已停止合成runtime并实际离线恢复后的原12秒诊断通过，首次原因未定。仅增browser33请求生命周期/响应体、失败截图与DOM保存，未改门槛或产品。旧源码冻结、包、失败全集与诊断记录保留；上述最终指纹为加入观测后的版本，须全套重验。该已知不稳定记录不因后续通过被抹除。

## 最终包身份

本地包 `/workspace/Codex-AG-artifacts/0.36.0-rc.1-engineering-attribution-revisions-observed.zip`，1,203,911字节、196 payload；archive SHA256 `82283a5eb8fbe8f0774bbe7723c7d7ecfe382aa0f23e6686560b91979b6b390b`，manifest SHA256 `368650c146359250a9655bf8582ad5b872ae255beca185270ea4c7a523c9945e`。原旧失败/UNKNOWN保留、备份恢复、business4→5/catalog2、候选HTTP与worker启停实际通过。安静期真实等待约90.8秒；没有删除/回拨心跳，未修改源码或包。
