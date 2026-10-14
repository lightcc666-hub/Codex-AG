# CONT37 元数据历史语义复核

独立QA `/root/final_qa`，仅准备验收；没有执行最终五份读回或提前PASS。

根RELEASE是当前候选元数据，而非不可改写历史账本。README当前标题v0.37与现行版本说明一致，v0.17发布契约已明订VERSION/RELEASE/CHANGELOG标记当前版本，原始交付元数据另存docs/releases/original-delivered-RELEASE.json。release_packages要求VERSION、RELEASE.version和包application_version一致。因此更新当前版本、源码摘要和证据指针必要且不覆盖历史。

`metadata-diff.json`保存当前v37与planning/RELEASE-v36-before-update.json逐字段差异。已实际核saved_v36与固定基线c6092bc354a9ed47d51cd29aebe939c3c436350a的RELEASE语义相同，原始交付副本与基线逐字节相同。变化限于当前版本、时间、父提交、318源码/清单/说明/检查入口，新增文档安全诊断与队列摘要能力范围，schema读取写入从4→5迁移候选变为5→5无迁移；不是删除旧恢复能力或把历史失败改写为成功。

verification_status继续SEE_FINAL_ACCEPTANCE_EVIDENCE，并明确自身不声称通过；backend只指最终冻结后一次完整记录，历史失败由独立清单保留。234条计数17/185/27/5、whole_prd_complete=false、live_enabled=false、Windows未验、真实前向0保持。E052/E045均仍partial。真实SQLite页上限与合成分类异常分开，不称宿主磁盘满；隐藏JSON负载移除不等于确证v36时钟超时根因或硬时延保障。

五份最终labels为final-build/frontend/package/browser/backend，必须实际执行证据齐备且绑定同一冻结源码、锁、显式元数据与包字节后才可PASS。预期2327仅作为读回核验数，不宣称已经运行。旧v34/v35/v36/v37已登记失败原件均在最终脚本中逐一核SHA，最终不得并集拼接通过。
