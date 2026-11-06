# 候选 Job 受限握手独立审查

最终本轮范围未发现剩余阻断。新增 tests/test_independent_job_handshake.py 独立 11 项，加主 2 项共 13 passed（2.29 秒），日志 deadline-final.log。显式独立 ASHARE_VAR_DIR/basetemp；只有 socketpair 与 JobDouble，主测试中的 Linux 合成传输子进程也不运行真实服务。没有 Windows、浏览器或真实数据。

发现并修复：start_job_candidates 原先在核验进程 PID 前取得服务 RLock，与既有 serialized 先 PID 后锁约束不一致；fork 继承锁可造成无法拒绝的等待。独立禁止触锁反例失败已保存在 first.log；修复为取得任何锁前校验 service 与 supervisor PID 后通过。该证据是确定的检查顺序反例，未假称实际 fork 死锁演练。first.log 的另一个失败是超长帧安全关闭引发 ConnectionResetError、测试最初未接受预期 reset，属于夹具问题，已更正。

独立覆盖：正常 CHALLENGE/READY/GO 严格顺序、角色摘要篡改、对端 EOF、超长帧、READY 持久化失败不 GO、owner 丢失、新 owner 换代后旧会话拒绝、真实约 2 秒等待超时、READY 落盘后模拟超过截止时间不 GO、第二角色拒绝后两 Job/通道/pin 清理、PID 更改前置拒绝。正常 GO 的对端实际收到时断言 READY journal sequence 已是 3。

静态核对：challenge 覆盖 role/request/session/owner/process/runtime/nonce，以及 request_sha256 绑定 executable/cwd/env；READY 用摘要与 nonce 精确匹配。BOUND_SUSPENDED 持久化和替身 resume 先于 challenge；READY 持久化、owner 复查与 deadline 复查先于 GO。候选 journal 增加 READY 顺序，pin 文件限额只准整数 4 或 5。Native 后端及真实业务入口依然拒绝。

边界：这是显式测试传输协议，不是实际 Windows 子进程身份验证，socket 对端不等于 JobDouble 所描述的 process。第二角色失败时第一角色可能已收到 GO，控制器通过失败清理收口，不提供两角色原子同时执行承诺。READY 收据不能证明 GO 已被对端接收；断连仍是未知执行结果，不能自动重试恢复。tree_exit_proven、native_windows_verified、recovery_allowed 保持 false，不能用本地会话与收据替代存储新鲜性和原生 Job 闭包证据。

SHA256：
- scripts/windows_worker_service.py: 3bf213a4f2bdbc5d6bf9f86ebed1566e927a61bbdc5f0616eca8e07aa6182385
- scripts/persistent_supervision.py: 2e08fec75bc9eda85d165ff7516a9bbc5df86190cec077c720cf73f35fd29eed
- scripts/windows_job_supervisor.py: fe402d8d26dd7321e040b463ee7a0a531d5c5af64f31a4d109917d382f428fc0
- scripts/local_evidence_pins.py: 741024318a7d2699cb2be3dd75db00463c789df824dfb2322c01d683a3e6cf29
- 独立测试: 2586331434e2098b3aad0c758395a30bad964df7f1ed39792fc289f4e7173efb
