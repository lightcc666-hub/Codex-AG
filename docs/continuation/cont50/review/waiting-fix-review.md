# WAITING 修复独立只读复核

复核者：`/root/cont50_release`，非本次WAITING补丁作者。2026-10-16读取实际应用源码、3个新增后端测试、浏览器旅程及既有执行证据；只新增本报告，未修改产品/测试/harness，未启动任何测试。

最终结论（10:13 UTC UI第二次终态后读回）：WAITING定向修复已验证，第一次UI旅程顺序缺陷已关闭；产品理由必填守卫保留。candidate-2最终全集仍受容量阻塞、尚未运行，不能发布。candidate-1的2950通过不是新源码通过。下文第一次失败分析作为历史证据保留，后附第二次验收事实。

## 实际代码复核

- `data_continuity.control`：先返回既有不可变控制收据，再做新动作CAS；旧pause响应在resume后重放不会重新暂停。新增pause仅接受仍有尝试额的RECEIVING，WAITING原因限定为主动暂停或真实受限子进程超时；resume继续验证来源摘要、当前有效期、撤回事件版本和父快照有效性，并检查原尝试/原字节预算及剩余页。未重置游标、固定计划、规范化规则、计数或预算。
- `accept_page`：只在无已提交页收据、同页仍接收、真实`PARQUET_TIMEOUT`且有剩余尝试额度时持久化WAITING；REJECTED attempt与WAITING同业务事务保存。其他格式/完整性失败不被冒充可恢复超时。已提交页失败仍保留原成功收据。
- pause/resume/页接收均由`coordinated_mutation`先取得跨进程准入锁再进入数据库，暂停不会越过正在执行页的安全提交点。控制不会自动重试处理，也不增加供应商、凭据或实盘能力。
- `security.py`：pause与原cancel/resume同为owner专属；准确注册domain receipt路由，保留传输幂等键指纹冲突检查。研究者不因普通研究写权限获得暂停能力。
- `DataContinuity.tsx`：显式三按钮、理由必填、预算耗尽不可续作、来源BLOCKED禁resume，范围说明明确是主动暂停/本地Parquet超时，不冒充供应商限流恢复。

## 已读回的后端证据

`evidence/waiting-fix-attempt1/result.json`记录单次定向命令运行3个测试文件，退出0、source_unchanged=true；pytest日志为 **29 passed, 1 warning in 18.92s**。JUnit实际29例，无failure/error/skipped。本复核逐个核对收据335个源码hash与当前文件一致，读取source.tar.gz的335个普通成员内容hash与收据一致。对照candidate-1，该Python范围仅data_continuity.py、security.py及test_cont50_data_continuity.py变化；TSX/browser另按以下hash独立绑定，不把335个Python范围冒称完整产品冻结。

新增3测试分别覆盖：公开API主动暂停/续作且已收页及预算保持、旧收据重放；权限/CAS/撤回/取消终态拒绝；真实子进程超时与新进程读取WAITING并执行同一控制函数，随后真实受限解码继续原计划。

最后一例以真实sleep子进程替代解码命令并缩短timeout，确实触发TimeoutExpired及kill/reap；续作在新Python进程直接调用受锁保护域函数，不是完整HTTP服务冷启动，也不意味着真实供应商超时或Windows保护已验证。后续成功解码未使用超时替身。

证据摘要：

| 文件 | SHA256 |
| --- | --- |
| waiting-fix-attempt1/result.json | c080724b36e95e04847fbec8ce1233cb25a218862a58b483dae9b0386175fcf9 |
| waiting-fix-attempt1/result.xml | 43af2cb7ab5ec85c774a44d81c86763c50f419b7d0d4c67723116a000087c9ed |
| waiting-fix-attempt1/pytest.log | 4eee3630c26b9a51dd7e55c1b0e55149c7ddb79d8e98777accc4d0c594512ff0 |
| waiting-fix-attempt1/source.tar.gz | 19666a7c5bd4b8591d8899ac3f1e69c60742a8f32b25ecb5eece730454b404d4 |
| apps/api/data_continuity.py | f481dfaac4238296d47f23c0bab7356abeee82cc0f902a96f4b00ce89aaf4dcf |
| apps/api/security.py | 58d8604744ec0ef0e44a633cb95f5afe8d0dc9c0f8ac233741b7dd9cb69ad982 |
| tests/test_cont50_data_continuity.py | a18d43cb4a7d1ea7c26f0a68749a09014a4be568e0805c886ce3ac5218c5eb61 |
| apps/web/src/DataContinuity.tsx | e3c95c319e066fd7b824233a5b5776df04ce1eb123e40f6e205deffdbd4f797e |
| apps/web/tests/cont50-data-continuity-browser.mjs | d721a904ad25f260d3c567b3c55dd8195066bcb94fa046123126646cd51fcc85 |

## 历史发现：UI第一次预检失败（已由第二次验证关闭）

读取时 `waiting-ui-attempt1/result.json` 已终态exit1、source_unchanged=true：build/start成功，cont50-browser失败，stop成功。日志明确等待“按原预算显式续作”enabled超时，实际按钮disabled；失败截图、响应及原页文件已保留。

源码原因：browser在主动暂停后reload，随后尚未重新填写治理理由就断言resume enabled；组件按`!reason.trim()`正确禁用，浏览器reload会使本地reason为空。脚本在该断言之后才填写恢复理由，所以该失败不能用于推断API恢复失败，但确实阻塞浏览器验收。

最小建议（本复核未修改）：reload后先断言空理由不能续作；填写恢复理由，再断言按钮可用并继续原计划。不要移除组件的理由必填守卫，不跳过实际resume或页面重新附加原件的旅程。保留本次失败目录，使用新的有界尝试留证。

浏览器保留进度校验包含固定plan/spec、source/parent/converter身份、确认游标、计数、收据、attempt及发布意图；重附的合成原页逐字节hash匹配预先冻结计划。它明确记录browser reload而非服务器进程重启。该设计本身可接受，但当前执行未走到成功终点。

## 发布边界

candidate-1源码身份`c6b2b1356f269c9df157f59edfe39c1ab712cf1266ce62e8bc6e3e268d5a98be`的单次2950通过、另6项有限补验、此次29项定向验证必须分别绑定身份与范围，不能拼成新源码最终全集。修复后仍需candidate-2独立源码/元数据冻结、完整适用全集、全部浏览器、21项隔离包及独立验收。当前容量不足不授权删目录或降低workspace1.25GiB/tmp6.75GiB门槛；不发布，不宣称Windows/真实行情权限/前向观察完成，实盘保持关闭。


## 第二次UI终态与最终复核补充

已实际读取 `evidence/waiting-ui-attempt2/result.json`、`cont50-ui-summary.json`、`cont50-ui-pause-resume-progress.json`、浏览器日志及三个重附原页。运行build/start/browser/stop均退出0，browser从10:12:56 UTC启动并在10:13:06 UTC前完成；总体exit0、source_unchanged=true。stop后的diagnose退出1、DEGRADED（进程记录已缺失、健康端口无效），不是运行中健康PASS，报告不隐去该结果，也不把它解释为供应商就绪证据。

对比两次UI的253文件身份map，唯一变化为 `apps/web/tests/cont50-data-continuity-browser.mjs`，当前SHA256 `eaebea5fbec760d578c5e4a1860cfbad0d680e4f669d949a63d6183ac6157d25`。变更只将空理由时期待enabled修为先确认理由为空且disabled，填写理由后再断言enabled。实际产品TSX、API和安全守卫未变。第二次253文件map与当前一致；后端29项原335文件map也仍与当前一致，后端定向结论继续适用其原范围。

进度证据实际呈 `RECEIVING → WAITING → RECEIVING`；其列出的全部固定进度字段前/中/后一致。确认游标仍在第1页后：next_sequence=1、accepted_rows=10、accepted_bytes=1941、processing_attempts=1。原页3个文件的实际字节SHA逐项等于冻结计划的restored_file_sha256。记录browser_reload=true、process_restart=false，明确不冒称这段浏览器刷新完成服务冷重启。

summary为PASS/actual_backend=true/SYNTHETIC_PAGED，后续报告COMPLETED，完整报告复核EXACT，page_errors为空；包含暂停→reload→原预算续作→原页重附→后续丢响应恢复→发布→固定研究与完整复核旅程。资格仍UNKNOWN。

| 第二次证据 | SHA256 |
| --- | --- |
| result.json | 31075d49e47554d6adc7b5976f642ba9dd64ec18c3410f2a666924876f9f9685 |
| cont50-ui-summary.json | 586540cacce032ecd8c82fda0f28ebfca2624fbe01e476bdc8f701425fd9c93b |
| cont50-ui-pause-resume-progress.json | 34e853e6c014ddc502f49cff0ca86e834bf9df4e24f108bf6f6afeeccf6cc2d7 |
| cont50-browser.log | a55289a04622fce5050d4dd65b6e14f3175ddaf48f53ed995c81bf7d42ec4940 |

第一次失败不删除、不改写为成功；本补充关闭其UI顺序问题。最终范围仍是29项定向＋一个当前浏览器旅程，不是新冻结源码全集、不等于全部浏览器或21项隔离包。容量门与candidate-2发布阻塞保持不变。
