# CONT46 隔离包与后端容量只读就绪复核

2026-10-15 04:12 UTC，身份 `/root/campaign_validation`。本次仅文件、摘要、容量与契约静态复核；未启动测试、服务、打包或离线重算，未修改产品与脚本。正在运行的浏览器未触碰。

## 冻结一致性

395源文件逐一及整体清单摘要完全匹配：`81eba75d11ea00f84f39f1328bb72ed4bcd9b58726044fc535e5f280194ecdef`。VERSION、RELEASE.json、README.md、Plan.md、requirements.lock、apps/web/pnpm-lock.yaml六项均匹配 `final-payload-inputs.json`。

实际导出记录 `evidence/final/round-4/frozen-reconstruction-inputs.json` 为exit0，22.407秒，来源同一冻结摘要。15项输入确实存在：6 UNIFIED、7 EVALUATION、1 STRATEGY、1 CAMPAIGN；总41,776,999字节。各包内身份与独立inputs登记锚一致，15项canonical运输字符串SHA均吻合。该检查仅证明输入身份一致，不替代随后隔离CLI核验。

`trusted-inputs.json` SHA256：`291f44d95ea0edaab689a2aff808dae5daeb3c88ea6deb2be9d1784614316227`。

CAMPAIGN实际输入2,329,970字节，小于16MiB；2个固定成员、1次逻辑任务、4次计划拟合、family_status=INCOMPLETE，1个已发布报告。独立锚 `b3f4079bdebe643ee4187afbed90b7f5a7f3c750b128845d9f2d0edfccec939e`。保持缺失成员及固定分母，不声称原实验重执行。

## 隔离命令与路径

已审读 `evidence/package-exercise.py`：ROOT parents[4]正确指向仓库；全15项均从新解压目录运行，复用原锁定venv、不新安装依赖、不启动API/worker。campaign CLI接受独立 `--expected-sha256`，预期 `VERIFIED_HISTORICAL_ACCOUNTING`，明确核对current_authority_restored/live_authorized/original_experiment_reexecuted=false及decision=INCONCLUSIVE。已有归档或结果目录则拒绝覆盖。

浏览器完成且清理核验后，计划调用（本次没有执行）：

```bash
.venv/bin/python /workspace/cont46-verify.py package --execute --min-free-gib 0.5 -- .venv/bin/python docs/continuation/cont46/evidence/package-exercise.py /workspace/Codex-AG-artifacts/v0.46.0-rc.1.zip --inputs docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/trusted-inputs.json --output-dir docs/continuation/cont46/evidence/final/round-4/package-isolated
```

`/workspace/c46pkg`、预定v46归档、`/tmp/c46b/final-backend`及`/workspace/c46b-secondary/final-backend`在本次检查时均不存在，适合原子声明新验证空间。正式启动前仍由runner复查，不依据本页绕过检查。

## 容量及限制

04:12 UTC可用：workspace 2,743,259,136字节（约2.55GiB），/tmp 4,699,504,640字节（约4.38GiB），合计约6.93GiB。已有15输入约40MiB，隔离包还要复制输入、输出与解压载荷；0.5GiB包预算当前满足。包结束后重新检查总容量，仍须至少6GiB才能启动单次全后端；目标2698是已收集数，未据此声称通过。

后端继续一个pytest、一个JUnit，两mount新tmp_path目录路由；每mount至少0.5GiB分配底线，全部旧失败/成功目录保留。副目录tmp_path不位于主getbasetemp下的环境差异已公开。底线不能保证单个测试内写入绝不耗尽空间；20秒容量/进程观测保留，禁止并发真实进程套件与自动重试。

当前未发现阻止打包准备的真实缺口；是否包通过、全集通过必须等实际运行。当前浏览器在运行是串行依赖，不是产品能力通过证据。
