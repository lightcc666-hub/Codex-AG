# CONT52 隔离包工作流独立静态审查

审查身份/root/preflight_review。读取三脚本export-current-package-inputs.py、prepare-final-package-inputs.py、package-exercise.py与common/runner/PACKAGE-WORKFLOW；未执行包导出、CLI或测试。

结论：**24正例+2负例设计可接受；冻结/执行前必须将包schema合同同步正式6→7迁移。** 产品和真实迁移实现尚在进行，本文非最终验收。

## 覆盖与同源性

package-exercise按精确具名集合核查：六族RULE_BASELINE/MODEL/PORTFOLIO/COMPARISON/WALKFORWARD/PERIOD_REPORT的unified与evaluation共12，strategy-history、governed-rule-evaluation、campaign-history合15；account-history、monthly-history、research-integration、period-report、period-history、data-continuity合21；prerun-model/prerun-walkforward合23；comparison-stress为第24。既有23未被删减、合并或用单个压力案例替代。

API exporter对当前冻结源码真实调用API夹具，六族报告/评价及campaign真实development与未执行固定成员都从新runtime生成，输出15个真实输入。每件文件hash与独立响应摘要分列；不是从历史报告换source身份。600秒、256MiB现场/64MiB输出预算，结束重新核freeze/helper与实际占用；失败收据保留。源码在测试中调用checked hook仅捕获真实响应，仍调用原断言。

prepare要求15新API+9最终浏览器输出，同源freeze、build/dist、browser coordinator成功/exit0/finished_at、日志hash和inputs_unchanged。独立anchor来自认证导出响应，与下载规范内容hash/实体ID/类型互核，全部输入文件进入证据hash清单。此阶段只声明INPUTS_PREPARED_NOT_PACKAGE_EXECUTED。

package-exercise逐allowlist比对当前包成员并核解包每一字节，隔离源码路径由import probe验证；锁定依赖来自复用venv，并明确不是独立安装。每个案例运行实际独立CLI并校真实结果；原输入/anchor/summary与当前source、dist、helper执行前后再核。runner将harness冻结，并记录命令、进程、退出码、源与freeze摘要、日志hash，不预填通过数。

## 两个压力负例

错外部锚点必须退出1且REJECTED。另把threshold_screen.overall改为FORGED并重新计算expected、bundle与外部提供digest，必须真实重算产生DIFFERENT/numerical DIFFERENT并退出1；这验证“自重hash仍不能替代数值复核”，不同于仅校错误hash。负例文件hash/结果hash单独保留，不能混算正例24。

## 冻结前具体问题

当前读到package-exercise仍将business.sqlite write_version=6、read_versions=[5,6]，仅daily-page-ingestion-v1的5→6 migration，record的declared_business_migration也为5_TO_6；prepare的migration_scope同样陈旧。新comparison_execution_progress需要正式6→7迁移，最终包必须声明7并包含对应批准迁移链，相关schema及文本一起更新。已即时通知root，不改产品或harness他人所有文件。

package helper本身不执行升级/恢复，记录migration_executed=false正确；不要把修完声明当作真实迁移已验。真实6→7副本升级/回退/历史不变证据由独立迁移测试承担。

## 资源与保全

合同已改依赖1/开发1/后端7/browser+package2/archive3/恢复8/reserve2，共24GiB；转移未用依赖/开发上限至完整恢复的理由合理，原3GiB恢复潜在缺口已在规划层解决。依然要求最终前按实际现场核峰值，两盘不互抵，失败计累计。全部输出使用新路径且保留，package输入、输出、archive/extracted现场及export runtime都必须进入最终保全覆盖。

本审查未给最终PASS；尚待迁移声明修正读回、冻结后的真实24+2运行、最终收据身份一致及完整非空保全。
