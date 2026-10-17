# CONT51 真实进程恢复与有界执行器独立静审

复核者：/root/cont50_release；非本次测试作者。仅读取代码及 root 已运行证据，没有启动测试、服务、冻结、安装或删除。

判定：有阻塞，尚不可作为最终验收通过。下列结论针对末尾哈希快照，后续修复须另行绑定。

## 已运行证据及缺陷归类

root 的 round-3/process-recovery 为单次 **2 failed / 2 passed / 3 warnings，5.62 秒**；record exit_code=1、source_unchanged=true、termination_reason=null；保留现场 15,761,408 bytes。两项通过是 WALKFORWARD 参数路径，不能合并或冒称 MODEL 恢复通过。

1. **产品恢复缺陷（阻塞）**：MODEL 子进程确实抵达 exit 73，但重新 create_app 后 GET jobs 返回错误体，无 status。静态机制吻合 root 对原 SQLite 的只读诊断：recover_publications 先扫描 VERIFIED、后 PUBLISHED；job_result 的 _response_owner 在模型仍有 publication_intent 时返回 UNKNOWN。后面模型被激活，但单次扫描不再处理先前 deferred job_result，导致持久 SUCCEEDED 任务不可读。这不是应删除的断言。建议有界、保留 scan_limit/cursor 的依赖恢复或仅在实际进展后重访 deferred，不能绕过 _canonical_job_dependency、manifest、owner 校验。修复还需覆盖持续 UNKNOWN/损坏、不进展与多页边界，避免无限循环。尚未读取或批准作者的新补丁。
2. **测试合同错误**：MODEL 已有 job_id 时 models.run_experiment 明确返回 MODEL_ALREADY_QUEUED 409；ok helper 每次生成新幂等键，所以取消后新键预期返回 CANCELLED 不符合历史合同。恢复成功后的 repeated=ok 同样潜藏该错误。应保存第一次请求键，验同键重放原响应及相同 job id，再 GET 确认实时终态；新键继续 409。不能要求幂等缓存自动变成实时状态，也不应为满足测试放松产品单任务约束。

## 真实进程与权限覆盖边界

CHILD 用 sys.executable 真实进程、实际执行模型/WF，通过内部完成 API；替换的是 artifact_publication._activate，_publish_committed 在它之前已经持久写入 PUBLISHED，之后才激活 owner；os._exit(73) 不运行正常清理。该故障点位置有效。

恢复端是父进程内新的 create_app/TestClient，非第二个全新操作系统服务进程；不能宣传整个受管服务被杀并重启。late completion 证明已完成任务拒绝旧 worker，不等于已经覆盖运行中租约接管竞态。四角色测试覆盖 preview 越权，不代表全部 create/run/export 权限矩阵。PATCH 404/405 与 protocol 不变证明没有该修改入口。

非阻塞证据改进：subprocess.run(timeout=90,capture_output=True) 超时会在写 cont51-child-output.log 前抛异常，可能丢失子进程输出；建议运行前打开现场日志直接重定向，或捕获 TimeoutExpired 保存 stdout/stderr 并重抛。保留原失败日志，下一次用新 attempt 路径。

## run-targeted 预算审查

初始 workspace 门槛 1.25 GiB，tmp 门槛 7 GiB 加当前及后续轮累计预算；每轮 256 MiB，上限三轮额外 768 MiB。持续监控每秒一次，限制 600 秒、输出 16 MiB，超界终止同进程组；无自动重试/删除。失败现场保留，当前预算公式未降低最终 7 GiB 门槛。

**执行器阻塞**：终态 PASS 仅检查 exit_code/source/round allocation，没有再次核实两盘 free、输出 16 MiB 和 600 秒。子进程可能在最后 poll 与结束之间越界后仍标 PASS。需最终同预算闭合，并记录终态输出分配及耗时；终态写 record 后亦应保守计入输出预算。不能仅修改文档称已守门。

容量为观测门禁而非文件系统硬配额，1 秒间隔不保证零超调；最终全集仍须独立通过自身容量和 640 MiB stop / 512 MiB reserve。共享锁约束协作执行器，并非扫描机器所有进程。当前 child 无独立 session，执行器进程组可以包含它；不泛化保证其他 detached 子进程。

## 全浏览器接线的精确位置

scripts/validate-release.py 当前第 73 行 cont50-browser.mjs 之后、第 74 行 browser-cont33-queue-clock.cjs 之前，新增 node scripts/browser-cont51-protocol.cjs。该位置在故意破坏队列时钟的最后旅程之前，且继承现有 ASHARE_BROWSER_URL / ASHARE_BROWSER_VAR / ASHARE_EVIDENCE_DIR。

同步 tests/test_cont17_release_independent.py 当前第 127–128 行精确 roster，在 cont50-browser.mjs 与 browser-cont33-queue-clock.cjs 之间加入 browser-cont51-protocol.cjs。不能删除原 roster 断言。final-runner 已调用 validate-release.py 并做该独立 roster 预检，所以仅新增浏览器无需再改 final harness。最终冻结必须覆盖修改后的两个源文件。

## 读回快照

时间：2026-10-17T07:30:56.671477+00:00

```json
{
  "tests/test_cont51_independent_recovery.py": "712d5f5972d08c666a7929e72ee3cf01136f614d4a51509a1d062532cb26cff7",
  "docs/continuation/cont51/planning/run-targeted.py": "c9e488ba067610e5966a0d878980f7cbafe71362925ad48e74f4c46fdde9eaba",
  "apps/api/artifact_publication.py": "bf7edf7b2a8b9084b01b0cb7d255278dec8fe8c97905579532eee5a615bb0238",
  "apps/api/models.py": "5630ea56e8a1d6a635420d96f6dfe960b84d562c768e941c149287b3a9b40bec",
  "scripts/validate-release.py": "68079f4badc01222c93a69cb4f35a7be8af665724913ef44c26f8d92dd913104",
  "tests/test_cont17_release_independent.py": "35bf4692978cad1118a2596ff2287b7a99b719829a559d5afb2102512326c46e",
  "docs/continuation/cont51/evidence/round-3/process-recovery/output.log": "224533574575f989bbc508e2b7d3f7eed6c79186f6944497b1bdc841a218ff22",
  "docs/continuation/cont51/evidence/round-3/process-recovery/record.json": "a984731fc83edb981de53ecb5c40eb20140d855446998482f04dec5978082975"
}
```

## 后续补丁只读复核（2026-10-17T07:31:29.228086+00:00）

首轮 business/catalog 事务退出后再处理本扫描 deferred job_result：仅一次、最多 limit、不移动 cursor，重新读取 record 与 owner，保留 manifest/依赖校验与锁序。resolved 只在第二事务提交后移出 deferred；忙时保持 deferred。独立 sqlite ro 此时能够看到首轮已提交的 domain pointer。**该修复设计静审通过，运行结论仍待 root 新 attempt，不替代失败证据。** 大于单页的依赖链仍沿历史分页/cursor 机制推进，不宣称该小补丁一次恢复任意规模全库。

root 已修恢复测试原键重放、MODEL 新键409与取消 GET 实时状态；浏览器及独立 roster 已添加。runner 已补终态两盘/时间/输出/round allocation 断言，主要终态漏判关闭。剩余边缘改进：最终 record 写入发生在容量取样之后，建议留 64 KiB 元数据增长余量或持久写后再复核；不能将秒级观测描述为硬配额。子进程超时日志改进仍未落实。

补丁读回 SHA256：

- apps/api/artifact_publication.py: `55e8534a174b3e75fb76644d1dc002c7adc1962bd4aaff009f2e02e3397681ec`

- tests/test_cont51_independent_recovery.py: `712d5f5972d08c666a7929e72ee3cf01136f614d4a51509a1d062532cb26cff7`

- docs/continuation/cont51/planning/run-targeted.py: `c9e488ba067610e5966a0d878980f7cbafe71362925ad48e74f4c46fdde9eaba`

- scripts/validate-release.py: `68079f4badc01222c93a69cb4f35a7be8af665724913ef44c26f8d92dd913104`

- tests/test_cont17_release_independent.py: `35bf4692978cad1118a2596ff2287b7a99b719829a559d5afb2102512326c46e`
