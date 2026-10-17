# CONT51 开发缺陷与失败证据

## D1 MODEL 双产物依赖恢复（阻塞发布，修复中）

2026-10-17 round-3/process-recovery 原始结果2失败/2通过；全部日志与展开现场保留。真实子进程在MODEL journal已PUBLISHED、owner activation之前执行os._exit(73)。新app启动把job置SUCCEEDED，但GET job返回ARTIFACT_NOT_PUBLISHED。只读SQLite+jobs.decode复核确认，不是连接掉线或超时。

原因：扫描先处理未发表job_result，而其MODEL依赖未激活，随后MODEL才恢复；先前deferred的job_result未在提交后重访。修复需有限、跨事务依赖复核并保持完整性、锁序和扫描边界；不得用隐藏GET错误或重复运行模型规避。修复与独审记录随后补充，最终全集仍必须针对冻结代码完整运行。

## T1 MODEL 重复请求测试假设错误

同轮取消测试用新幂等键调用原MODEL运行端点，错误期待返回CANCELLED。既有模型合同明确409 MODEL_ALREADY_QUEUED；同键可重放原排队响应，实时终态应GET job。本次改测试验证同键响应一致、新键拒绝与原job终态，不改变产品合同、不删除原失败。WF原合同允许返回已有job，分别验证。

## H1 定向运行器终态预算检查

独审发现短进程在最后一次poll后退出可能越界而未被终态复核。已补终态空间、累计现场、输出及耗时同门槛检查，未降低预算。初轮10通过记录保留原runner行为，实际现场13,619,200B、5秒、两盘足额；不追写历史收据。

## T2 错配工作线程状态测试假设

round2/domain-and-legacy为48通过/1失败。错协议被正确拒绝，测试误以为执行入口仍QUEUED；已有执行入口先将对象置RUNNING。已修为验证RUNNING无评价，并走真实worker错误完成将任务记FAILED、冻结协议不变。保留原日志与现场。

## B1 第三轮现场预算实测超限

recovery-repair1在46.82秒被守卫SIGTERM，exit -15，source unchanged，整次FAIL。已产生9个进度点不作为整轮通过；累计第三轮现场290,906,112B，1秒轮询不是硬配额所以存在越过256MiB的突发写入。原七个旧版发布控制器恢复case每项约44–48MiB，初始规划偏小。仅本轮上限重估为512MiB，保留所有现场；最终tmp7GiB/workspace1.25GiB门槛不变。当前tmp9,060,573,184B减本轮剩余245,964,800B仍8,814,608,384B，较最终7GiB多1,298,415,616B。后续仅重测新协议真实恢复及未结束的旧控制器case/小型artifact单元；最终全集仍单次完整运行。详见独立预算意见。

## T3 浏览器延迟预览拦截竞态

round3/browser-preflight 5秒终态FAIL，Node报告route.fulfill: Route is already handled。源/预算均稳定，管理器stop成功；不是产品训练失败，尚未走完用户旅程。原日志和runtime保留；修复需等待被拦截路由fulfill完成后解除拦截，异步handler错误必须进入失败证据，不移除过期预览检验。

## H2 最终运行器历史清单路径（启动前阻断）

首次freeze完成后，build入口在启动任何子进程/创建phase目录前因错误引用不存在的CONT48 retained-candidate1.json退出。原代码及元数据保存在planning/freeze-revision1-retained，原final-source.json及frozen-source保持。已修为实际存在的failed-attempt1、candidate2、candidate3三份完整历史清单（447/476/618成员全部当前hash一致），不跳过历史保护。新冻结为final-source-r2.json与frozen-source-r2；产品466文件身份未变，仅验收harness与metadata inventory引用修正。独立静审原先漏核此动态路径，已要求补查所有固定路径。尚无最终通过声明，也不混合不同最终冻结结果。

## 最终后端读回（2026-10-17 08:02:47 UTC）

r2冻结单次完整后端：2978 passed，0失败/跳过，4 warnings，1316.60秒；运行器PASS且source/payload/history/dist身份守卫通过。D1真实进程恢复修复、T1/T2修正测试及全部旧回归均在该单次完整运行内重验，后端缺陷闭合；原2失败/2通过、48通过/1失败和容量终止证据不改写。浏览器/隔离包/保全/最终独审当时仍未完成，不以此单独宣称整包已交付。

警告为Starlette/AnyIO弃用、Pydantic exclude元数据警告（两个调用上下文）及恶意重复ZIP成员拒绝测试的zipfile提示；没有隐藏警告或跳过用例。新旧协议序列化省略及完整链实际测试均通过。

## H3 文件保全收据槽不足（08:14尝试，当前保全阻塞）

round1全成员归档阶段之后，最终verification.json序列化超过65536字节预留槽，进程exit1。两盘原收据仍为INCOMPLETE_PRESERVATION，tar、清单、有限恢复样本和原源目录全部保留，不标归档PASS。原因是收据重复嵌入多阶段进程观测及明细。修复仅planning保全工具，需独立有界明细文件/hash绑定与新attempt路径，旧失败输出固定保留并计入原累计预算。产品与最终测试身份不变，无重跑测试或删除。

## B2 保全清单预估上限不足（写入前阻断）

r2工具round1-attempt2完成全部校验后，secondary预检因序列化清单预计超过20MiB阻断。未创建stage或workspace目标，未压缩或修改源。记录planning/secondary-manifest-preflight-failure.json；原64KiB收据问题已在round1实际闭合，但其成功不替代剩余七组保全。后续须先测全部组清单/aux实际需要，并在既有各组和256MiB累计预算内独审配置；若不容纳则保留明确容量阻塞，不自动清理。

## 保全H3/B2终态闭合

H3由r2 round1-attempt2实际通过闭合，原INCOMPLETE完整保留；B2先完整测量8组，再在原份额内配置r3，secondary及其余组实际通过，最后形成八组配对。没有删除或降低内容核验；round3唯一不可归档socket明确保留类型/元数据，IPC状态不在可恢复承诺内。新旧工具及失败前检、压缩计量、成功收据均保留；本次改动仅规划/证据工具，未修改冻结产品、元数据或五验收harness，不重复启动全集。
