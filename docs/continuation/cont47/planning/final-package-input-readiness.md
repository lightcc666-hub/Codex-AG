# 最终17项包输入静态准备

本次只读核查及planning辅助脚本准备，不是隔离包执行或产品测试。candidate-2-resumed完整后端由root唯一运行；未启动测试、collection、服务，也未修改冻结源码、元数据、runner或packagehelper。

## 保留输入

已读取 `docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/trusted-inputs.json` 的全部15项：六家族各UNIFIED与EVALUATION共12项，加governed-rule-evaluation、strategy-history、campaign-history。15个真实文件均存在，规范序列化与各自canonical字段完全一致，canonical内容SHA256均等于独立trusted manifest的expected_sha256。

摘要语义分别为：UNIFIED/EVALUATION的`canonical_bundle_json`（对应`bundle`）；STRATEGY/CAMPAIGN的`canonical_snapshot_json`（对应`snapshot`）。文件封套的`bundle_sha256`、`sha256`或`expected_sha256`与外部清单一致。15项expected_sha256均**不等于**漂亮排版封套的整文件SHA，这不是失败。整文件字节hash单独用于保留不变校验，不替代语义锚。

原15项的anchor_origin文本保留，新增input_scope明确其是CONT46历史生成输入；本轮应由当前隔离包重新离线核查，不声称它们由CONT47重新生成。此处规范JSON摘要核对不等于独立语义重放通过，后者仍由正式包运行完成。

## 新辅助脚本

`prepare-final-package-inputs.py` 默认仅计划，`--execute`才生成。唯一新证据来源固定为 `evidence/candidate-2-resumed/round-4/browser`，不允许用此前定向浏览器attempt替代。要求该candidate完整浏览器coordinator PASS、实际verify记录exit0/finished、日志SHA一致、源码及payload/historical冻结核验通过，以及本次cont47-browser-summary PASS/actual_backend/synthetic。

新增两项：

- ACCOUNT：`cont47-account-history.json`；独立锚 `cont47-account-external-anchor.json`。
- MONTH_HISTORY：`cont47-monthly-history.json`；独立锚 `cont47-monthly-history-external-anchor.json`。

锚必须标识AUTHENTICATED_EXPORT_RESPONSE，下载canonical摘要必须匹配，账户身份必须等于本次browser summary。MONTH_HISTORY必须含报告及观察。与原15项组成恰好17项，在新路径 `evidence/candidate-2-resumed/round-4/trusted-package-inputs.json` 以exclusive-create写入；拒覆盖，并记录源清单/文件、浏览器记录/下载/独立锚的分别字节摘要。生成清单不宣称package PASS。

待root收到正常完整后端并完成最终浏览器后执行：

```bash
.venv/bin/python docs/continuation/cont47/planning/prepare-final-package-inputs.py --execute
```

本次仅AST静态语法检查通过，未执行辅助脚本。

## 用户路径与下一有限包边界

已核对 `RUNBOOK.md`：明确开发/验收状态看CHECKPOINT，Linux启动和owner普通表单，LOCAL_ASYNC_SIMULATOR并非实际券商/真实影子；负参考成本不变现金，UNKNOWN费用不补零；有限声明会话月复利不冒充真实完整月，外部流/缺估值保持UNKNOWN；离线核查不恢复权限，Windows未验。未声称S1已全部实现。

已核对 `next-s1-integration-package.md`：仅为TODO设计，必须CONT47最终验收/独审/私有同步读回之后实施；提出研究到模拟的显式绑定与八条整合/恢复旅程，当前尚不能称端到端接通。原九工作包、234条19/185/26/4、真实adapter独立工程、授权与至少60真实交易日自然时间均保留；有限整合包终点不等于完整S1或项目Go。文件首段旧session编号是编写时背景，不作为当前进程状态，本次不修改该既有文件。
