# 当前累计研究源码 · CONT11

本版在原交付研究系统上累计包含CONT01–CONT11修复。新增“预测组合研究”：固定已发布模型预测，显式发布组合政策、合成规则和历史研究账户快照，生成整数股目标，运行后台成本后模拟，并逐笔查看订单、成交、现金/持仓事件与净值。现有数据隔离、撤回/恢复、逐预测来源与旧研究功能保留。

**这是研究软件，不是实盘系统或盈利策略。** 新组合引擎只接受明确标记的合成日历/规则；未核验真实规则、未知日期/板块、公司行为和外部资金流保持阻塞。按下一声明开市日的日线收盘窗口估计，全天量不证明开盘可成交。示例手续费/税费/滑点是明确假设，不是当前或历史交易所规则。

安装启动见[README](README.md)：Python3.12、Node24、pnpm11.19.0。Windows运行scripts/install.ps1、scripts/start.ps1；Linux运行bash scripts/install.sh、bash scripts/start.sh。首次安装需下载锁定依赖；包内带构建前端，不含Python/Node运行时、依赖目录、账号令牌、业务数据库或缓存。首次启动在本机生成角色令牌。Windows脚本尚未在用户电脑验证。

先在空目录恢复并试运行。已有运行环境应先一致性备份，使用恢复副本演练；不要用解压覆盖运行中的var目录。旧引用化迁移说明见docs/continuation/cont07/MIGRATION.md。新账户是历史研究输入，不修改已有手工影子账户余额。

本轮范围与最终实际测试、需求状态见docs/continuation/cont11/CHECKPOINT.md；独立验收见同目录review/core-acceptance.md与publication-acceptance.md。完整原要求仍在PRD.md/Plan.md，未完成项保留于docs/requirements-audit.json。下一核心工作为公司行为黄金账本和外部资金流单位净值评价。

源码身份与文件校验以CONT11_SOURCE_MANIFEST.json为当前清单。旧README_CURRENT_CONTxx、RELEASE.json、CONTxx_MANIFEST等均为历史材料，不是本版验收事实。精简仅去除运行目录、缓存、历史截图/补丁副本等，保留源码、测试、锁文件、原始交付兼容夹具和当前证据依赖。具体排除清单见CONT11_SOURCE_EXCLUSIONS.json。
