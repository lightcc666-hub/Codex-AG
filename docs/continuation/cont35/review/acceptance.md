# CONT35 独立验收：PASS（限定工程切片）

最终独立审查者 `/root/final_qa`，结合原 `/root/independent_qa` 的非生成者领域审查与23项独立反例。没有启动额外测试或服务，没有修改实现、测试或根payload。原验收过程全文保存在 `acceptance-before-final.md`，机器读回见 `final-evidence-verification.json`，元数据专项复核见 `canonical-metadata-review.md`。

## 最终交付版本及门禁

302个源码文件的SHA256为 `49e9bb059711683513e65adbc7d232bbe1e466c9c247f6fe687b69fcb7933bb6`。下表五份记录全部check_record PASS，源码、依赖锁、声明输入与日志摘要匹配当前字节；后端额外固定VERSION/RELEASE.json输入，四个根payload冻结摘要亦一致。

| 最终记录（evidence/round-4） | 实际结果 |
|---|---|
| final-backend-after-fixture-fix.json/xml/log | 单次完整后端2205通过，0失败、0错误、0跳过；pytest853.82秒，wrapper855.23秒 |
| final-frontend-canonical.json/log | 前端10通过 |
| final-build-canonical.json/log | 生产构建通过；约589KB主包仍有体积提示 |
| final-browser-canonical.json/log | 32个真实浏览器脚本、137个flow groups均通过；341.316秒，实际API/worker进程清理与端口关闭确认 |
| final-package-canonical.json/log | 隔离合成旧schema安装演练通过；4.495秒 |

单次后端XML独立数得2205 testcase，其中CONT35独立23项和真实子进程崩溃窗口2项均包含。不是把旧失败全集与定向重验拼接为通过。两条warning不改变退出码，未跳过失败用例。

canonical ZIP为 `0.35.0-rc.1-engineering-failure-review-canonical.zip`，SHA256 `6f73d83ec262b1c87cb3f34297903a8550d084340e5270fdc3657413da554f29`，manifest SHA256 `4f3c0d815aabf37f135c47979d1ffb65f2b73b40a56494111b24e2742a0110a7`。193个payload逐项与manifest摘要、长度和工作区字节一致。trusted=false保留，内容一致性不冒充外部签名认证。

包演练实际进行备份恢复、business3→4/catalog2、候选只读HTTP及active worker启动停止、STOP保留和既有managed索引恢复。源业务主库字节、DB/资产逻辑事实及凭据分别核验，新增备份目录；worker_presence行为已声明排除。旧schema由隔离合成安装构造，不声称真实用户旧版二进制部署迁移，更不声称所有源物理文件完全不变。

## 产品和正确性结论

本地退出网格的真实执行器样本前置失败可形成结构化记录，保存固定协议、版本、错误、预算UNKNOWN和适用条件。新同族批次在原runs入口检查旧失败，不依赖先访问失败列表。仅更名或换数据ID不能解决失败；保持旧行、参考版本、协议、候选网格与成本，新增有效观察日期后，owner明确批准一次新版本评价，再由原runs单独启动。审批不自动入队，不构成策略采纳。

批准绑定失败集合、当前证据和家族已用预算；新失败或预算变化令旧批准过期。预算预留、enqueue和一次消费在同事务完成；前提交崩溃不留下新任务/预留/消费，后提交崩溃可查询唯一已存在任务和消费。HTTP通用幂等缓存独立于业务事务，结果不明时同key可能仍409 PENDING/UNKNOWN，必须先GET确认，不能宣称自动相同key重试必成功。

历史累计reserved计入固定32次家族上限，UNKNOWN不算零，不因批准释放旧占用。单位是候选次数，不是人民币费用。永久保留集日期重叠含已暴露状态均拒绝。成功证据读取去重审计，拒绝准入时同事务审计可能回滚，不能声称每次拒绝读取都有持久审计。权限明确owner-only并记录实际actor，不伪装双人业务审批。

固定合成5日/7日、cash策略与参考数据的实际worker/UI链证明：旧样本前缀3小于最低4失败；补日期后前缀4，新评价完成但结论仍INCONCLUSIVE；原失败、NULL实际尝试数和reserved2保留。此零交易结果不证明策略改善、真实数据质量、收益或论文复现。

不可变审计表与legacy初始化marker同事务，已有marker或非0版本只核验，防止三表全丢后补空历史。登记迁移核验原任务/批次、minute/clock来源结构及新增表，明确不是全business业务事实穷尽认证。当前审查没有未关闭的本切片实质产品阻断。

## 历史与元数据

CONT34原2170通过2失败及两项修复的六份文件，CONT35原2204通过1失败及清单修复的六份文件，SHA全部匹配保存清单。过时浏览器清单补列CONT35仍保留精确顺序、清理和token脱敏断言；身份输入冲突修复为既有永久ID `ins_SH_600000`，没有放宽产品身份约束。首次整套浏览器409失败、定向已填充状态重验、旧包和旧冻结记录保留；最终根据重新冻结后的五份canonical记录判断。

根RELEASE是当前候选元数据，更新版本和现行指针符合README及实际包契约。原始交付副本与HEAD一致；历史提交、版本说明和原执行证据未覆盖。SEE_FINAL_ACCEPTANCE_EVIDENCE明确引用包外最终验收而非提前通过。requirements明确保留包冻结时验收前基线，最终证据支持的部分覆盖更新在原需求矩阵和检查点记录，避免通过后再改包内字节。

## 原需求状态及边界

最终工程证据支持E070从not_implemented调整为partial，仅覆盖“本地退出网格样本不足—新增相关样本—明确受限重新评价—旧失败保留”。R45继续partial。若只改变该一项，234条应为17 implemented /185 partial /27 not_implemented /5 blocked，没有新增整条implemented。

其他失败类别、通用归因/适用条件修订、不同执行族、翻译/来源失败入口、广义相似方法检索尚未完成。Windows、真实供应商/券商/模型接口、策略效果与前向观察没有本轮验收证据；真实实盘关闭。当前PASS只用于CONT35有界工程交付，不代表整个PRD完成或生产准入。
