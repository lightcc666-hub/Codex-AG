# CONT22 冻结源码独立核心验收

**结论：PASS，限本轮资料评分、版本化接入说明和有界研究采用治理的软件范围。** 审核者 `/root/cont18_review`，非生产实现作者。最终源码 `21b6341ab2534df3fb98f6071e08ce0183b1b02e5f6c7b013b5f89187e3f4f5c`，205 文件，13 项变更。已逐文件重新计算摘要并核对 `planning/final-source.json`、`source-ownership.json` 与独立测试记录一致。

## 实际冻结验证

所有下列运行记录的 source_sha256 均等于上述冻结身份，exit_code 为0；独立复核日志字节与各记录 log_sha256 一致。

| 范围 | 实际结果 | 证据 |
|---|---|---|
| 独立黄金/对抗及发布生命周期回归 | 27+4=31 PASS；pytest20.38秒，wrapper21.808秒 | `review/evidence/round-3/independent-final-source.json` |
| 完整后端 | 1424 PASS；pytest331.71秒，wrapper332.877秒 | `evidence/round-3/full-backend.json`、同目录JUnit XML |
| 前端单测及构建 | 10 PASS；构建PASS | `evidence/round-3/frontend-unit-final.json`、`frontend-build-final.json` |
| 受管理浏览器流程 | 22脚本全部PASS，22份summary共99个记录流程，249.211秒 | `evidence/round-4/managed-browser.json`、`browser/*summary.json` |
| 实际隔离源码回放 | 214 PASS；pytest75.24秒，wrapper76.916秒 | `evidence/round-4/isolated-replay.json`、`isolated-restore-check.json` |

独立读取完整JUnit确认1424用例中包含27项本轮独立测试且无失败/错误。浏览器99个记录流程包含沿用的2组API流程，并非99个纯UI场景。`lifecycle-managed.json` 末项记录 process_record_removed=true、api_port_closed=true；停止后的diagnose exit1表示无运行实例，不是浏览器失败。

隔离回放在 `/workspace/cont22-isolated-restore` 的205份相同源码与新测试运行目录执行，复用CONT17已安装的锁定依赖，**不是本次新安装、Windows或真实行情验收**。补丁记录 `patch-check.json` 表明基于v21提交实际git apply后205文件匹配；补丁SHA `6270683ee2730469942aa53a4117bbd62d065c16d9f8bf41283f152b92b8405c`。

原件权威SHA256：`e0f5aeb5821051bc9a2ad3e7f2602b86a56b862698ae852b858d949cf53dfa1e`，与source-ownership及patch-check一致；无重新打包覆盖原交付ZIP。

## 独立业务判断

- R37：未知原因、null与零、固定权重区间/覆盖率、不得上界晋级和UI显示均已覆盖。手算黄金含[29,74]/55%、全部未知[0,100]/0、全部零[0,0]/100%。真实历史JSON经HTTP读回不补造缺失原因，数据库原字节保留。
- R49：所有条款字段、固定原文证据、独立适配假设、不可变版本及实际并发CAS通过。正式资料采用入口必须引用卡；评分只是SHORTLIST_ELIGIBLE_DRAFT，旧研究提案只是草稿，没有查到其他正式资料短名单入口绕过卡。该条不要求完成Qlib运行或自动生成卡，不借此关闭R38/R50。
- R53：实际MODEL/PORTFOLIO实现绑定、真实已发表比较、申请/角色审核、禁止自批、当前拒绝状态覆盖及历史保留已测；整条仍partial，工程指标比较和其余组件批准路径缺失，影子/实盘请求仅阻塞。

未运行模型不能挪用另一模型的实际比较；owner创建卡不能经researcher代提交再由owner批准。请求后原文证据或比较文件变化阻断且无半审批记录。批准后资料被拒绝，当前资格变为SOURCE_REJECTED_REVIEW_REQUIRED，过去APPROVE决定仍保留。资料REJECT限定事实已处理，不冒称完整撤稿/漏洞影响图。

角色令牌隔离不证明两名自然人；实际比较中INCONCLUSIVE、合成和POST_HOC_TRANSFER均保留，不将研究用途批准变成论文因果复现、盈利证明或交易权限。

## 范围承接与发布边界

核对69项风险映射、234条需求路由的当前源码关联与本轮新增两项S1独立探针。前67项是基于原独立记录、当前完整回归和未变/受影响路径的**限定承接复核**，不是重新人工穷尽审查69项所有历史情形。13项变更均有明确文件所有权；历史测试只按授权补文字评审缺失原因和新浏览器脚本列表，旧CAS/拒绝/清理/脱敏断言保留。

允许在矩阵记录R37、R49 implemented，R53 partial；全项目预计14 implemented、179 partial、36 not_implemented、5 blocked，仍未全量完成。R56真实授权材料全链、真实来源/策略有效性、Windows、自然人身份系统及真实观察仍不能由本轮测试替代。实盘保持禁用，无券商访问、资金移动、付费模型或外部自动任务。

本文固定为证据索引审核工件。后续清单/版本说明、脱敏上传目录、私有Git远端及新索引读回另写发布验收，不据此提前宣称发布完成，也不因后续元数据刷新改写本文。
