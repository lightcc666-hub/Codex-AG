# candidate-2-resumed 临时运行现场保全设计（未执行）

本次只静态阅读 `archive-candidate1-runtime.py` 与发布浏览器生命周期脚本。不tar、不压缩、不hash大树、不扫描fixtures、不运行测试或服务。当前正常完整后端优先完成。唯一归档不得留在/tmp；本方案任何实际输出均落/workspace，原源目录不删除、不改名、不覆盖。

## 1. 对既有脚本的审查结论

可复用其流程：结束门禁→无跟随links清单→分块SHA→tar/zstd→逐成员全流比对→有界SQLite配套文件及links恢复→再次确认源未变→收据。保留大小、类型、权限、uid/gid、纳秒mtime、文件内容、symlink原目标、hardlink inode组；失败保留现场，不把压缩工具exit0当完整保全通过。

**不能直接运行或仅替换一个路径**：旧脚本硬编码candidate1失败状态、workspace源、tmp唯一输出、384MiB上限，且只观察/proc cwd/fd、不持最终协调锁；无动态磁盘余量保护。它还强制必须有WAL、symlink和hardlink组，不能假设本次目录一定具备。新设计接受本次正常或失败的已完成真实exit，要求准确candidate与secondary_temp；缺某一类型应记录“不存在”，而不是制造样本或跳过实际存在类型。旧脚本不修改，保留其历史用途。

## 2. 结束门禁与明确路径

仅父级确认当前测试已结束后实施：

- coordinator非RUNNING，finished_at存在，真实verify JSON的exit_code与coordinator一致；保留PASS或FAIL原结果。核对 `secondary_temp` 恰为 `/tmp/c47-final-secondary/candidate-2-resumed-backend`；不能把其中任意子目录当完整源。记录主目录 `/workspace/c47-final/candidate-2-resumed-backend` 与临时目录各自角色，日志/冻结/中断证据留在现有workspace。
- 获得父级同一个 `/workspace/c47-verify.lock` 非阻塞独占锁；不能因等待锁而阻塞测试。查询本次真实子进程树已退出，API/worker/浏览器生命周期已停止。/proc cwd/fd仅作为补充观察；不可读条目记录为可见性限制，不能声称证明整机无写者。开始/结束均检查；有本目录使用者则停止保全。
- 源以lstat确认真实目录，不跟随symlink，不允许跨额外mount而不记录。目的根建议 `/workspace/cont47-resumed-runtime-retention`，全新尝试子目录如 `attempt-1`；已有目录/文件拒覆盖，失败后的新尝试也必须保留旧部分产物。
- 归档 `/workspace/cont47-resumed-runtime-retention/attempt-1/candidate-2-resumed-backend.tar.zst`；清单/完整验证/恢复抽样/receipt同在该attempt。目录0700、归档0600。临时未验证文件与失败部分文件也必须在workspace，不能使用系统默认/tmp做中转。
- 不操作任何旧candidate runtime，不删除源，也不因为空间不足转而把唯一归档写到/tmp。

## 3. 压缩容量如何有界测量

父级报告workspace约0.96GiB是时点估计，本次没有重新统计。运行前用statvfs重新测可用字节F；保持0.5GiB硬余量R，并单列清单/收据/抽样/目录预算M。可用归档预算 `B = F − R − M`。例如F=0.96GiB、M=64MiB，B仅约0.3975GiB（约407MiB）；384MiB是可能的保守上限而非已证明足够，且M也必须由实际条目数/抽样大小校核。若B≤0或元数据预算不够，直接报告确切差额，不开压缩。

1. **先做有界元数据估计，不先hash全部内容**：测试结束后单次lstat遍历，不followlinks，统计条目数、常规文件逻辑字节、独立inode字节和类型；设置条目数、清单序列化字节及运行时间上限。触限则“容量未知/需要更大预算”，不截断清单后冒充完整。不要用du的磁盘占用直接推断压缩后字节；稀疏文件/重复内容/不可压缩数据使比例不同。
2. 小规模分层样本可测不超过固定16MiB输入、按固定zstd参数的输出比例，仅作为估计，必须记录选择偏差和不可据其批准删除/认定全量可装。可跳过样本，直接下一步精确有界计数；不在本次静态工作中实际测量。
3. 如需确定全量能否容纳，使用与正式归档完全相同参数的单线程tar→zstd流，把压缩字节送到计数sink而非写盘；一旦超过B或预设时间上限就仅终止本次管道，保留日志，报告“至少B+1字节，超出本次预算”。只有完整流exit0才得到精确大小A。计数并不校验每成员SHA，不代替保全验证，也不降低后续0.5GiB余量要求。
4. 若A≤B，正式归档前重新测F并核对元数据快照；独占父级验证窗口。按小块写输出，**每次写前**检查预计剩余和实时statvfs，低于0.5GiB即停止本管道并保留部分文件。外部不受控写者仍可能占盘，余量监测不是绝对防满保证；每个输出/恢复步骤都必须计入预算。
5. 已产生失败部分文件会减少可用F，不能自动清理；下一尝试重新计算。若完整归档A超预算，报告 `A+M+R−F` 的确切差额（计数提前触限则只能报下界），保持源和日志完整，等待明确增加持久容量或授权方案。不把没有容量偷换为缩小归档范围。

## 4. 清单、SHA与links验证

- 结束后完整源清单按相对路径逐条保存；拒绝绝对路径、`..`逃逸、重复成员和未支持的设备/socket/FIFO。常规文件以流式SHA256计算；dev/ino/nlink用于hardlink分组。记录symlink目标原字符串，不解引用，不把外部链接目标当本次归档内容。外部hardlink（nlink大于源内组大小）明确阻塞，需单独保全方案，不能宣称恢复全部链接关系。
- 检查xattrs/ACL：若当前验证器只支持“无扩展属性”，发现即阻塞并扩展合同；仅tar带`--acls --xattrs`不代表已验证其恢复。tar使用PAX保存纳秒时间及numeric owner，压缩参数固定并记录版本。
- `zstd -t`仅检查流完整；还须解压流逐成员核对类型/权限/uid/gid/mtime/常规文件大小与SHA，成员集合与清单完全一致。hardlink记录必须引用同原inode组已出现成员；symlink目标必须精确一致，恢复时不得沿symlink父路径写文件，拒路径逃逸。
- 有界实际恢复选择完整SQLite主文件+存在的WAL/SHM整组，并挑选普通文件、实际存在的symlink/hardlink组。先算恢复总大小并计入M，组过大则选更小完整组；无可容纳组时明确“未完成抽样落盘”而非PASS。有意损坏的fixture可验证字节，但不能据此宣称数据库healthy；不启动应用、不做checkpoint或修库。
- 完整流核验后再核对源清单和内容未变，并重新检查进程/锁；归档SHA256、清单SHA256、实际字节数、成员数、links/扩展属性范围、全部副本/日志相对路径和容量前后值写收据。只有全部完成才写PASSED_PRESERVATION。失败收据保留失败阶段与部分输出，不产生可替代源的成功声明。
- workspace归档仅为当前持久工作区保全，不自动等于远端备份；本方案不删除源，因此没有“已删除源可恢复”或全部runtime重新启动成功的声明。

## 5. 必须另行保留的API运行现场

本次pytest secondary临时根并不包含全部普通浏览器API现场。最终浏览器可能由validate-release.py在TMPDIR下建立`ashare-release-*`，或由`ASHARE_RELEASE_VAR`指定专用目录。必须从本次managed lifecycle/实际命令环境确定真实路径，不能猜为默认/tmp，也不能只保留截图而丢账本：

- API/worker自身日志、启动/diagnose/stop/进程退出及端口关闭证据；本次运行目录各SQLite数据库与相应WAL/SHM、数据/报告/附件/发布工件等本次生成事实。
- 本次真实账户与完整月度历史下载、独立锚、浏览器summary/逐响应/失败截图，以及17项包输入清单及最终包验收。它们已在workspace的evidence目录，不能在后续清理中丢失。
- 记录源/版本/配置及运行代际、STOP、未知占用/费用、撤回/失败事实。鉴权文件如确需原始现场保全，应仅保留在0600受限归档；公开清单只记路径/大小/hash，日志脱敏，不输出令牌内容。
- API现场若仍在tmp，须单独纳入workspace保全预算与新的明确源/归档收据，不能把本次后端fixtures归档成功当作API现场已保全。若workspace只能容纳其中之一，逐项报告未保全位置与容量缺口，源原地保留，不能静默遗漏。

最终测试结束前本文件仅为设计。执行由root统一协调，不调用现有candidate1脚本、不新增测试、不删除任何目录。
