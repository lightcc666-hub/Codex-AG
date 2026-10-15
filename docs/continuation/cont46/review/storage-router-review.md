# CONT46 临时验证容量路由独立静态审查

审查者 `/root/campaign_review`；对象 `/workspace/cont46_temp_plugin.py`、`/workspace/cont46-verify.py` 及当前安装 `_pytest/tmpdir.py`。仅静态审查，未运行插件、pytest 或完整回归；后续变更需重新核对。

插件只替换临时目录分配，不操作测试收集、skip/xfail、断言、报告或产品实现。同规范化 basename 固定一个 mount，原始 TempPathFactory.mktemp 实际建目录，保留该 basename 的递增唯一编号及 numbered=False 已存在即失败行为。路径越界仍调用原始检查。两个新目录与日志要求不存在；旧失败目录/候选包不删除，retention_policy 要求 all。建议主目录与次目录一样显式拒绝 is_symlink，以将失败原因提前说明。

**不是完全透明的 pytest 兼容层。** getbasetemp 仍返回 primary，而被路由到 secondary 的 tmp_path 不在该目录下。当前 `rg` 未发现 tests 使用 getbasetemp、tmp_path_factory 或 `_tmp_path_factory`，因此现有套件未见依赖该父子关系的直接调用；仍不能推广成适用于所有 pytest 插件/下游测试。标准 tmp_path 生命周期的实际保留需用隔离自测证明，不能以静态审查代替。

运行器要求两个实际文件系统不同，开跑总空闲至少 6 GiB、各至少 0.5 GiB；插件每次 mktemp 再检查各自 0.5 GiB。它们是操作预算和提前失败门槛，不是空间硬配额：单测试/非 pytest 临时文件/重复 basename 的长序列仍可能消耗某一 mount；仅日志监测不能保证不会写满。测试开始后不得因空间压力删除旧证据或切成结果拼接。

运行器保持 tests 全目录单次 pytest 命令，先核冻结源码、当前根版本、依赖锁及 CONT34/45 历史 SHA；互斥锁与现有验证进程检查阻止普通重复启动。输出 supervisor、验证命令、JUnit、20 秒进程/空间观察和逐目录分配日志，并在结束校验源码/元数据/历史/插件未变。插件 SHA 有记录但外部 runner 本体仍应另存只读证据副本及 SHA，以便审查运行的是哪份协调代码。

验收前需要真实自测：两个 mount 路由、同 basename 唯一编号、不编号重用失败、越界拒绝、旧目录拒绝、低空间拒绝且不删除、所有原生测试仍被收集、运行结束两侧临时证据保留。以上目前未由本审查者执行。
