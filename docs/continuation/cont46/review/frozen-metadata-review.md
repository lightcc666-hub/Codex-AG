# CONT46 冻结源码与元数据独立复核

审查者 `/root/campaign_review`；只读复核实际源码、Git 历史和已有验证记录，未启动测试或服务，未改产品及根元数据。

实际重算 395 个源码文件，与冻结清单逐文件一致；聚合 SHA256 为 `81eba75d11ea00f84f39f1328bb72ed4bcd9b58726044fc535e5f280194ecdef`。RELEASE.json 的 source_files/source_sha256、VERSION `0.46.0-rc.1` 与清单一致。

`RELEASE-v45-before-update.json` 与父提交 `63b9734f79ed0f108b152bd88b83ad9139fe3298:RELEASE.json` 字节完全相同；其 SHA 与 metadata-history-audit 一致。此次恰更新审计列出的 10 个当前指针字段，新增 `shared_campaign_scope`，其余 v45 字段保留。原始交付 RELEASE 历史、两份依赖锁、234 项 JSON/CSV 与父提交逐字节一致，没有用当前候选覆盖历史证据。

README/Plan 的现行 CONT46 说明与发布契约一致：仅同数据内容及标签期限下 COMPARISON/WF DEVELOPMENT 共享预算，完整成员清单先绑定、取消失败占用不退，名义统计不作显著性授权；整个 Q20/S1/PRD 仍部分完成。`verification_status=SEE_FINAL_ACCEPTANCE_EVIDENCE` 明确指向待独立验收的外部记录，不提前声称通过。实盘 false、真实前向 0、Windows false 保留；234 条为 19 implemented / 185 partial / 26 not_implemented / 4 blocked。

已实际读取并用 check_record 核对 final-build、final-frontend、final-collection：均 exit 0、同一冻结 SHA、四份根元数据输入 SHA 一致。前端日志为 **33 passed**；collection **2698** 是收集数，不能称为后端通过数。此审查时完整后端与隔离包尚未启动。

原 final 浏览器因助手对无时间历史暂停的时序判断不确定而中断；不是经核实的新用户暂停，也不是正常通过。其验证 exit -2、协调器 exit 254，67 份现存证据文件 SHA 保存于 `review/interrupted-final-browser-preservation.json`，不删除或改写。最终完整浏览器必须使用 `evidence/resumed/round-4` 单次结果；不拼接旧脚本与新脚本替代完整验证。

`final-readback.py` 已明确采用 resumed 浏览器目录、final 后端/包目录，并检查旧中断证据 SHA、33 项前端及冻结六份输入。脚本仅准备/修改，尚未执行最终验收。结论：源码/元数据冻结一致，历史语义保留；等待最终完整验证后再决定交付验收。
