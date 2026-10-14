# CONT42 缺陷与保留证据

原始四个失败命令记录及SHA见planning/retained-development-failures.json，不拼接成功子集代替最终全集。

- 前端作者测试初次引用未直接安装的esbuild失败；改用既有typescript转译测试，无新增依赖。最终前端14项覆盖修正后的代码。
- 独立治理测试两次契约误期：HTTP全局error.code并非detail；创建响应与GET外层created_at不同，但不可变内容/id/hash相同。修正测试接口读取，未改变历史内容一致性断言，原失败保留，不称产品缺陷。
- 归因静审收紧初始ACTION_RECORD跨日例外、权益登记证券/数量绑定及未来日期拒绝；首次新增反例前已修，不能虚构旧版实测失败。独立金额黄金、股份守恒与恶意时间例均纳入最终全集。
- 首次实际浏览器在第二次编辑政策理由超时。原因是Field嵌套label匹配包含已填textarea内容；独立静态DOM复现，产品增加显式aria-label，原浏览器断言及超时未改。修后完整8流程实际通过。日志、截图、静态DOM诊断保留。
- 最终门禁脚本向verify --data-input传绝对路径，被safe_path拒绝；隔离重建尚未启动，也未启动后端。保留final-gates-initial-retained.py和round-4/prelaunch-path-error.json；只改docs脚本为相对路径并从未执行门禁继续，不改冻结产品/根payload，不重跑已通过构建/前端。

CONT34原2170通过2失败及两项定向修复证据SHA逐项保留，见planning/retained-historical-evidence.json；CONT41元数据原件与已完成全集、私有历史均保留。当前元数据遵循当前候选manifest语义，旧字段能力范围保留；最终验收结论由外部验收证据提供，不回写元数据制造通过。

既有非停线警告：Starlette/AnyIO弃用提示和Vite大chunk提示，不涉及此次账务与权限通过判断。最终验收未完成前不宣称版本PASS。

## 完整浏览器集成中的夹具身份冲突

首个冻结源51d593bf…的完整browser在前16脚本通过后，新CONT42脚本创建计划被DATASET_REVOKED拒绝。它复制了cont16自著夹具的source/reference/rows，命中同内容身份；前一个旧脚本已正常撤回该对象。是测试夹具隔离缺口，生产撤回守卫正确，不恢复旧记录或放宽准入。

只修改新脚本的自著来源和reference版本身份，产品源码/断言不变。随后在同一新运行目录串行旧walkforward-portfolio（包含撤回）→新报告脚本，13实际流程通过25.571秒。原347源冻结、根metadata及完整round4证据保存在planning/attempt1-retained和evidence/round-4-attempt1-retained，原ZIP不删除；最终候选采用candidate2工程包。后端全集在第一次候选中从未启动。

最终冻结源0106571b7eb9f5134f2fb0c777e8dc236ec86386cd87813c20f245cf96d174dc，仍347文件；最终所有适用门禁针对新冻结重新执行，不拼接旧成功结果。当前保留5个失败命令记录，加1个verifier启动前参数错误。原“4个失败”描述为第一次冻结时点事实，manifest已追加完整browser失败。


## 第三候选：保留完整失败并重跑全集

第二候选完整后端2495通过、1失败，唯一失败是旧独立发布测试的精确浏览器脚本清单遗漏新增CONT42脚本。独立复核仅在正确顺序新增该清单条目，原顺序、清理与脱敏断言全部保留；定向该文件4通过。原完整日志/JUnit与第二候选包保留于round-4-attempt2-retained，失败索引现为6条。第三候选重新冻结源码和根元数据，六项最终门禁从头运行，最终后端必须单次完整通过，不拼接2495与4项结果。


## 第三候选运行环境耗尽及原件保留

第三候选完整后端2315通过、4失败、177错误；181项失败/错误均明确为/tmp分区耗尽，日志和JUnit保留于round-4-attempt3-disk-full-retained。原pytest-114完整目录迁移至/workspace保留，78487文件逐项摘要一致；不删除旧工作区。终端沙箱也曾同因ENOSPC启动失败，迁移释放空间后恢复。源码及四个根发布文件不改；在/workspace专用TMPDIR和新basetemp重跑完整后端，前五门禁同一冻结不拼接不同源码。最终仍须单次2496项全部通过。
