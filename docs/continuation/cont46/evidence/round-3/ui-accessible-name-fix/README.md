# 第三轮真实浏览器发现后的产品可访问性修正

已读取 browser-attempt1 原始错误JSON及截图：页面正常显示表单，无pageerror；getByLabel集合数据快照 exact超时。Field包裹label包含select options内容，缺少稳定显式可访问名称。

给 ResearchCampaign 所有select（快照、成员家族、读取集合）、CampaignBinding 两种select（集合、固定成员），以及同用户旅程WalkForwardResearch原始快照select添加与可见描述一致的aria-label。未放宽浏览器断言。

build-7：cwd /workspace/Codex-AG，`npm --prefix apps/web run build`，工具退出0，构建PASS。随后root指出资格文案只覆盖数据层，故精确改为“当前数据快照资格 / 数据层允许新任务”，并提示实际执行还需原任务来源、STOP与预算门禁。build-8相同命令退出0，当前构建PASS。

未启动任何浏览器/API/worker；修复后的真实浏览器尚待root执行。未重复前端全集，先前32项测试只为先前源版本证据。
