# 首次研究操作与交付盘点

基线0518e213，分支continuation/research-first-use-20261106。代码在/workspace/Codex-AG-action-pit，不包含原线程未推送成果，不修改冻结84314530、不推送；未执行浏览器、真实行情或实盘。前轮默认合成var可能初始化的历史记录保留，本轮显式使用新隔离目录且未创建业务runtime。

已完成：现有offline-research.py新增--example，五份输入均绑定仓库附带样本，不可混用自定义路径。仍需显式--confirm-self-authored-research，仍调用原research函数完整校验。中文完成/错误提示保留JSON兼容与原error_code，新增会话及模拟成交计数；独占输出保护不变。没有增加新引擎或孤立安全层。

实际执行`.venv/bin/python scripts/offline-research.py --example --output /workspace/cont54-runs/research-first-use-20261106/合成研究报告.json --confirm-self-authored-research`完成：80会话、54模拟成交、0前向天数、无账户与业务runtime。报告路径/字节摘要见report-evidence.json；详细JSON留在隔离运行目录，不混入用户数据。

`ASHARE_VAR_DIR=/workspace/cont54-runs/research-first-use-20261106/import .venv/bin/python -m pytest tests/test_offline_research.py -q --basetemp=/workspace/cont54-runs/research-first-use-20261106/pytest`：11通过，1既有警告，3.10秒。新增实际CLI旅程覆盖异工作目录与中文输出名、未确认拒绝、成功、重复输出不覆盖、混用输入拒绝；原有许可/损坏/未来修订反例保留。

/root/review_action_pit只读独立复核通过：原许可和输入检查未绕过、输出保护保留、文案无账户或前向误称。独立复核未重复运行测试。manage check本轮五项通过；只证明当前依赖/产物存在与Linux时钟可探测，不证明发行包同源或浏览器验收。前端未改不重构建，未重复整套后端。

用户交付说明见../../RESEARCH_QUICKSTART.md：Linux研究候选已具备可用计算路径；Windows离线命令尚未实测，完整工作台门禁仍关闭。原生持久化/ACL/恢复、获准浏览器验收、原线程成果接回与外发确认分别标明。下一实际交付工作是精确提交的无敏感数据发行清单及新目录复验，不是继续增加替身抽象。
