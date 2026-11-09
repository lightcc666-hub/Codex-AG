# 受管合成长程与账户只读隔离

被测应用精确提交：4c169caaf266f1cec9d8eb57462e8774b54c5edb。本轮没有修改应用、协议、额度、真实数据或交易守卫；后续提交仅保存本报告与假接口附件。Linux环境，非Windows或浏览器验收。

## A：30次完成，第31次受控拒绝

全新私有目录，3证券/500日历史/最多60次计划，明确自制行情与工作日日历，不代表交易所真实日期。FastAPI TestClient调用实际业务API、RuntimeWriter所有权及真实受监管子进程；FROZEN_PRESTATE_REF_V1、SUBPROCESS_PRESTATE_V1、SEGMENTED_RESULT_V1保持原实现。计时包含独立完整引擎oracle，非生产吞吐测试。

30次完成，每次原输入与冻结重建逐字节相同、实际worker结果与完整引擎结果逐字节一致，持久结果/账本/成交前缀连续。实际重复核验仅第1、25次，均无新增提交或状态变化；第38/50/60次未运行。第25次API75.69秒（含oracle），连同核验与重复请求133.13秒；第30次API94.23秒、整次117.82秒。没有在本轮重复旧新性能探针，history_comparison=null。

第31次HTTP409、SHADOW_INPUT_PARENT_BUDGET，诊断PARENT_READ_BYTES_LIMIT：单次父链累计读取134,228,445B，上限134,217,728B（128MiB），超10,717B。在计算worker启动之前拒绝；这是产品原有预算限制，不是磁盘不足或监控超时，没有抬限额、跳检查、换协议或自动重试。

拒绝不是全请求零写入：留下1个FAILED日记录、1个输入绑定和60,205B计费，新增DAILY_RUN_CREATED/RUN_RESERVED/DAILY_RUN_FAILED事件。绑定30→31，计费3,364,908→3,425,113B。结果/提交数仍30，策略摘要不变。关闭运行后，以无WAL的全新测试库进行immutable/query_only读取，前后SHA/大小/inode/mtime一致；重建账户原摘要确认仅测试last_clock推进1秒，无其他账户字段改变。失败日无compute_process、result/result_ref，不是RUNNING未知状态，也未自动解锁或续跑。

收尾报告及评审创建/查询一致，全部30个已完成档案的原输入和完整结果摘要核验通过；最终历史VERIFIED、131事件、无审计错误。result.json的final_state为审计前129事件快照，不是最终事件数。writer正常关闭，所有本次记录的进程PID均已退出。real_forward_days=0、live_enabled=false。

本轮未达60次，未跨越第38/50次自然大结果轨迹，未测试SESSION持续恢复/任意崩溃恢复/实际行情或券商。30次通过不能外推这些能力；当前500日3证券受管路径仍在第31次被父链预算阻断。

## B：只读账户假接口

与A并行，/root/review_approved_cleanup在独立scratch内完成设计及15项stdlib微测，order_calls=0、cancel_calls=0。root独立读取全部代码和用例，未发现fake-only范围阻断。有效身份/授权期内允许重复读取，6次重复cash/positions均成功；写方法、默认账户、伪SIM/REAL标签、身份/代际切换、过期/伪造/跨实例授权、错账户返回拒绝。

[代码与说明](account-isolation/README.md)只接受精确的自制假SDK；真实账户类型白名单为空，不把客户端标签或MODE_LIVE当供应商认证。只有现金/持仓读取的固定分派，没有订单/撤单分派或任意getattr转发。未注册、未接收供应商凭据、未安装或连接真实SDK、未绕过网络政策。

保存附件时仅将依赖原fixture的绝对路径改为仓库内相对路径，SHA pin不变，鉴权和分派逻辑未改；移动后15项再测通过、下单/撤单仍0。两次是同15项用例，不能相加成30个不同测试。原结果、原失败边界和新路径结果均保留。附件不是生产API、实际账户认证、恶意Python隔离、并发授权或持久恢复实现。

真实接线仍需用户注册/资格和供应商可核验的仿真身份与只读权限；不能从普通证券账户或试用注册本身推断API权限。实际行情读取与本地虚拟资金撮合应分离，供应商写接口不加入只读分派。当前网络和真实数据守卫保持。

## 资源、证据与下一步

长程monitor2080.062秒（约34分40秒），exit0、stop=null；原计划6小时未触发。最低开发盘1,158,688,768B，最低内存余量3,321,839,616B；全/tmp相对本任务基线的采样增量峰值16,044,032B，含并行轻量工作，不是硬配额或A独占占用。六小时是采样停止阈值，另有最多约20秒信号升级等待；审计时间预留为启发式，不能保证任意场景能收尾。此次实际收尾成功。

证据目录 `/workspace/cont54-runs/managed-long-20261109`；新现场 `/tmp/ag-managed-long-hqndlbk5/journey/scene`。journey保留逐日samples、computations、candidates、rejection、result、资源日志；refusal-state-readonly.json记录失败副作用；post-run-checks.json核对174份源码、进程退出与H股文件不变。警告原样留在输出，不将受控409说成60次全绿。没有清理旧现场、项目备份或推送。

独立复核/root/review_action_pit已检查启动脚本、最终结果及只读字段核对；未替代原生Windows/真实市场验收。下一项实质瓶颈是父链累计读取预算，需根据实际字节重复来源设计有界、同次核验内的去重或读取契约；不能直接提高128MiB、缓存跨请求可变治理事实或丢失祖先证据。注册决定未到之前，实际券商账户接线继续关闭。
