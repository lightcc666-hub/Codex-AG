# 已有研究环境的产物迁移

本说明是待用户在自己的副本执行的操作，不表示已部署或修改用户电脑。仅适用随包支持的旧研究数据库格式；未知模式、损坏产物或缺失原始文件应停在明确失败状态，不能把文件存在认作成功。

先按原有 `scripts/stop.ps1`（Windows）或 `bash scripts/stop.sh`（Linux）停止服务。保留原目录；建议先在原备份恢复出的隔离副本上演练。命令需要显式传入已有运行数据目录，不能只传项目目录或新空目录。

Windows PowerShell：

```powershell
.venv\Scripts\python.exe scripts\migrate-artifacts.py migrate --var-dir var
.venv\Scripts\python.exe scripts\migrate-artifacts.py status --var-dir var
```

Linux：

```bash
.venv/bin/python scripts/migrate-artifacts.py migrate --var-dir var
.venv/bin/python scripts/migrate-artifacts.py status --var-dir var
```

首次迁移自动创建跨数据库一致性备份，并真实恢复到临时隔离目录、验证数据库与文件。每个转换对象还必须和备份中的原行完全一致；只验证备份文件哈希不足以授权覆盖后续修改。存在进程记录时命令拒绝继续，应使用既有生命周期流程处理，不能通过删除记录假装服务已停。

默认每次处理至多100个待迁移对象。若输出 `has_more=true`，用刚才输出的 `backup_id` 继续：

```bash
.venv/bin/python scripts/migrate-artifacts.py migrate --var-dir var --backup-id backup_具体标识
```

Windows使用前述Windows Python路径。`PARTIAL` 或非零退出码必须查看 `failed` 中具体对象和原因，不能当成全部完成。新备份不能自动替代已开始迁移的原始覆盖证明；故障续迁移优先复用开始时的已验证备份。修复缺失文件或产生新业务写入后，先核对迁移记录与对象状态再行动。

每行迁移都有稳定迁移ID。需要回退时明确指定：

```bash
.venv/bin/python scripts/migrate-artifacts.py rollback --var-dir var --migration-id migration_具体标识
```

回退核验原始快照摘要，只恢复仍等于该迁移所记录状态的对象；有后续修改或删除时拒绝覆盖。回退保留迁移历史，旧行回到兼容读取状态，不伪造历史发布。采用过的原始行情/模型字节不会被恢复清理移动。服务重启可恢复已提交但未完成发布的意图，不重复执行任务或重发外部调用。

迁移包括已支持的行情、模型、手工/任务解析与译文、已完成幂等响应及任务结果。未确认请求键保持未知结果，运行中任务保持原状态；失败任务的已验证部分结果仍显示失败。正文与任务响应通过已验证文件引用还原，旧全文缓存重建为书目索引。发布清单明确记录当前验证采用时间，不补写旧版曾经历STAGING的历史。

验证范围为私有Linux工作区及独立旧格式夹具、原始交付版生成的数据。用户Windows机器、真实供应商和真实用户目录均未操作。实盘继续关闭。
