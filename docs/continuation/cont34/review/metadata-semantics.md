# RELEASE.json 历史语义独立审查

状态：只读审查完成，当前元数据存在待修一致性问题；不是发布通过。审查基线 HEAD `37517f3b1fdeaa394640af78816ec48ebd8c3a66`，当前工作区为CONT34候选。没有改实现、元数据或运行服务。

## 结论

根 `RELEASE.json` 的既有契约是**当前候选/版本的可更新元数据**，不是只允许追加的历史账本。更新其version为0.34与VERSION一致是合法且必要的，不等于删除0.33历史。应保留原始交付副本、既有git提交、版本说明与原执行记录；不能把旧失败记录改写成通过。

但只改version而保留旧版指针/通过状态不够：当前内容存在CONT33链接与提前成功状态，需要在最终验证前修正并冻结。修正会改变包内字节及metadata输入摘要，最终包与完整后端必须使用修正后同一组文件。

## 具体依据

1. `docs/releases/v0.17.0-rc.1.md`“安装与版本管理”明确写明：VERSION、RELEASE.json、CHANGELOG.md标记当前版本；不可变提交SHA锁定复现；原始根RELEASE另存 `docs/releases/original-delivered-RELEASE.json`。
2. README首行当前候选为v0.34并指向v0.34说明；CONT-02段明确原始RELEASE保存在上述独立路径，历史docs/evidence不能替代本次证据。其末尾“当前版本验证…cont17”是旧CONT-02段中的过时说法，不能当作冻结根RELEASE为v17的规定；建议标明该句同属历史段，避免读者误解。
3. `git log -- RELEASE.json` 最近连续记录f292778(v33)、16b3c57(v32)、81177f0(v31)、2cdd1e0(v30)、25ed9b7(v29)。`git show HEAD:RELEASE.json`保留完整v33元数据，证明此前一直按发布递增更新根文件。
4. `git log -- docs/releases/original-delivered-RELEASE.json`仅见39ab643(v17)建立历史副本；本轮没有理由改写该副本。
5. `scripts/release_packages.py`将VERSION与RELEASE.json列为包必需文件；`_content`要求VERSION文本、RELEASE.version和manifest.application_version相等，否则VERSION_MISMATCH。这是当前实际包契约，并不验证release_notes、source_inventory或verification_status语义，故这些字段还需要人工独立审查。

## 当前发现（需root修正）

| 字段/记录 | 当前读取值 | 问题与要求 |
|---|---|---|
| version | 0.34.0-rc.1 | 正确方向，应与最终VERSION/包manifest保持一致 |
| source_inventory | docs/continuation/cont33/planning/final-source.json | 指向旧版287文件记录，与当前296文件源码摘要不一致；应指向CONT34实际冻结清单 |
| release_notes | docs/releases/v0.33.0-rc.1.md | 与当前version不一致，应指向实际CONT34说明 |
| verification_status | ENGINEERING_REGRESSION_PASSED | 当前最终一次完整后端尚未按用户门禁重新执行、浏览器还有失败，不能保留提前通过；改为诚实待验状态或固定引用最终证据，不提前写通过 |
| checks.backend_evidence | 旧full与targeted2记录 | 两份应保留历史，但不满足用户新增“修正后一次完整后端”门禁；最终需列新单次完整记录，并清楚区分历史失败/补验 |
| 旧包/定向metadata摘要 | 旧RELEASE字节 | 当前上述修正后必然过期，应保留历史但不作为最终包证据 |

既有recovery_scope、training_cost_scope、document_recovery_scope、queue_clock_scope是累积产品能力范围，不因版本升级必然删除；若仍实际成立可保留。requirements状态17/184/28/5、whole_prd_complete=false、live_enabled=false应保持，不因工程验收扩大。

## 用户新增门禁优先

先前独立建议允许2170+2覆盖并集，只是当时的风险建议。用户现明确不接受合并替代最终全量，因此该建议被新门禁取代：保留全量2170通过/2失败与定向2通过原证据，修正所有源码/metadata并冻结后，重新执行一次完整后端，再按实际结果决定验收。不可用旧建议绕过用户要求。

推荐最终顺序：修正metadata真实含义与当前链接；冻结包内README/Plan/RELEASE/VERSION及源码；记录其摘要；运行单次完整后端和最终浏览器/包演练；只在包外追加最终证据审查，避免通过后又改包内metadata形成循环。若RELEASE必须保留PENDING，可明确定义为打包时状态并链接包外最终验收，不把它当最终成功状态。


## 修正后只读复核

root已修正CONT34 source_inventory和v0.34 release_notes，verification_status改为SEE_FINAL_ACCEPTANCE_EVIDENCE并声明非通过结论；当前full入口与historical attempts分开，README旧版本句标为历史。上述语义问题关闭。实际新包190payload与当前字节一致，详见metadata-final-readback.json。最终单次完整后端尚待运行，未批准用历史union替代。
