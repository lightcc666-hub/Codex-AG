# CONT23 独立核心验收

判定：PASS，限 R16 文件获取软件契约及本次共享发布接线。复核者 /root/cont18_review，不是生产代码作者。本结论不代替全量发布、暂存目录或 Git 远端验收。

最终源码：210 文件，SHA-256 `0e4a8dce57e16fbe99a66a7390ad9dde7e8dcce4be8d06e7470adf4294185329`。逐文件实际重新计算与 `planning/final-source.json` 一致。源码未修改。独立实际执行 `review/evidence/round-3/independent-final-source.json`：25 项独立测试加 4 项发布清单回归，共 29 PASS，pytest 12.66 秒，wrapper 13.708 秒；记录绑定同一源码身份及两个真实材料输入摘要。单个依赖弃用警告不影响断言。

## R16 逐句审核

PRD.md:597：

> RQ-R16：文件获取。 每个资产至少记录原始URL、最终URL、内容类型、服务端长度、实际长度、SHA-256、获取时间、来源记录ID、许可快照、文件版本及下载器版本。下载先写临时文件，完成后检测文件魔数、长度上限和内容可读性，再原子发布至内容寻址目录。返回200但实为登录HTML、验证码页或错误JSON时不得生成“已下载PDF”。服务器支持Range且版本校验一致时允许续传，不支持时丢弃不完整临时文件重新获取。

1. 资产记录：新远程路径冻结来源记录和获取配方，保留请求/最终 URL、声明/实际长度、MIME、字节 SHA、时间、来源 ID、许可快照、文件版本和下载器版本。固定提交 Markdown 同时绑定同提交 MIT LICENSE 字节与摘要。PDF许可为明确用户声明，不能称独立法律核验。新手工字节导入明确网络 URL/服务端长度为 null、USER_PROVIDED_BYTES/source_identity_verified=false，未伪造网络来源。
2. 临时验证与发布：内容写入临时文件后执行大小/类型/PDF头尾及受限子进程真实结构可读性检查，再原子链接到内容寻址目录。Markdown 使用限定 MIME/严格 UTF-8 检查，不作为 PDF 或可执行代码。发布再次校验任务、配方、来源记录、清单、字节及类型；正式可读状态受既有 lease/fence 和发布日志约束。独立注入领域暂存后业务提交失败，已验证资产保持隐藏，恢复复用同字节且不再次请求网络。
3. 伪内容：独立实际验证 200 登录 HTML、只有 PDF 魔数与 EOF 的假结构、长度不符、非法 UTF-8/NUL 均不能成为成功资产。混合公私 DNS、元数据跳转和许可未知在网络或第二跳之前拒绝。角色权限与排队后来源篡改同样有独立测试。
4. 失败重取：明确 resume_supported=false、DISCARD_AND_REFETCH。FAILED 历史任务保留，新请求创建新尝试；成功及活动任务去重，过期围栏不能发布。未实现 Range，不将完整重新获取冒称字节续传；原条款“允许续传”不要求强制启用 Range。

## 历史兼容与外部边界

旧 MAGIC_VALIDATED 资产不会被默认为完整验证：读回统一 LEGACY_UNVERIFIED，缺失值显式 null/UNKNOWN，provenance_coverage=LEGACY_INCOMPLETE。重验证只消费真实已发布、同原件/版本/字节绑定的 PDF 解析，追加不可变 READABILITY_ONLY attestation；历史行及字节不改，重复上传保持同一投影。独立测试实际走本地 PDF 子进程解析、发布、重验证，核对原始行字符串/字节未变和 SHA 绑定；同版本文本解析不能代替 PDF，worker 不可提交。READABILITY_REVALIDATED 只代表可读性，不把未知网络来源改为已证实。软件可管理旧资产的未验证状态和显式重验证，不宣称已有历史集合都已迁移完成。

实际固定材料为 microsoft/qlib 提交 `54355232463878d2eebb91fe0ee5fa7fa1f5976c` 的 README/LICENSE，来自授权 GitHub 连接器；独立测试传输为 MockTransport，证据明确 SYNTHETIC_FIXTURE。真实材料字节不等于产品公网连接成功。`inputs/network-observations.json` 记录 executor 公网代理 403；LIVE_REQUEST 仍未成功验证。未执行第三方代码，无密钥创建、购买、实盘或真人翻译验收。

据此支持 R16 按文件获取的软件要求验收并记录上述历史兼容边界；不能据此升级核心来源真实接入 R02/R04、资料全链 R23、完整复现 R56 或全项目验收。先前独立夹具失败记录保留，修正了段落键及统一错误信封假设，未降低业务判断。全量后端、前端、浏览器、隔离与发布审查使用后续独立 release-acceptance，不追溯修改本核心记录。
