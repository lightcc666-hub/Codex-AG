# CONT15 独立核心验收（候选2）

结论：批准冻结的逐折开发训练、不可变validation选择、分离最终评价与应用内访问治理软件子集；当前未见未解决实测缺陷。Q15–Q21全部维持partial，不批准全项目或真实策略完成。最终工程索引和当前报告下载另作publication验收，本文签核后不再修改。

复核者baseline_review；没有修改产品源码。独立先验在golden-acceptance.md，实际测试十例在tests/test_cont15_independent.py；失败和修复证据完整保留。实施者的全量运行与本复核者亲自运行的独立测试分别记录，不混同作者身份。

## 冻结证据

最终155文件源码集合SHA256 `20c0e0c56546b9e38f312aaa18d6feb07fe70c1ff67f5f25b5ca6757e26ad30a`，相对CONT14新增8、修改9，无删除。已实际逐文件核对与planning/final-source.json一致，见review/frozen-source-check.json。独立测试文件SHA256 `1459fdef9980a682ff6756740d51b94691ee2664753f6b8d78c93e79f6afa15a`。

我执行最终verify round4 independent-cont15：10 passed，pytest6.60秒、命令8.869秒；v2/JUnit均在review/evidence。root冻结全量记录964 passed，pytest138.21秒、命令139.2秒；10前端与构建通过。领域66、权限恢复41、独立10都是964子集，不相加。最终15浏览器脚本76个记录流程，含API检查组，不能称76个纯UI流程；161.881秒，真实API及worker。旧候选1全量962通过1个clock StopIteration失败，不冒充通过；其源码/日志及旧独立9例证据留在candidate-1。

实际重新检查最终full-backend、frontend-unit/build、managed-browser、legacy-compatibility、process-records v2源码/锁/输入/日志一致性全部PASS，结果见prefinal-record-checks.json；另独立记录绑定相同冻结源码。CHECKPOINT已在完整实际记录后生成。原ZIP兼容与四工作线、17文件变更过程检查通过。engineering-precheck.json的61风险映射、234路由、3冲突无问题；根代理授权我更新本轮priority与regression的current review状态，保存修改前副本，不改历史批准字段。该状态仅指映射的当前回归证据与此前适用范围carry-forward，不假称重新穷尽审核每个历史实现。最终绑定本文的工程记录仍待后续publication验证。

## 独立领域判断

自建60-session、双证券黄金按inclusive端点准确得到F1 train/validation/test=20/8/8，F2=52/8/8，final=16。样本逐日期集合及label_end均核对，不只比较总数。D13标签D15才可用时F1训练剔除一个，F2成熟可用，但迟到D13原行不回填历史特征。纯ridge手算训练mean=1、scale=1，validation选择alpha10、beta=1/6、test x5预测5/3；最终价格毒值不被DEV语义读取，早折测试价100倍不改变该折参数、alpha、候选或训练摘要。

实际训练输入来自登记数据与特征构建，按train.end成熟截止局部拟合，validation在refit_cutoff之前选alpha，不train+val重拟合；模型固定最后预登记折，不挑最佳test。后折因果纳入已成熟旧test时期样本是预先声明的计划，不许可依据已见评分改方案。horizon+1+声明发布延迟是明确保守embargo，同时实际label_end/availability逐样本purge，而非机械一个交易周。

开发路径在Parquet语义读取前日期投影，不构造最终样本；最终读取先预约，仅保留区间和必要lookback，不能凭FINAL身份越过别的未预约seal。数据完整性字节校验不被冒称标签评价；规范化相关输入当前显式不支持，以免跳过原全行完整性核验。无关历史规范化as-of查询已恢复原路径，完整元数据区间零交集才放行，不能只用as-of截断判断后偷偷读取sealed全文件。

真实API独立链执行development→selection→final worker。complete和普通job轮询不含最终predictions/model_metrics，显式final-report/bundle读取追加事件。错误selection_id返回409，正确重复仍原job；最终预约失败/取消/伪造拒绝后也不删除。自洽修改预测并重算上传摘要仍被权威重放拒绝。旧模型和通用全行读取受未释放seal门约束，过去合法as-of可读；重命名计划仍显示重叠历史且fresh/blind false。撤回后历史final content/hash不变、reservation保留、overlay BLOCKED且新运行拒绝。

我直接阅读最终浏览器summary及下载walkforward-bundle.json：实际两折45/18/18与75/18/18，final24；selection的model_sha256与最终报告一致；撤回后的final原content保持不变；实际显式final-report读取记录可见，page_errors为空；bundle记录一个最终预约、fresh_unbiased_evidence=false，未导出原始数据或宣称完全可重建。浏览器样本与独立黄金是不同fixture，不能混报其数量。

## 缺陷与修复评价

独立实际发现并闭合三项产品问题：跨计划FINAL无条件绕过其他seal；既有最终job忽略错误selection；完全不相关计划导致规范化历史as-of回归409。各自初红在second/third/disjoint-normalized-first.log，修复后未放宽断言。另实现者发现的feature decision时间洗白防护有冻结回归映射。测试clock失败单独分类：将batches模块的time引用隔离为SimpleNamespace，而非替换共享stdlib time.monotonic；七个时钟值和6预算耗尽/0实际尝试/6候选断言保持。不是通过修改业务预期掩盖产品缺陷。

## 条款与剩余能力

实际核对需求JSON和CSV逐ID状态一致：12 implemented、176 partial、41 not_implemented、5 blocked，Q15–Q21仍partial。精确适用条款见clause-assessment.md。新walk-forward和分离最终评价软件子集完成，不等于所有旧入口有统一事前研究协议、所有因子/早停/仓位/退出选择都只用development。用户持有历史文件，应用内seal不是OS物理隔离，未知既往访问不是未访问；所有历史研究保持POST_HOC_TRANSFER、fresh=false、blind=false、INCONCLUSIVE。

核心软件仍缺：fold预测直接发布为有训练截止/选择/访问血缘的PredictionBatch并接成本后raw组合账本；全面搜索及压力/多重比较和三态策略门禁；完整统一bundle干净重建与差异分类。不能把剩余任务全写成“等待真实经验验收”。来源是声明/合成，真实提供商与新前向数据也独立未验收。建议下一核心先接固定fold预测→同条件成本后组合，并预登记退出/组合参数避免test调参，再Q20压力与Q21重建。

保持此前Q05/Q22与E006/E013/E014/E019/E021/E022/E028/E040/E041/E063已批准适用软件范围；964完整回归和过程映射未显示其退化。E063当前索引一致性须在本核心之后另审，不引用旧源码索引PASS冒充当前。

## 变更恢复及权限边界

已实际核对私有patch141927字节，SHA256 `64a77dc1941496bddbc5db6d333af1ba0c6688eb9736ef98c4b6f400afed2947`；root隔离应用身份记录显示CONT14 147→155精确匹配，本复核未再次执行其应用。私有source-only ZIP621208字节SHA256 `889809ddb7578ca510e5f45ae212c625f2e05d3e296b88b1e086289c53ed79a4`，没有docs/locks/dist，不是用户安装交付包。

原始Drive ZIP和Library CONT11 v3未替换。没有公共repo推送、发布部署、付费、新凭证、券商或资金操作；live trading禁用。Windows与真实市场/长期前向有效性不由本轮Linux合成软件验证替代。当前无阻断后续私有开发的输入权限障碍；最终publication证据门尚待完成。
