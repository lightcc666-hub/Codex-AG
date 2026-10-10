# CONT27 工程观察生产接口

所有者写入，研究者/只读者只读，worker/evaluator禁止此域。旧权限不扩展。

POST /engineering/defects：job_id、severity S0..S3、reason。只能关联实际FAILED任务，每个失败任务只能登记一次；严重程度为所有者声明而非系统推测。
POST /engineering/defects/{id}/resolutions：verification_job_id、reason。引用后来创建的同类SUCCEEDED任务，由所有者复核；追加关闭记录，不覆盖原始失败。该限制不证明所有缺陷已解决。
POST /engineering/backup-drills：backup_id。只选择服务器既有备份，版本1清单/身份/文件摘要/安全路径/数据库完整性核验，实际恢复到自动清理的隔离临时目录。失败也追加记录；不替换活动数据或安装用户设备。
GET /engineering/observations[/{id}]：不可变带摘要记录。数据位于business.sqlite.engineering_observations，update/delete触发器禁止改写。POST沿用既有幂等键与写协调。

collect_engineering返回severe_defects、backup_drills、interface_compatibility；可用状态AVAILABLE/UNAVAILABLE、原对象id/时间/outcome/provenance/api_path/hash/reasons/facts。兼容性仅关联明确contract/compatib/legacy命名的已登记工程用例组，ENGINEERING_TEST不并入业务成功。有效失败执行仍列FAILURE；证据摘要/源版本失效列UNKNOWN，不替换为0或成功。

P008/E069整条判定由独立验收负责：登记任务缺陷不等于所有线上严重缺陷，真实运行事件不证明真实市场输入；空表不证明无事故。
