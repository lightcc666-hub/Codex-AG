# CONT50 Parquet 非作者代码审查

范围：只读 raw_parquet.py、raw_normalization.py、raw_inputs.py及当前test_cont50_parquet.py；未执行测试、未改产品。结论：本轮未发现明确代码级硬资源限制、类型或Python扩展反序列化绕过；仍有验收证据缺口，不能据静态检查宣称完整验收通过。

资源边界：Linux子进程在import Arrow前设置AS=1GiB、CPU=10秒、FSIZE=32MiB、CORE=0；父进程固定15秒timeout。固定解释器-I与固定脚本，无用户路径/参数；精简env不继承应用凭据变量。元数据和schema解析亦在子进程，footer≤1MiB、列≤32、rowgroups≤128、rows≤100000、batch≤1024；输出总量32MiB且父进程再次核查。限制的是子进程地址空间而非整个API峰值：父进程还持有原件、输出JSON与Python行对象，不能把32MiB说成全流程内存上限。没有OS网络隔离，不应宣传为完整安全沙箱。

类型/反序列化：禁用并注销legacy Python extension自动加载，检查扩展类型和扩展metadata；拒绝嵌套、binary、float等类型；金额只允许严格字符串/int64/decimal128，日期和带时区时间显式转换。原单位转换和DailyBar校验继续执行，服务端received_at覆盖声明ingested_at。输入对象不进入应用模块执行。

失败保全：现有upload_raw先保留原始bytes及声明；normalize在解码前持久STARTED，捕获HTTP/资源错误后记录FAILED，不创建成功快照。静态代码链路支持，但需要真实API失败旅程验证。TemporaryFile输出属于派生中间结果，退出或异常不会返回部分行作为成功。

兼容性：CSV/JSON分支未改；converter_hash增加raw_parquet.py且源码变化，旧normalization replay将按现有规则CONVERTER_CHANGED而拒绝冒充旧转换器。历史dataset与原件读取不因当前converter hash变更主动失效。发布说明须披露旧版本重放需原版本，不能宣称跨版本重放不受影响。

待补证据（具体测试缺口，非已观察产品故障）：

- 当前timeout测试仅mock subprocess.run，不能证明实际进程超时终止/回收。需有界实际子进程故障注入证据或明确该项尚未验证。
- 当前类型参数化尚无恶意extension metadata反序列化/无副作用案例，需针对旧Python扩展路径验证拒绝。
- 当前upload仅验证Pydantic声明，缺API upload→normalize失败→原bytes/hash可下载且FAILED attempt保留的集成链。
- 1GiB启动兼容及实际压缩小/解码大拒绝必须用真实运行结果记录；本审查不把源码中的limit常量当实测结果。

Windows路径按503拒绝，仍为未验证平台；无真实行情权限、前向效果或实盘批准声明。
