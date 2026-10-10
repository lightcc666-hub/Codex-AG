# CONT23 使用与验证

安装和启动沿用根目录 README；本轮执行环境为 Linux，不代表 Windows 部署验收。

1. 登录 owner 或 researcher，在资料库导入有来源 URL 的书目。此处书目导入仍为人工明确提交，不是自动检索成功。
2. 在详情登记远程原件版本。PDF 使用登记的来源主机；Markdown 仅支持 GitHub 固定 40 位提交下的 `.md` 文档及同提交 MIT LICENSE。填写许可依据；未知许可会拒绝。
3. 提交下载后查看持久作业。默认远程关闭时会明确拒绝且不发网络请求。当前云执行环境的 GitHub 路由还被代理 403 阻塞，不能把该状态通过新建凭据或修改网络策略消除后声称本轮已验。
4. 作业成功发布后，查看原件 SHA、类型、版本、许可快照及获取来源，明确选择原件进行解析。扫描 PDF 可能仍需要 OCR；成功保存不等于公式、语义或排版已校验。
5. API 可用 `POST /research-items/{id}/evidence` 的 `parse_id` 绑定已发布解析的 `version_id`、`anchor` 和逐字引文；中文 claim 为评审说明，不是机器全文译文。界面尚未接通该 parse_id 证据表单，仍需 API。
6. 失败作业保留。未完整文件丢弃并完整重取；本轮不支持 Range 续传。相同版本进行中或成功作业重复提交复用；失败/取消后的显式新请求可建立新作业，旧失败保留，不用新版本掩盖失败。

历史 PDF 会明确显示 `LEGACY_UNVERIFIED`，缺少的原始网络信息保持未知。可先选择该资产完成实际 PDF 解析，再以 owner/researcher 调用 `POST /document-assets/{id}/revalidate {"parse_id":"已发布解析ID"}`。系统追加不可变的可读性证明，状态变为 `READABILITY_REVALIDATED`；该操作不补造原始 URL、服务器长度或过去的获取时间，来源覆盖仍为 `LEGACY_INCOMPLETE`，原登记记录保持不变。再验证目前为 API 操作。

真实取材验证文件为 `inputs/qlib-README.md` 和 `inputs/qlib-LICENSE`，原始仓库与提交见 `inputs/connector-provenance.json`。版权与 MIT 许可文本随材料保留；许可不延伸到文档链接的论文、数据或其他仓库。本系统没有执行下载内容中的代码或命令。

`inputs/public_document_replay.py` 使用真实文件、显式模拟 HTTP、实际本地文件校验/解析/证据入库，最终保留 NEEDS_EVIDENCE。它既不是公网下载验收，也不是论文复现或策略盈利证据。
