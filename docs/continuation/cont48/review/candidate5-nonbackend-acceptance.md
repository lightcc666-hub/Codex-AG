# 候选 5 有限非后端验收独审

结论：已执行的非后端门禁通过；整体发布仍 BLOCKED，不是最终同源全量验收通过。本次仅只读核验与新增本报告，没有启动测试、服务或修改冻结文件。

当前 source 为 `d4acf60826949fa1cf0f92ff00e2ce8fa7e45868979008cbe5b608e50c24075a`。独立重新计算 `planning/final-source.json` 全部 428 个文件 SHA 均匹配。候选 5 preflight 4 passed、frontend 40 passed/0 fail/0 skip、build exit 0、完整 browser exit 0、I4 bound-account PASS，记录均绑定此 source。preflight/build/frontend/browser 原始日志 SHA 逐个匹配各自 JSON；build/frontend/browser 和修复包 coordinator 的全部 payload_inputs 实际字节匹配，source/payload/history unchanged 为 true。

I4 候选 5 实际 04:29:40–04:29:44 完成，独立验收 harness 保留真实部分成交、重复成交不改变、人工退出后拒新 consume 的断言及结果。完整 native/integration 验证成功，report_count=2；手工现金/费用/FIFO 黄金沿用已审独立金额口径。只证明合成 LOCAL_SIM 绑定到成交/费用/部分退出/月报链，不证明真实前向、所有公司行为/负债组合或完整月度收益。

## 隔离包失败与纠正

首轮 `candidate-5/round-4/package` 实际 FAIL，04:37:46 结束：首项 RULE_BASELINE unified 返回 `NOT_RUN / RESOURCE_OR_ENVIRONMENT_DIFFERENCE`，cases=[]。旧 CONT46 输入内部代码 identity 与当前包不同，守卫正确拒绝；该失败和其日志保留，不转换为 PASS。

纠正使用当前源码真实认证 API 重新导出 15 个同类黄金输入，加本次完整浏览器实际账户、月度历史和研究集成 3 个输入。核查 `trusted-package-inputs-repair1.json`：18 个 named cases 完整，所有 expected digest 与导出信封一致；21 个 retained-file 与 29 个 browser-evidence SHA 全部实际匹配。账户/月报/集成锚分别来自独立认证导出响应或 UI，原 harness 对账户/binding/摘要/来源的绑定未放宽。旧 exporter 逻辑在独立新 runtime/OUT 使用，不编辑旧 bundle identity。

`candidate-5-package-repair1/round-4/package/package-result.json` 实际 PASS，04:40:22 完成，18 cases/260 payload；18 个 result 文件 SHA 全部独立复算匹配。实际 zip `/workspace/cont48-candidate5-package-repair1.zip` SHA 为 `d7ec49b2e404a989e8d11f09ba169f238071f4594daa9965a8cef26e12b872e4`，与收据一致。仅隔离源码包与离线 CLI，复用既有锁定环境；不声称新依赖安装、真实升级迁移或备份恢复在该包门禁执行。

## 历史与后端作用域

独立逐字节核查 retained-failed-attempt1 447 项、retained-candidate2 476 项、retained-candidate3 618 项，全部仍匹配（清单可重叠，数量不相加为独立文件数）。原失败、候选 2 的 2806 后端通过均保留。

`source-applicability.json` 中全部 291 个后端/services/packages/tests SHA 独立匹配当前文件及候选 2 保存清单。候选 2→5 记录源码差异只有 styles.css 与 cont48-browser.cjs，依赖锁不变，支持“后端逻辑未改”的有限技术结论。注意其中 `candidate2_pinned_payload_comparison.RELEASE.json.current` 是早期候选比较快照，不是候选 5 当前根元数据 SHA；当前根元数据应以候选 5 实际门禁 coordinator 的 payload_inputs 为准，已重新核查匹配。不得把该旧字段称为当前全部 payload 不变证明。

发布契约 `planning/task-contract.json` 明定 `One final same-source full applicable backend run`；当前 RELEASE 的同源完整后端约定未变。候选 2 的 2806 是历史已测结果，不是候选 5 新同源单次全集。若要改用分作用域证据，需要明确变更验收契约；本独审不擅自批准变更或下调门槛。

容量记录 `candidate-5/remaining-capacity.json`：现余 5,325,422,592 B，剩余预算 7,247,757,312 B，差 1,922,334,720 B；6 GiB 启动门槛/5.5 GiB 后端估计/每挂载 .5 GiB reserve 未降低。候选 5 最终 backend 未启动，无新增删除授权。整体 BLOCKED_FINAL_SAME_SOURCE_BACKEND_CONTRACT。

234 条范围仍为 19/185/26/4；外部资格 UNKNOWN、Windows 未验、真实前向 0、实盘关闭。历史 v44 完整运行归档已在环境恢复中缺失的限制继续存在，不以日志或清单冒称可恢复备份。
