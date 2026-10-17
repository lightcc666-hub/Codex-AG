# CONT51 完整现场保全准备方案（root 已确认分配；仅准备）

只准备；脚本已准备，尚未执行归档、测试或删除。拟复用 CONT50 preserve-runtime-candidate2.py 的全成员流式 SHA256/类型/权限/uid/gid/mtime/链接元数据核验和独立抽样，不作大型解包。

|组|精确源根|每盘归档输出累计份额 MiB|
|---|---|---:|
|secondary|/tmp/c51-candidate1-secondary|124|
|primary|/workspace/c51-candidate1-final|48|
|round1|/tmp/cont51-round1|8|
|round2|/tmp/cont51-round2|12|
|round3|/tmp/cont51-round3|28|
|exports|/tmp/c51-candidate1-current-exports|16|
|package|/tmp/c51-candidate1-pkg|16|
|bootstrap|/workspace/Codex-AG/var|4|

合计每盘256 MiB，包括压缩、全成员清单、样本、收据、目录实际 allocated；tmp stage 和 workspace durable 各独立累计不超过256 MiB，各保留512 MiB reserve。所有原件与部分失败输出保留，禁止删除或自动再试。份额仅候选硬上限，未经压缩实测不能承诺全部装下；超额停止并交还root，不自动挪用别组或测试预算。

目标 /workspace/cont51-runtime-retention/candidate1-{组}；stage /tmp/cont51-runtime-retention-staging/candidate1-{组}。primary/secondary 整根归档，包含 backend、browser、build/frontend/package 各phase创建的所有内容；package 包括隔离 app 和 tmp，不能只提取数据库。开发三轮包括每个成功、失败、容量停止现场；不得按测试结论筛选。

执行默认为PLAN，必须显式 --execute、组名、最终冻结文件hash/源hash/count及quiescent ack。固定白名单拒绝用户任意path；目标、stage、执行标记只创建一次，存在即拒绝覆盖。共享 /workspace/c48-verify.lock；核验所有已启动final/开发/导出/包记录终态，同时扫描真实进程cwd/fd/maps与已知测试/服务命令。若权限不足不能证明静止，应阻塞而不是宣称无活动进程。

最终candidate组绑定final freeze和对应全部phase records；开发组绑定每个attempt原始source_files、record与日志哈希，明确各自源码不同，不能要求或冒称开发轮等于最终源码。归档失败现场和源码漂移仍可保全，但收据清楚标记原test失败/未知/source drift，保全成功不等于测试通过。尚未创建的预期根必须报缺失，不能默默从总体完整性集合删除；某阶段未启动时可显式报告未生成并由root确认，不能宣称全部最终现场已齐全。

流式归档前后清单比较；完整tar流核验成员集合、内容SHA与元数据；每组独立恢复min(8,regular_count)样本，secondary样本合计<=8 MiB，其他组<=2 MiB（优先选择小文件，数量不足则明确阻塞，不伪造8项）。样本只是文件级恢复，不运行SQLite/应用，不宣称全库重启验证。

各组已完成peer必须验证同helper/freeze、源与输出白名单、原记录哈希、archive/manifest实际SHA、固定份额、实际allocated。最终第八组产生全八组配对结果，不仅拼status；partial组不可释放预算。保留两盘reserve与所有组实际allocated最终守卫，收据预分配避免结束写证据突破门槛。

workspace避免tmp唯一归档，但同环境丢失仍可损失两份；stage和durable不是异地备份。第二副本需另行用户指定可达目的地并核验下载/上传，当前不新增外传。

实现：preserve-runtime-candidate1.py；仅AST静态解析。执行额外需要 --expected-freeze-sha256 精确冻结文件字节hash。全部八根必须存在且对应记录终态；不接受缺失根自动跳过。任何归档份额不足保留输出并停止，root另作有界决策。

独立静审：/root/cont50_contract 已完成全主体及实际开发记录字段/attempt集合只读复核，无阻塞；未执行。七组份额和双reserve、peer哈希核验通过静审。容量可行仍须最终全7终态后核实际aux与压缩上限，不能由静审推断归档成功。脚本SHA256：`0f79d318882073e8865c62eaeae32125ea442cc8bf16d153b1c5c6c1e0e06a55`。时间：2026-10-17T07:41:12.386375+00:00。

backend非作者补审已通过：精确6宿主常量与快照完全一致，祖先不可绕过host精确身份，未知live/test/source引用守卫未放宽；仅适用于新增保全，不支持后续清理安全声明。最终脚本SHA256：`ad95d09c61e02e7af5526649b9af25e730ba6500a0724b4e541088fad801cdbd`。未执行gate或归档；停止编辑。

## root 授权补入第8组共享 bootstrap

已只读核对 /workspace/Codex-AG/var：逻辑1,393,005 B、allocated1,409,024 B；4个sqlite，1个WAL、1个SHM、1个JSON及1个lock。未读取/输出凭据内容。该目录是既有共享bootstrap当前快照，不是本轮新建现场，不赋予最终测试通过身份。第8组bootstrap保留整个根，secondary份额由128改124 MiB，新增bootstrap4 MiB，总额256 MiB不变；目标/stage沿同模板candidate1-bootstrap。bootstrap样本最多8项且总<=512 KiB，排除凭据文件抽样（完整归档仍保留），数量按实际可容纳文件明确记录，不冒称8项。bootstrap aux2 MiB、目录保守额度256 KiB、压缩上限1.75 MiB，当前原始字节约1.33 MiB，预计可容纳但压缩尚未实测；执行仍先精确aux估算及完整实际allocated门禁。其他组配额/样本/双512 MiB reserve未改。

八组补审：backend非作者静审通过，PLAN抽样说明已按其建议修正bootstrap不保证全文件抽样。最终脚本SHA256：`7776b731426044a66598b88cfcbb5b8e828cf04c1c0feed9e90a29a45d86ea4d`。仅静审/AST，未执行；停止编辑。
