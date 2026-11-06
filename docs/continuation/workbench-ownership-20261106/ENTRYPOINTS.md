# 生产运行目录写入口盘点

本轮基线b0297df2，独立分支continuation/workbench-ownership-20261106。自动SQLite调用清单见sqlite-entry-inventory.json，以下为人工判定，不能把文本扫描当成形式化全代码证明。

| 入口/事实 | 收口方式 |
| --- | --- |
| main:app导入、main:create_app及受管factory | open_runtime(role=api)与create_app在初始化前检查所有权；已有标记必须属于当前PID/有效fd/相同inode。无标记legacy兼容不代表已受管 |
| core.database/db、账户协调、core.connect | 入口和提交/保存点释放前校验；返回OwnerConnection/OwnerCursor保护现有execute/多条执行/script/commit路径；失去所有权回滚。此封装不承诺任意SQLite原生功能隔离 |
| 原件、产物与凭据 | retain_bytes、产物安装/隔离/激活/提交后发布、tokens_for、atomic_json核验；正常worker计算只读，通过HTTP提交 |
| 备份恢复 | API owner协调备份；备份记录workbench_managed，恢复到新空目录时持同锁并保留永久标记，不复制锁文件内容。拒绝备份路径包含锁标记 |
| queue_clock_recovery、library_index_recovery | 已标记目录在原生命周期/安装锁范围内再取同一RuntimeWriter；非阻塞竞争拒绝，保留进程归属、epoch、STOP/费用等旧检查；raw SQL通过owner_connection前后核验 |
| release迁移、费用结算、停止副本 | 直接写SQLite入口显式核验/使用owner_connection。无owner标记目录拒绝，不能绕过；新孤立未标记副本仍按原协议处理 |
| paper/离线样本/离线研究与10个replay报告CLI | 写报告前核验输出parent全部祖先标记；只独占新文件。修复两处write_text最终路径符号链接绕过。工程记录可选报告同样保护 |
| supervisor进程记录、日志、协调锁 | 保持既有生命周期锁与受管PID身份协议，属于启动控制面，不由API数据库写锁承包。不能把所有文件都声称为单一进程写入 |
| 只读SQL、内存schema、测试/浏览器故障夹具 | URI mode=ro保持可读；内存schema无运行目录副作用；故障脚本只用自建临时目录，不是生产入口。本轮没有执行浏览器 |

永久标记为.workbench-writer.lock，不因退出或崩溃删除。校验全部祖先，嵌套标记不能遮蔽父目录；fork后主动关闭继承fd并清除子进程登记。首次接管已有sqlite或凭据的未标记目录明确拒绝，防止旧非协作进程继续写；尚未提供有安全证据的旧目录迁移流程。新空目录和已有受管目录可按原管理入口运行。

这是项目协作协议，不是对同UID恶意Python、手工sqlite、删标记或任意OS写入的沙箱。不得拿旧版本代码指向新受管数据来绕过协议。提交后产物回调失去owner会拒绝发布，但已经提交的数据库事实不能虚称回滚。

已知兼容限制：release绑定与新workbench标记组合的独立worker写release-worker.json会被通用atomic_json守卫拒绝；缺少专用身份发布/所有权交接协议，保持关闭而非增加例外。旧未标记release路径保持原机制；本轮不宣称该组合已支持。
