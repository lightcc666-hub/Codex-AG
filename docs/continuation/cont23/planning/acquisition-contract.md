# CONT23 acquisition contract v1

冻结范围：R16原件获取。R23仍partial。所有写操作使用现有角色/幂等中间件；owner/researcher可提交，worker仅通过现有围栏发布。URL/正文不执行，不调用模型。

## API

1. `POST /api/v1/research-items/{item_id}/acquisition-versions` →201。
   JSON `{version, source, url, asset_kind, license, rights_basis, license_url?}`。
   `source`复用connector枚举；`asset_kind`为`PDF`或`MARKDOWN`；version非空≤200；rights_basis非空≤4000；license显式已允许许可证（未知/禁止409）。服务器绑定该item最新真实source_record ID/hash，返回完整远程version对象，id供后续使用。仅元数据登记，不伪造正文/sha；同item/version同定义返回原对象，冲突409。MARKDOWN仅github/raw.githubusercontent.com/{owner}/{repo}/{40hexcommit}/{path}.md，license=MIT，同repo/commit的LICENSE或LICENSE.txt；必须匹配已登记item仓库URL。PDF继续使用现有asset host白名单。
2. `POST /api/v1/research-versions/{id}/downloads` JSON `{}` →202，`{job_id,document_task_id,...job}`。仅已登记远程版本；无许可409且0请求，未启用远程409。不接受前端传status/path/新URL。固定最大PDF5MiB、markdown2MiB、请求预算≤5、60秒；不自动翻译。
3. `GET /api/v1/research-versions/{id}/assets` → `{items:[asset...]}`，仅返回关联job成功、发布journal成功且字节sha正确的原件；资产包括id/version_id/path/content_type/sha256/size_bytes/source provenance/verification/job_id。
4. 复用`POST /document-jobs/parse {version_id,asset_id,max_pages?}`和现有结果读取。markdown按UTF8段落解析，页面不得称译文。PDF扫描件可显示NEEDS_OCR，不伪造提取文本。

所有版本登记来源记录是已有catalog的真实行；纯手工元数据仍明确用户声明，不伪称来源API验证。若加入搜索结果选中导入，仅使用服务器已存search结果索引并显式选择，另行补充接口，当前UI不依赖它。

## Worker/publication

新module `library_acquisition`：`router`, `init_db(var_dir)`, `execute_download(payload,var_dir)`, `publish_download(payload,result,var_dir)`。payload沿用document_task ID。
下载执行在事务外：临时字节→大小/MIME/头尾及受限PDF结构解析或UTF8markdown核验→原子内容寻址文件→完整清单。下载器校验before/after hash，MARKDOWN先获取同commit MIT LICENSE并保留其字节/sha快照，不接受仅客户端license字段为已核验许可。
publisher重新读取version/source绑定及rights，验证任务/result/清单/资产sha一致，stage_json owner_kind=`document_asset`，在catalog写pending reference；只有既有complete围栏接受且job SUCCEEDED并journal发布后可读。不能因磁盘存在而对外成功。
root接点：main注册router+init/handler；jobs document_download加入bind_after_commit；artifact_publication.DOMAIN_TARGETS新增document_asset→(research_catalog.sqlite,document_asset,data)。owner resolver由本module注册。

失败/恢复：不实现Range续传，明确resume_supported=false，丢弃未完整临时文件后干净重取。网络中断/格式失败不生成成功asset；旧worker不发布；同版本同sha仅一个逻辑document_asset，重试复核前次暂存内容与来源不覆盖。已发布不同字节要求新版本，不静默替换。原失败job与请求证据保留；不宣称退款。

验收：模块至少正常链、恶意输入/许可/格式、重试/围栏/冻结引用三轮；独立review补充金样，root执行真实免费公开source与浏览器。真实网络失败不得换fixture宣称成功；全PRD、AI翻译、策略有效性与实盘均不因此完成。

## 实施补充（2026-10-10）

- `EvidenceCreate`增加可选`parse_id`；只接受已成功发布、同version、原件SHA仍正确的解析结果，返回`parse_result_sha256/source_asset_id/offset_basis=PARSED_TEXT`。用于人工中文证据评审，不新增自动译文能力。
- 手工PDF上传同样执行受限可读性检查；网络URL/服务端长度明确null，`evidence_mode=USER_PROVIDED_BYTES`，不伪造网络来源核验。加密/结构损坏在上传阶段422。已登记远程版本拒绝手工PDF或手工正文覆盖。
- 失败/取消且无正式资产时，再次明确提交downloads创建新job并保留旧失败任务。成功或活动任务返回原job。已暂存同task原件在租约恢复时复用登记receipt，不重新网络请求；不开放无围栏的完成写入。
- PDF许可快照标记`USER_ASSERTION_UNVERIFIED`。Markdown同commit MIT完整规范正文核验，只对所选文件范围作有限来源确认；保留请求证据中的SYNTHETIC_FIXTURE，不以真实文档字节冒充真实HTTP成功。
- R23搜索选中导入未在本切片新增；原connector搜索及手工元数据导入继续可用。PDF不接受未实现的附加license_url；登记URL禁止凭证查询参数。

## 历史原件再验证
+
+旧`document_asset`缺获取字段或仅`MAGIC_VALIDATED`时，读取及重复上传回执投影为`LEGACY_UNVERIFIED`；`provenance_coverage.missing_fields`列出缺项，无法还原的URL/声明长度等返回null，原历史行不写回、不补造来源。
+
+已有`document-jobs/parse`对该明确asset实际完成后，owner/researcher可`POST /document-assets/{asset_id}/revalidate {parse_id}`。只有已发布PDF解析同时匹配asset ID、version、path、字节SHA、有效页数和可读状态才接受，缺asset ID的旧解析不得猜测归属。追加不可修改/删除的`document_asset_attestation`，绑定原始记录摘要、原件字节、解析结果摘要、验证时间与验证器版本。响应及后续列表/重复上传投影为`READABILITY_REVALIDATED`，并附attestation；历史网络来源仍明确UNKNOWN，验证范围仅READABILITY_ONLY。
+
+不在列表读取时启动解析，不新增后台任务。原登记、字节或已发布解析变化后，验证投影拒绝返回有效状态。此机制修补可读性准入，不宣称已经恢复未知的历史网络事实。
