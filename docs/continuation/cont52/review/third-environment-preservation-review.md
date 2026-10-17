# CONT52 第三环境保全独审

独立审查者capacity_review，2026-10-17 UTC。只读审查本新环境，不重新执行测试、全量hash inventory或恢复，不访问旧环境。负责依据真实收据及路径覆盖核对最终文件保全，不能将计划当成功结果。

## 主保全运行中的覆盖核对

已读 third-environment-preservation-execute.py、planning/third-environment-preservation-execution.json 与 third-environment-preservation-plan.json。主计划21个互不嵌套来源：六个最终相位/包导出根、六个依赖准备/预检/静态留存根、四个本轮证据根、五个生成根。现有harness-selftest恢复收据PASS，来源为/workspace/cont52-third-runs/harness-selftest/source。以这些根为剪枝边界轻量枚举整个/workspace/cont52-third-runs，不重复扫描已覆盖重目录，发现未覆盖运行文件0。

archive cap后端1 GiB，其余累计1 GiB，监督脚本从其他额度逐次扣除已经完成selftest与主收据实际archive_bytes，符合总2 GiB上限。脚本不删除原件，输出已有则拒绝；归档/恢复调用冻结harness-third，持久源/归档/恢复均在workspace。metadata closure明确等待主收据及最终审查后执行，没有预称完成。

git ignored轻量清单发现主roots之外的两处本轮生成留存物：apps/web/tsconfig.tsbuildinfo（1740 B）及 docs/continuation/cont52/evidence/harness/__pycache__/common.cpython-312.pyc（8230 B）。harness-static-retained属于/tmp静态编译的另组八文件，不能替代后者。已通知root增加小型静态快照保全，保留来源及元数据。harness-third/__pycache__在主evidence-harness-third来源内，无遗漏。

.venv本地链接、workspace协调锁/包导出锁应在收尾元数据清单记录链接目标和保留口径，不能将删除此类路径作为腾空间。依赖原件按合同保留在venv、tools和node_modules，锁及版本收据归档；不要求把所有依赖再做运行归档。仓库var未出现在新生成根清单；若收尾出现必须补覆盖。

## 运行中容量观察

主归档尚在final-backend阶段时，workspace free 24,138,645,504 B，tmp free 9,436,614,656 B。相对之前后端完成时的保守剩余20 GiB包络仍有余量；但已有部分归档写入，不能把该中途值当全部恢复后的终态。恢复9 GiB与其他archive剩余额度均需在收据完成后用实际量核算。当前无容量停止理由，新增上述小文件不会实质改变预算。

审查状态：**MAIN_PRESERVATION_RUNNING / SMALL_GENERATED_ROOTS_AND_METADATA_CLOSURE_PENDING**。未核验尚不存在的最终主收据，未宣称全保全完成。全文件内容、mode、uid/gid、mtime_ns、链接目标的恢复结果将依赖冻结工具实际逐成员收据核查；socket通信不可恢复，ACL/xattr/atime/ctime不在便携合同，文件恢复不等于应用重启恢复，同工作区副本非异地备份。

root已明确将上述两生成文件、.venv软链及/workspace/cont52-verification.lock纳入独立metadata-closure快照，记录原路径→快照路径，核对内容/mode/uid/gid/mtime_ns/链接并保留原件；控制锁仅为文件保全，不宣称运行状态恢复。该方案可接受，待真实闭包映射与恢复收据确认。另发现/workspace/cont52-package-export.lock同属本轮控制文件，闭包应一并映射或明确记录原件留存且不属已恢复集合；不能隐含声称覆盖。

## 主现场及首轮元数据闭包实际终核

独立回读21份主根、harness-selftest、metadata-closure共 **23份恢复收据**，全部PASS、mismatches=[]。直接流式重算23个实际runtime.tar.gz的SHA256及文件字节数，与各收据逐一匹配；主执行索引21份嵌入字段与实际收据一致。读取各inventory，非socket成员数及非空文件数均与收据一致。没有重新运行恢复，也没有重复全现场内容hash遍历；全量内容与元数据恢复结果依赖冻结preserve工具已执行的逐成员核验，独立核对实际档案身份与收据。

累计 **148124成员、111728非空文件、839599902归档字节**，零上述核对差异。后端归档751032850 B低于1 GiB；其余88567052 B（含selftest和metadata-closure）低于合计1 GiB。唯一不可恢复socket为selftest的ipc.sock，已显式报告；其他22份收据无socket遗漏。

首轮metadata-closure实际45成员、27非空文件。对closure-map的44条映射逐项检查快照与恢复副本的mode、uid/gid、mtime_ns，普通文件内容SHA256/大小及symlink目标，全部匹配。包括先前遗漏的tsconfig.tsbuildinfo、旧harness新增pyc、.venv以及两个控制锁；父目录元数据也已记录。控制锁文件恢复不表示advisory lock或进程状态恢复。原件保留，不覆盖来源。

以主21根+selftest/source+metadata-closure为剪枝边界再次枚举本轮runtime，未覆盖运行文件 **0**。原始依赖在原位保留，后续审查/coverage/acceptance与本次追加文字晚于首闭包截止，明确不属于已完成首闭包。下一 final-metadata-closure只需覆盖这些后生收尾文件；它自己的最终收据与Git读回属于再后截止记录，不要求无限自包含归档。

结论：**MAIN_RUNTIME_AND_INITIAL_METADATA_PRESERVATION_PASS**。主现场、证据及首闭包文件保全条件已满足；最终文档闭包尚待真实收据。该结论仅为普通文件/链接及指定元数据保全，不是完整应用运行恢复、socket恢复、ACL/xattr/atime/ctime保存或异地备份；旧环境未访问。
