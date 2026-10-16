# 候选1冻结与追加门禁预审

只读预审，非最终验收。当前445源码实际SHA全部匹配冻结 `c6130fbdf3d3334c69b638c7758e2ea192d94198d0192e52fbb391dbe69d3dc6`。VERSION/RELEASE/README/Plan和两依赖锁六项元数据映射均实际匹配；未改产品或测试、未启动任何验证。

## 元数据历史语义

`planning/RELEASE-v48-before-update.json` 实际字节与父提交 `7a763e7f652918832a1630e9232a6e0bb395b6c6:RELEASE.json` 完全相同。新RELEASE无旧key删除，仅更新10个当前版本/源码/路径/迁移字段，新增local_account_period_scope。旧account_lifecycle_scope.month仍保留旧无外部流月报范围，新TWR scope另立，未用新声明改写旧限制。

README保留CONT47/48历史，CONT49明确用户声明LOCAL_SIM、固定15:00、价格非认证市场、真实时间预登记UNKNOWN、缺资料不可计算、实盘关闭。RELEASE明确外部最终验收决定PASS和最终同源单次后端；候选路径不是已通过断言。ledger schema4迁移声明与新注册2/3→4一致，发布包read[2,4]范围不冒称任意旧库自动升级。v44归档缺失限制保留。

## 追加实际证据

release-smoke-attempt-1：真实6 testcase、0失败/跳过，exit0；包含45会话跨月/CLI、真实两应用版本worker升级回滚，以及4个发布名单/清理守卫。记录源码SHA逐项当前匹配，约14.061秒外层，42,389,504B峰值；这是小定向，不是全系统回归。

ui-preflight-3：build/start/cont49-browser/stop均exit0，最终diagnose exit1是停止后的非运行状态记录，不能误写全部子命令exit0。summary PASS，9条用户路径、完整report/history下载及独立锚核验，错误锚/旧政策拒绝，page_errors/forbidden为空。真实现金1000→入500→出200=1300，TWR0；只覆盖纯现金，未宣称证券估值旅程。该预检源码清单236项均匹配当前冻结，但不是445项全范围；仍须最终完整浏览器。

candidate-1/round-3/release-preflight：exit0，4 testcase，source及全部files与445冻结相同。自动名单预检已在昂贵最终套件前实际执行；本预审不把此4项替代后端全集。

## 容量与待完成

冻结时workspace899,768,320B、tmp8,651,366,400B，合计9,551,134,720B，超过8GiB启动预算961,200,128B。逐挂载计划workspace保留512MiB并预留256MiB证据/归档；tmp后端5.5GiB、浏览器包1.25GiB、reserve.5GiB。各项有余量但不是足够容量保证，实际归档前仍须检查硬上限；不降低后端6GiB启动门槛，不授权新删除/采购/扩权。

最终build/frontend/backend/完整browser/20类包及现场归档尚须实际终态、独审读回后才可宣布本包PASS。234完整范围、旧失败与每轮证据保留；当前不作最终发布许可。
