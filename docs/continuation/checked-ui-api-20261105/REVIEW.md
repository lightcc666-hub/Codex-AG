# 独立复核

/root/review_action_pit 最终复核通过，独立4项loopback测试全部通过。实际api.ts+组件处理器的401/403反例亦通过；其transport为确定性模拟，不冒称实际服务器授权撤回。

主体链路确为真实helper/component处理器/api.ts及loopback uvicorn；模型和paper为真实业务逻辑。只有React状态和丢失响应模拟。token通过stdin，不出现在命令参数或输出。测试结束无对应uvicorn残留；fixture具有finally终止、超时强杀、socket/log关闭。

首次401重试解锁失败已保留。403独立脚本初次固定setImmediate等待误判0次请求，改为依据busy状态轮询后通过；最终证据为final2，未以误判修改产品逻辑。未跑全套、未使用浏览器。
