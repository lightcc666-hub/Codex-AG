# Windows首发核对（当前续作，不含原线程未推送成果）

| 条件 | 当前代码事实 | 后续动作 |
| --- | --- | --- |
| 队列时钟 | apps/api/queue_clock.py sample()明确要求linux与CLOCK_BOOTTIME，使用/proc、machine-id、boot-id；不满足抛QUEUE_CLOCK_UNSUPPORTED_PLATFORM | 接回原线程已有跨平台时钟成果，再真机检验；不得关闭守卫 |
| 启动与诊断 | scripts/manage.py已有Windows分支，但队列时钟不健康时保留诊断API且不开worker，不能当完整研究服务可用 | 适配后核实start/diagnose/worker heartbeat/stop/restart |
| 安装 | scripts/install.ps1仍直接创建venv、安装锁定依赖和构建；没有本工作区可核验的原线程预检/旧产物保护成果 | 先核对原提交/补丁及摘要，不重复覆盖 |
| 凭据与进程 | security.py chmod0600不是Windows ACL验收；Windows进程及重启控制没有本轮真机证据 | 普通用户权限、凭据保护及恢复路径实际验收 |
| 图形使用 | 本轮Node/SSR/loopback验证，不是浏览器操作 | 现有浏览器拒绝保留，不借新环境绕行 |

最短路径：接回原线程成果 → scripts/manage.py check → 修复实际平台缺口 → 真机API/worker与受权界面旅程。当前不能发布Windows已可用安装包声明。Linux已有合成研究链可用；本轮显式带入训练快照减少再次查找/填写ID，同时防止默选错误数据。
