# CONT48 研究到本地模拟共享合同草案

状态 FROZEN，2026-10-15。根确认 v47 已发布 `66cd57e`；当前分支 versions/v0.48.0-rc.1。root已冻结主体并授权实现；冻结时未实现/未运行测试。适用上一包规划全部I1–I8；任何受限来源不缩小八旅程分母。真实交易禁用，真实数据与基准资格UNKNOWN，历史本地模拟非前向。

## 来源范围（实际源码）

`portfolio_engine.build_target` 输出不可变target，含 decision_time/valid_until/account/positions/orders/input_hashes；每个orders项有symbol、side、quantity、reference_price_cny、earliest_session、rule_id。`portfolio_research._execution_inputs`可核固定依赖，已有独立报告发布重算。支持PORTFOLIO直接target；COMPARISON通过manifest.config.target_id和input_hashes.target绑定同一个原候选target。比较仅采用预先固定原候选目标，不从获胜臂挑单，不把退出成交、等权或现金臂伪装原目标。COMPARISON须保留全部五臂报告及失败状态。

WALKFORWARD现有连续引擎没有独立发布的完整目标对象，RULE_BASELINE/MODEL/PERIOD_REPORT也不等于可下单目标；本包preview清楚返回UNSUPPORTED_SOURCE_FAMILY。预测本身不是目标。不存在自动将历史末尾持仓变成下一期预测的fallback。完整支持矩阵必须开工前冻结。

## 最小HTTP模型（拟议，统一/api/v1）

`SourceSpec`：family(PORTFOLIO/COMPARISON)、source_id、source_sha256、report_id、report_sha256、run_id、strategy_version_id。服务端按显式ID读取对象及关系表，绝不使用latest报告。PORTFOLIO报告通过portfolio_runs核target/job/report，COMPARISON通过comparison_reports和comparison_runs核plan/job/report及PRIMARY身份。strategy history manifest必须恰好匹配source。

`POST /accounts/{account_id}/research-bindings/preview` body `{source:SourceSpec, execution_session:YYYY-MM-DD}`。无用户数量/价格字段。返回 `{preview,preview_sha256}`。preview含schema_version、mode=LOCAL_SIM、source及完整固定证据、account_id/protocol_sha256/account_head_sha256、account_precondition、mapping_policy、execution_session、items、historical_qualification、current_eligibility、warnings。digest排除动态接收时间，不排除账户head/资格head。

`POST /accounts/{account_id}/research-bindings` body `{source,execution_session,business_key,expected_preview_sha256,expected_head_sha256,approval_confirmed:true}`。锁内重新计算预览，CAS相符后不可变登记，返回 `{binding_id,binding_sha256,binding}`。同key同内容返回原结果，同key改内容冲突；认证owner来自服务端，不信body actor。只登记不下单，不批准实盘或解除STOP。

`GET /accounts/{account_id}/research-bindings` -> `{items:[...]}`；`GET /accounts/{account_id}/research-bindings/{id}` -> `{binding_id,binding_sha256,binding,applications,current_eligibility,current_account_head_sha256}`。历史资格与实时资格分开，不改旧binding。

`POST /accounts/{account_id}/research-bindings/{id}/applications` body `{target_item_id,business_key,expected_head_sha256,approval_confirmed:true}`。不接受quantity/price/symbol/side覆盖。返回 `{application_id,binding_id,target_item_id,order,account_head_sha256}`。唯一消费保持在取消/拒绝之后，不换key重下。操作失败不记成功消费，保留适用领域失败审计。

`GET .../research-bindings/{id}/bundle` -> `{snapshot,expected_sha256,canonical_snapshot_json}`；`POST /research-bindings/verify` body `{snapshot,expected_sha256}`，expected_sha256为用户独立锚点。成功 `{status:'VERIFIED_HISTORICAL_BINDING',current_authority_restored:false,...}`。整体16MiB上限，不截断后声称完整。

## 目标、账户、时间政策

`EXACT_SOURCE_ACCOUNT_NO_RESCALE_V1`：不按新资金重新缩放历史数量。登记预览比较源account与当前账户规范经济投影（现金、冻结、按symbol/取得日/数量/可卖/冻结/参考成本匹配批次，lot_id仅来源标识不强制同ID）。负债、未交付权益、额外参考调整若无法由源account表达则拒绝，不默认0；空仓源必须匹配空仓且现金一致。源account.as_of/目标decision_time与execution_session明确使用历史上海session语义，不用当前UTC日期强制所有历史研究过期。

每项target_item_id由target内容摘要+原orders稳定索引确定，固定symbol/side/quantity/reference_price。execution_session必须在固定账户日历内，满足earliest_session与源valid_until（按上海时区截止），当前账户不能已推进到该日期之后。reference_price仅历史模拟参考价格，不能声称真实可成交行情。规则费用与原ledger兼容性必须明确核验，不兼容拒绝，不悄悄换成本政策。执行重新校源当前资格/STOP/期限/账户及原风控。

逐项应用使账户head变化是正常的：登记冻结原状态，应用使用当前head CAS；只允许本binding此前已接受订单及其对应成交/transport产生的可解释后继状态，外部手工订单、补偿、负债、资金变化使未消费项失效并要求新决策。不能把原研究预留的卖出现金当已到账，真实当前现金不足继续由ledger拒绝。精确允许事件集合/多项顺序黄金需独审冻结；若实现不能证明后继状态则保守拒绝，不静默放宽。

## 事务、迁移与锁序（root负责共享协调）

作者仅将ledger.create_order内部抽取为 `create_order_in_transaction(c,var_dir,account_id,body)`，保留旧HTTP包装及响应；不自开DB事务/锁，不绕过原require_running/风控/唯一订单逻辑。binding应用在同一ledger连接事务内插入原订单与唯一application记录，稳定client_order_id从binding及item生成；幂等返回可在STOP下查看已存在结果，不代表新增下单。

建议root迁移新增三表：`research_simulation_bindings(id PK,account_id,sha256,manifest_json,created_at)`；`research_simulation_applications(id PK,binding_id,target_item_id,order_id,request_sha256,created_at,UNIQUE(binding_id,target_item_id),UNIQUE(order_id))`；`research_simulation_commands(account_id,business_key,operation,request_sha256,response_json,created_at,PRIMARY KEY(account_id,business_key))`。所有表追加保护、列/唯一约束验证、备份/facts/recovery纳入正式schema版本；不在请求静默DDL。必要失败记录可复用已支持的领域attempt机制或root冻结独立表，不能宣称覆盖路由前认证/422失败。

跨库治理来源撤回与应用必须共享协调：建议root统一 account_coordinator(var) → 各DB，治理的append_event及数据/公司行为/文献资格撤回写入口使用相同外层协调，禁止治理先开数据库写锁再反向获取账户锁。只有binding作者加锁不够。root如改用统一版本围栏须给原子证明与并发反例；不能在资格读后释放锁再下单。预览无副作用，register/apply在锁内重查。

## 离线语义及八旅程闭合

research_simulation_replay引用原研究source/report/治理历史+绑定前账户bundle+当前账户bundle+消费历史；纯核验检查source/report/run/manifest/target匹配、目标项目严格从原orders推导、固定时间政策及原始账户投影、唯一消费及对应真实订单字段、账本独立重放与合法后继。重算包SHA后篡改数量、替换source/report、删consume或添加无绑定订单必须可检测；普通账户未绑定的历史订单不能凭缺链接全局误判。历史许可声明始终不是外部真实性证明。

I1入口与固定输入；I2完整集合预算与失败；I3绑定/应用；I4账户和类型化报告；I5资格撤回/STOP/未知；I6实际持久化边界；I7迁移备份代际；I8独立离线反例全部保留。本文作者负责领域模块及必要ledger抽取，root负责共享协调/路由/权限/迁移/恢复/集成报告，UI及独审独占各自路径。未获root合同冻结前不编码，不启动任何测试/服务，不删除目录。终点为一次完整八旅程包及同版最终验收，不无限细碎发布，不声称全部S1或234完成。

## root冻结裁定

费用必须与现ledger完全兼容，不改政策。原账户事件前缀必须完整；仅允许此前本binding applications对应order_id的订单/成交/transport事件为后继，任何其它账户事实变化保守拒绝未消费项。已提交同业务请求优先原样返回，不被自己的head变化或后来STOP拒绝。新增只读GET /research-binding-sources用于显式选择全部已发布source/report/run，不使用latest，不宣称资格。

## 初版实现精确对接补充（尚未经运行）

领域实现文件为 research_simulation_bindings.py、research_simulation_replay.py，旧ledger HTTP委托create_order_in_transaction(c,var_dir,account_id,body)。公开离线函数build_binding_bundle(c,account_id,identifier)和verify_binding_bundle(snapshot,expected_sha256)。snapshot固定{schema_version,binding:{binding_id,binding_sha256,binding},applications:[原表行],account_bundle:{snapshot,expected_sha256,canonical_snapshot_json},current_authority_restored:false}；binding.source等同SourceSpec。root集成索引另附campaign全员历史及纯核验，不能用单源成功报告代替集合全体。

sources目录返回{items:[{family,source_id,source_sha256,report_id,report_sha256,run_id,target_id}],current_eligibility:'NOT_EVALUATED',limit_per_family:200}，不是全部历史审计导出。preview.items固定target_item_id/symbol/side/quantity/reference_price_cny/earliest_session/rule_id。

同账户/同target内容/同execution_session重复登记明确拒绝，防止换binding绕过单项消费；正常同business_key重放仍优先原结果。commands.operation存REGISTER/APPLY，request摘要包含APPLY的binding身份。初态还拒绝活动限制、任何外部冻结、未表达权益/负债/参考补偿。登记/应用成功及领域拒绝复用账户attempt审计；preview只读，不因自己的审计记录使预览CAS失效。

来源报告由现有unified_replay.compute重算，目标由build_target独立重建。当前支持范围继承该复现器合成reference/actions/flows限定；真实来源未适配不能冒称支持。费用与交易单位严格匹配ledger，不改既有政策；参考限价没有真实盘口/排队/冲击承诺。测试仅已编写、AST语法静态检查通过，运行证据由root统一排程后记录。

## 规范JSON传输补充

基础 `/research-bindings/verify` 与集成 `/research-bindings/integration-verify` 均接受可选 `canonical_snapshot_json`；不传时保持原snapshot核验。传入时先限制完整请求大小16MiB，核规范文本原始UTF-8 SHA256等于用户独立expected_sha256，再严格解析（拒非有限值与重复键），以unified_replay.transport_equivalent比较浏览器镜像：只容许JSON数字表示1.0→1等价，不容许布尔/数值互换、字段或值变化。通过后使用规范文本恢复的对象执行原有完整语义核验，不以镜像覆盖原数值类型，不从包内自动填写可信锚点。

两纯函数新增可选keyword canonical_snapshot_json；原两参数调用保持兼容。新增两项参数化传输回归仅已编写，因容量门槛禁止新测试，未运行；不将此前21通过套用到本次修改。

## I7 恢复目录准入（2026-10-16 root裁定）

新preview固定runtime_identity={absolute_var_path,managed_binding_generation,sha256}，sha256覆盖前两项。preview、新register、新apply在账户协调锁内扫描当前库全部binding，任何历史身份与当前目录/managed代际不一致（含旧未发布候选缺身份）均拒绝SIMULATION_RUNTIME_REVIEW_REQUIRED。已提交同业务key只返回原历史结果，不消耗新目标；离线核验仅校历史结构/摘要，不据此恢复当前authority。此版本不提供自动再批准或自动迁移身份。

此门禁覆盖新隔离目录及managed代际改变；未托管同路径原地替换快照不能仅靠path摘要识别，不宣称通用防回滚。I7只在新目录恢复，不覆盖原目录；原未知订单、撤回和STOP仍分别保留。新增tests/test_cont48_admission_recovery.py包含Linux双进程withdraw/STOP与apply两个方向（4项）及一致性备份恢复（1项），截至写入仅AST静态解析，尚未运行，不把此前35项通过套用到本次修改。
