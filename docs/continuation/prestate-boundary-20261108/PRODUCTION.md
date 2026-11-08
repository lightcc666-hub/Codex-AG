# 最小生产接线审查：仍未启用

审查基线 `265de1a26a033b52310565b5733e1076ac779d02`。本轮新原型没有加入应用导入、schema或配置枚举。参考库的本地登记、固定fence=1、独立8 MiB额度与真实运行所有权不同；长程参考测试不能替代以下验收。

| 接点 | 当前实现证据 | 最小新合同要求与未证明风险 |
| --- | --- | --- |
| `security.py` / RuntimeWriter / `shadow_runtime.create_strategy` | 影子写请求要求实际owner角色令牌；执行所有权含writer_sessions、process_session、pid、startup_binding；配置枚举目前不含新合同 | 仅新受管Linux合成BACKFILL/IN_PROCESS账户，默认不选。必须从真实请求与预约取得身份，不导入原型fixture控制器；不迁移旧账户。未知模式拒绝，真实输入仍拒绝 |
| `shadow_inputs.scope/reserved_hash/load` 与 runtime预约 | 输入绑定真实run/fence/operation、execution_owner和快照；`load`重查RUNNING、围栏与来源 | 父提交必须来自相同账户/策略/合同且属于当前完成日期，完整认证后才能投影。摘要应绑定实际计算输入及代码身份；不能把投影state hash当完整state hash。输入任务与输出结果须分开，禁止预知结果授权 |
| `advance` / `recover_gap_day` 两处发表事务 | 发表前重新核查owner/fence、暂停、前态、时钟及全部来源；输入link、策略state、日记录和事件共同提交 | 新结果块/清单、完整SHA/state SHA/public SHA、输入收据、日引用和head须在同一业务事务内提交；继续完整账本/成交前缀校验。任一缺段、来源撤回、过期围栏或预算不足须回滚全部发表；不能先更新state后补档案 |
| `shadow_inputs.link` / `shadow_result_archive` | UNIQUE完整结果先经2 MiB编码；CAS_RESULT_AUDIT_V1只与内联结果对照，仍是副本 | 另一个明确版本的权威结果合同，不能删除内联字段后把现有副本当权威，不能全局提高旧限额。新受限总量/段量与完整重建须贯通，不允许缺档时回退内联或副本 |
| `shadow_packed_inputs.shared_capacity/require_capacity` | 四种主档与CAS审计副本共同计入全库64次/16 MiB；待首次会话及失败尝试不释放 | 所有旧写者与新写者在同一事务看见新合同费用。账户上下文、输入/父引用、结果块/清单及预留收据全部计量，跨版本竞争验证；不能搬入参考库8 MiB作为额外池。页/索引/journal及派生响应另有实际资源边界 |
| `_public_run` / `check_history` / UNIQUE `_public/_node` / `strategy` | 直接依赖内联public/full state与既有事件摘要 | 一个按可信策略配置分派的认证读取入口，贯通详情/列表、祖先、当前state。未知版本、错父、跨账户、缺段、摘要错均拒绝；禁止从不可信引用前缀选择解析器 |
| 报告/健康/缓存/导出 | 健康、`_records`、报告取完整state/public；security缓存重放调用verify_cached_run/recovery/report；response_payloads另存完整HTTP响应；paper_recovery_bundle依赖内联结果 | 新报告、健康及缓存重放必须验证权威结果，不能以派生文件证明源有效。响应发布失败时不得重派已提交任务；缓存空间不能假称已包含在CAS逻辑额度。旧bundle须明确拒绝新合同，或另做版本化完整读取证明 |
| `shadow_sessions.committed_anchor` / `shadow_retry` | checkpoint直接比较state.engine_result；恢复还要求监督会话、存储/控制锚、原任务与原输入 | 首个新合同显式拒绝SESSION及重试/旧导出，不能暗中复用旧checkpoint。正常跨进程查询不等于恢复，未知RUNNING继续阻断；将来恢复需独立证明原子消费、进程树退出、状态连续与用户授权 |

还有一项不能从参考性能推定的条件：生产IN_PROCESS日任务目前有45秒租约，参考合同采用180秒工作检查点；来源/治理、输入父链、发表重核与HTTP派生开销也不同。必须在实际应用链测量预约至发表的期限及锁占用，不能因参考测试通过就延长租约、跳过核验或允许超时接管。

最小有用开发包应完整覆盖：真实受管预约 → 认证父结果/投影 → 独立格式大结果原子发表 → 新进程可信读取 → 下一日与缺日 → 报告/缓存/健康，并明确拒绝未接的SESSION/恢复/旧导出。验收包含真实API权限、来源撤回、共享额度竞争、提交中断、缺段/错父、响应丢失和旧版本兼容。

本轮选择先完成容量与审计证据，没有足够实际应用端到端证据宣布上述包闭合，因此不新增生产模式或仅上线存储壳。这个缺口是可继续开发的集成工作，不需要等待供应商账户；真实行情授权、Windows原生和实盘仍另行受限。

本轮实测进一步增加了明确前置项：500历史第60次在引用工作预算处停止（1628次需求，1608上限），650历史第32次超过紧凑输入2MiB。当前合同尚不能完成本场景60次，更不能直接接生产。可先评估在同一受限读事务内复用已经认证的head解析结果，不能跨请求缓存可变事实或跳过发表前完整重核。即使省18次，仍需1610次，不能预称该优化已解决60次；本轮未实施，也未调整计数口径或限额。
