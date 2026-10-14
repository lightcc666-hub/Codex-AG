# 独立初轮结果

`round-2/independent-initial.json/log/xml`：27通过、1失败，pytest11.75秒/wrapper12.921秒。不启动真实服务。失败为预注册的索引漂移：将修订failure_id索引变成不存在ID并恢复原DDL触发器，原失败GET仍200空历史/head=base。过滤后校验遗漏孤儿行，可能令DISPUTED静默消失。必须修复读取入口的全表索引/绑定验证；不能把反例改成接受200。

已通知root和API实现者。其它权限、并发CAS、同key跨head重放/不同内容冲突、明确争议解除需新批准、原UNKNOWN及job不变、未知归因不能人工洗白、marker丢表拒绝、4→5来源缺失拒绝等通过。增加“删中间一条后仍保留末条”的链间隙反例供修复重验一并验证。整体验收PENDING。
