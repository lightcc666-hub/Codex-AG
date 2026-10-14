# CONT37 实际发现与修正

- root初次apply_patch在相似validate_lease上下文把诊断检查放到heartbeat；立即静态逐行复核发现并移至complete，尚未执行测试或服务。不隐写成已测缺陷。
- 浏览器有界诊断第一轮实际12秒断言FAIL，第二轮PASS但回传延时不等于严格12秒响应保证，原始证据按CONT37独立保存，待诊断报告。
- 独立首轮38通过1失败：携带诊断但error仅空白被接受为FAILED。只在新诊断分支补非空白校验，拒绝不修改终态/事件；保留首轮原日志，修复验收另存。
- 首次实际容量两项：1通过1失败。首项合成单段约32万字节超出既有10万字节解析上限，实际job.error为ValueError: PARAGRAPH_TOO_LARGE，未触发SQLite容量限制（limits/native均空），不能计作容量证据。仅缩小夹具至既有段落上限内，保留原失败和原业务校验；business事务实际FULL及回滚项已通过，后续两项重验另存。

最终状态：空白error上下文修正及容量夹具修正均包含于最终冻结单次完整2327通过。原有界时钟两次诊断及修正后单次验收详见review/clock-diagnosis.md、review/clock-postfix.md；最终浏览器原CONT33断言也通过，但旧超时唯一根因仍未确定。全部原失败已按SHA保留，未降低解析上限或原时钟12秒断言。
