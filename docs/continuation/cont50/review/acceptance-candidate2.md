# v0.50.0-rc.1 candidate-2 独立验收

审查者 cleanup_review（本包产品与执行harness的非作者）。状态：**PASS：候选2有限研究交付包独立验收通过，可按已授权范围私有同步；不是完整S1/234条PRD完成或实盘准入**。后端、六旅程、浏览器、隔离包、双根保全及当版I4绑定成交手算补证均有实际终态。本报告只新增验收文字，未改产品、元数据、冻结harness或历史证据，也未启动测试。

## 候选身份与实际执行

458源码完整名单及hash重枚举一致，源码身份 `4248105afc544a5206436634089ee594e9f03a906189c6d06d0191a1e4eefa29`；冻结文件SHA256 `b443c76325243850bc4ad188ceb1b75c4a20a1d8b6ac16107547b6fec4ca28bb`。9元数据、5harness、272非生成包输入逐hash匹配，1597历史文件全部匹配。build/frontend/backend/browser/package协调收据均PASS、exit0，source/payload/history/helper不变；原正常测试未被打断或重复启动。

- build成功；dist三个实际文件的hash、size及完整inventory摘要与成功build收据绑定一致，browser/package前后保持不变。
- 前端44通过、0失败。最终单次后端2953通过、0失败/错误/跳过，1350.71s、2条已说明warning；六旅程另一次6通过。两者不合并成一次全集，也不复用candidate1的2950结果。详见 `candidate2-backend-finite-evidence-review.md`。
- 全部浏览器协调12:45:41至12:53:49 UTC，PASS。静态读取当版validate-release实际调用为**45个Node浏览器脚本＋1个独立storage诊断Python脚本**；日志47条PASS文本含额外子流程，不能称47独立用例。真实API/worker启动、初始diagnose0；stop0后diagnose1是预期停止状态，process_record_removed及api_port_closed均true。
- 隔离包12:54:58至12:55:13 UTC，21项全部EXACT或对应VERIFIED。精确为15份当版认证API导出＋6份本轮实际浏览器下载。输入manifest、21份input/log/result及浏览器独立anchor文件逐hash核验通过。六浏览器输入为account-history、monthly-history、research-integration、period-report、period-history、data-continuity。
- 发行zip SHA256 `16b2a1e4b8578f32c67eb3a154811a63ceb36818367ea00e9dd25b9a80af9427`，实际打开核275个payload的hash/size，额外只有release-manifest.json，无重复路径。隔离包复用锁定Python环境；没有新建独立venv、重新安装依赖、启动包内API/worker、执行升级迁移或备份重启，不作这些声明。

## 原八项合同逐项终点

| 原条款 | 当版直接证据与验收边界 |
|---|---|
| 1 黄金CSV/Parquet一致及原件/单位/恶意解码 | 六旅程直接跨格式规范化对照通过；完整后端Parquet类型、展开限额、超时与原件保留反例通过。仅合成/人工文件。 |
| 2 重复、持久尝试与幂等 | 全集页receipt及独立同key异body/跨域拒绝用例通过；首次接收时间、业务行数与物理尝试分别保留。 |
| 3 两页确认后第三页故障、新进程续接 | 六旅程真实子进程故障注入和重新启动用例通过。不是供应商网络故障认证。 |
| 4 丢响应、乱序与发布前后崩溃 | 全集并发publish/撤回先后、提交后补收据及六旅程提交前崩溃；当版UI真实提交响应丢失查询receipt与同请求重放通过。 |
| 5 连续增量、预算与有限恢复 | 六旅程EXTEND/过时父级；全集真实Parquet子进程timeout进入WAITING并新进程resume；UI显式pause→浏览器reload→重附hash一致原件→resume，预算未重置。真实供应商429/限流仍未验。 |
| 6 更正、PIT与旧研究不变 | 全集非作者两证券三日黄金、六旅程旧report/result_hash不变通过。historical/replay双时钟不同，不把声明available_at当真实来源证明。 |
| 7 撤回/到期、不自动恢复资格 | 全集撤回历史receipt、旧snapshot准入、恢复后旧请求重放；六旅程到期穿越通过。来源资格UNKNOWN不自动升级。 |
| 8 UI固定研究、报告、下载整链复核及拒绝篡改 | 当版CONT50实际worker报告COMPLETED，下载完整页/PIT/报告bundle，外部anchor复核EXACT且wrong anchor拒绝；21项中的DATA_CONTINUITY隔离重建EXACT。 |

八项终点限于本包合成分页/人工文件研究，不把单项正常业务链扩大为所有并发隔离压力或真实供应商兼容验收。

## 独立数值与账户链区别

当版CONT50固定研究下载报告8笔实际合成成交：4次100股买卖价差各0.03，毛收益12.00；8笔佣金40.00，4笔卖出税各0.51共2.04，总费税42.04；初始100000.00＋12.00−42.04＝99969.96，末现金与权益一致、空仓，收益−0.00030040。逐笔cash_after可按这些实际成交重算。这是固定研究账务，不是策略因果效果或真实交易表现。

非作者PIT黄金：原A10→11→12.1、B20→18→19.8；无费用、允许分数份额的每日等权再平衡10000→10000→11000。更正A中日为10后10000→9500→10972.5，9.725%、回撤5%；不能把此假设计算强套到整手/费用规则策略报告。全集对应独立API/PIT例通过。

当前CONT48浏览器integration仅含RESEARCH索引，order仍SUBMIT_PENDING；不能从该浏览器包声称“绑定实际成交→费用→非空月报→完整复核”。旧candidate5 I4证据只属历史。**本次另有同候选2I4直接补证**：13:02:47.958078至13:02:52.168594 UTC单次wrapper/inner均PASS、exit0、identity_unchanged=true，固定新证据 `evidence/bound-account-candidate2`，64MiB runtime/8MiB evidence内，双reserve满足。未将它冒称浏览器链或并入2953全集计数。

读回当版实际manual-golden与非空月报，独立Decimal重算：2900股×10.78＝31262.00，买佣9.38分两次5.00＋4.38；卖100股×11.78＝1178.00，佣5.00、税0.59、FIFO成本1083.00，已实现89.41；现金100000−31262−9.38＋1178−5−0.59＝69901.03，余2800股成本30188.38、估值32984.00，NAV102885.03。与持久monthly-report valuation逐字段相等。其单点monthly_return为null是正确边界，不因非空伪造期间收益。

新native/integration bundle各canonical字节独立SHA等于外部expected_sha256，镜像内容相等；完整报告索引同时为RESEARCH、ACCOUNT_MONTHLY且月报ID吻合。实际复核结果分别VERIFIED_HISTORICAL_BINDING与VERIFIED_HISTORICAL_INTEGRATION，application_count=1、report_count=2；重复成交不改事实，手工退出后拒绝新消费；current_authority_restored=false、资格UNKNOWN。黄金文件SHA256 `ef693b8293ccbc1b3f35ea72983ad840b600342729e7d3772f8a9cf00a53c2eb`。该范围不含所有公司行为/负债旅程，不恢复生产权限。

## 元数据历史语义与保全

RELEASE.json保持不可变候选元数据，verification_status=SEE_FINAL_ACCEPTANCE_EVIDENCE，引用本报告决定验收，不在生成时宣称通过。对比v49没有删除顶层历史语义字段；变更为当前版本/时间/父提交/source身份/checks/源清单/发行说明/business5→6与前版引用。prior_release_metadata独立保留v49原字节，SHA256 `1962351afdef2c30d89166eae40fe0026553626a326e745e839d46e73fb83583`；prior_candidate_metadata另指candidate1，未用候选覆盖前版历史。README保留历史链接，当前入口指CONT50；不将旧S0停止文字当现行停工令。

两根持久保全已实际PASS。secondary132748成员，104018普通文件、1244符号链接、69硬链接组；全流/源复核记录通过，独立重新核两端archive/manifest实际hash及8恢复样本内容/size/mode/uid/gid/mtime一致。primary实际只有3目录、0普通文件，0恢复样本正确标注。primary最终paired_preservation=VERIFIED_TWO_ROOT_FILE_EVIDENCE、同run/freeze/source、source_identity_unchanged=true；第一份旧收据保持当时INCOMPLETE_TWO_ROOT_SET不重写历史。

- secondary archive SHA256 `5445569ee36291bf3866df12ca981820741a862b3e23a9ed6cb9b701601d4fdd`。
- primary archive SHA256 `3f7f4085efdd4861d520b1a43a8f08e4bdce0e39c4e591457483cd7193d6f561`。
- 两根实际allocated：暂存87,904,256 B、workspace87,924,736 B，每挂载低于256MiB；终态双reserve满足。原件和归档均保留。仅单环境文件证据保全，未验证SQLite/WAL联合恢复、完整应用重启或异地第二副本。

## 交付限制

原234需求保持19 implemented/185 partial/26 not_implemented/4 blocked，没有因本包升级完成度；完整S1与PRD未完成。真实基准/行情授权UNKNOWN、Windows/真实接口未验、真实前向0天、实盘关闭。git diff --cached --check退出2，包含冻结产品一处行尾空格、历史快照、原始CSV换行及固定长度receipt填充；未修改冻结代码/证据来消警告，**不宣称静态空白检查全通过**。私有远端同步与读回仍由root执行，本报告不预先宣称已发布。
