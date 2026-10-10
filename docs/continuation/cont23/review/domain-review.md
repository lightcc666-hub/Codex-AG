# CONT23 独立领域审核（冻结前）

独立复核者：/root/cont18_review；生产实现作者为 research_governance / root。仅修改独立测试及审核文档。

实际结果：`evidence/round-2/independent-domain-ready.json`，23 项通过，pytest 6.80 秒、wrapper 7.855 秒；README 与 LICENSE 原始文件 SHA 列入输入身份。冻结后需重新绑定最终源码身份，不将本记录冒充最终版本验收。

覆盖：许可 DENY/UNKNOWN 零网络；混合公私 DNS 拒绝；元数据地址跳转不发第二请求；长度不符及登录 HTML 拒绝；魔数/EOF 假 PDF 不发布；真实两页 PDF 可读性与字段；HTTP 权限；来源记录排队后篡改零网络；下载至资产、异步解析并保留原句；三次幂等只一个资产；新手工 PDF 可读性与未知网络字段诚实为空；失败任务保留且新任务重取；租约过期重新领取后旧围栏不能发布；下载领域暂存后注入业务结果发布失败，资产对外不可见，重试复用同字节且不再请求网络；真实固定提交 Qlib 文件通过模拟传输，非法 UTF-8/NUL/HTML 拒绝。

共享发布接线已读：jobs.complete 对 document_download 使用 bind_after_commit，artifact_publication 的 document_asset canonical 依赖同时核对 job/task、已发布引用；独立故障测试验证业务回滚不使资产提前可见，恢复后仅一个资产。这不是跨进程物理断电测试。

保留早期失败：首次 API 解析断言误用 text，实际 segment 键为 original；随后三项夹具误用 detail 错误信封或期待异常穿透统一 500 边界。修正字段/HTTP 边界，业务预期未放宽；原失败 JSON/log 均保留。

真实材料与真实传输严格分离：Qlib 固定提交 54355232463878d2eebb91fe0ee5fa7fa1f5976c 的 README/LICENSE 来自已授权连接器；本测试 HTTP 是 MockTransport，明确 SYNTHETIC_FIXTURE。未执行第三方代码，未宣称产品公网下载成功。root 的真实素材解析/中文证据链也不等价于真人译审或 LIVE_REQUEST。

## R16 逐句意见

PRD.md:597 原文要求每个资产的来源/版本/长度/许可记录，临时文件、魔数/长度/可读性、原子内容寻址发布，拒绝伪 PDF，以及不支持续传时丢弃后重取。

新远程 PDF 和固定提交 Markdown 路径满足已测范围；新手工 PDF 的网络原始 URL、最终 URL、服务端长度明确 null，USER_PROVIDED_BYTES / source_identity_verified=false，不能伪造用户未提供的获取事实。此 null 属于非网络输入的不适用值，不代表验证了来源。Markdown 不伪装 PDF，按 UTF-8 内容类型检查，不执行代码。

Range 未实现；incomplete_policy=DISCARD_AND_REFETCH 明示，失败后重新任务完整取回。“支持 Range 且版本一致时允许续传”是允许条件，不要求本轮启用 Range。没有把清理重取称为字节续传。

尚待 root 决策的旧资产边界：现存旧 document_asset 可缺上述 provenance 且状态 MAGIC_VALIDATED；新 list_assets 仍可原样读回，手工重复同字节会返回旧行。不能以新路径测试覆盖“每个资产”历史集合。建议显式旧资产未验证/覆盖状态与真实重校验，保留不可恢复的未知来源字段，或将 R16 保留 partial 并准确列明历史缺口。最终 R16 状态须在此项处理后决定，不能仅因新增测试全过便升级。

## 历史兼容缺口的后续实测

上述待处理项现已增加最小兼容闭环：未验证历史资产读投影为 LEGACY_UNVERIFIED，缺失字段显式 null，provenance_coverage=LEGACY_INCOMPLETE；不是给旧行补造来源。POST /document-assets/{id}/revalidate 只消费已有已发布解析，验证原件ID/版本/字节哈希和PDF结构结果，追加独立不可变 READABILITY_ONLY attestation。读回再验证原行摘要、原件字节、已发布解析摘要。重复手工上传也返回同一投影。原数据库行和原文件保留。

独立两项追加实测：旧行原字符串/原字节不变；真实本地 PDF 子进程解析发布后变成 READABILITY_REVALIDATED；UNKNOWN 来源仍无虚构；同字节再次上传不绕过投影；同版本 text-only 解析不能替代此 PDF 的验证；research_worker 无重验证权限。`evidence/round-2/independent-legacy-revalidation.json` 25 PASS，8.65 秒。最终加强摘要及 scope 断言的记录为 `independent-legacy-final.json`。

R16 软件契约已具备新资产严格校验与旧资产显式未验/真实重验证闭环，可按软件功能验收；这不证明历史集合已全部执行重验证或每个未知来源已找回。若矩阵 implemented，应在完成范围保留这个迁移边界。公网产品 LIVE_REQUEST 未成功验证依旧单列，不能扩张为 R02/R04/R23/R56 全链完成。冻结源码后的独立验收仍待 root 通知。
