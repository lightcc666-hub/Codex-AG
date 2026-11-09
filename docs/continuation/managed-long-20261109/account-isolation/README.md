# 仅本地假接口：账户只读隔离设计

默认关闭；真实账户类型白名单为空。只接受自制的精确ReadFakeSDK类型和fixture身份，只分派显式账户的现金/持仓读取，没有通用方法转发、默认账户回退、SDK登录或交易分派。SIM/REAL/登录成功等标签不授予权限。内存授权与实例、身份、代际、有效期绑定，前后核对；有效期内正常重复读取允许，旧/伪造/跨实例授权拒绝。

本目录复用已审查并固定SHA的相邻history-batch-20261108/myquant-prep/fake_adapter.py；相对路径便于在完整仓库中复现。没有复制整个项目或第三方SDK。执行 `python -B -m unittest test_readonly_isolation` 可运行纯内存样例，无需供应商或账户。root将原scratch绝对路径改为相对定位，鉴权与分派逻辑未改；原15项结果和路径改动后的15项结果分别保留，不能合并成30个不同测试。

代码中的cash_for、positions_for、FixtureIdentity、ReadGrant、FixtureClock均为项目测试契约，不是已核验供应商方法/字段/认证。get_cash/get_positions是此假调度器的方法名。固定函数可避免实例方法误替换，不能抵挡任意同进程代码修改；不是恶意Python沙箱、实际SDK权限边界、并发认证、持久恢复或真实账户验收。固定现金1000.00与空持仓只是自制响应。

真实接线前需核实供应商和版本、服务端仿真身份/命名空间及账户权限；资料不足继续为空白名单。优先只读凭据/独立行情接口，不能靠客户端角色标签或Python方法白名单证明实际SDK没有写权限。交易/撤单代码不加入读取分派，虚拟资金撮合留在独立本地账本。用户注册、资格和本地凭据配置尚未进行，不应通过聊天提交凭据。

独立代码生成与测试：/root/review_approved_cleanup；root已静态复核全部代码和测试，仅认可上述假接口范围。原证据在/workspace/cont54-runs/managed-long-20261109/account-isolation。
