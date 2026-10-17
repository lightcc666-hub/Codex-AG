# candidate-2 第二次完整浏览器失败与后续容量独审

只读检查失败日志、源码、实际磁盘及已保全体积；不跑测试、不改产品/API/冻结输入。结论：**当前有限包未通过；修复后新候选完整验收容量真实阻塞。**

## 实际失败与根因

round-4-browser-retry1/final-browser-coordinator.json为FAIL/exit1、inputs_unchanged=true，原source01ff915d与freeze5e0ffa96身份保持。日志在browser-cont52-stress.cjs:18出现raw.items.map TypeError；保留runtime API日志末段明确POST /datasets/demo为201，随后共享demo的GET /rows为409。脚本直接json()未验证response.ok，再假定items存在，所以隐藏了实际受阻响应。

load_rows调用research_access.read_bounds；既有前序旅程注册全局holdout窗口。read_bounds按所有注册窗口日期重叠判断，而非只按dataset_id，因此demo复用遭封存是现有正确守卫。新fixture必须独立自著并使用与前序全局封存窗口不重叠的日期；仅换dataset名称/hash不够。不得更改/绕过守卫、删除注册或降低响应检查。后续回归应在已有封存状态下检验，不能只重复干净实例独跑。

stop exit0、diagnose exit1预期停止态，lifecycle-managed记录process_record_removed=true、api_port_closed=true，原失败现场保留。browser尚未完成47Node+1Python，不能把前段PASS拼成整体通过。

browser-cont52-stress.cjs属于source_map；其修复产生新测试身份，必须新candidate冻结及完整适用后端/前端/全浏览器/包验收。candidate2后端3042通过只属于该旧冻结，不能转记新候选。

## 真实容量

当前workspace free11956023296B，tmp9433686016B。candidate2 backend allocated5779365888B、du apparent5425045166B，尚需完整持久归档及恢复。前轮实际archive749959962B+恢复allocated5785407488B=6535367450B，可作同规模粗估，不能当新压缩上限保证。

仅candidate2待保全、新backend与其新完整保全，加2GiB reserve的粗下限为：2×6535367450+5779365888+2147483648=20997584436B，较当前workspace缺9041561140B。尚未计开发/browser/导出/证据、包及增长，不能把这个缺口称完整新环境预算。tmp不能抵扣持久归档/恢复所需workspace。提高累计监测上限不能产生实际空间。

## 可继续的有限工作

1. 小型脚本fixture修复与静态独审，保留全部失败；明确登记尚未全验收。
2. 完成candidate2后端现有现场完整归档/恢复，再按互不重叠根保全开发及两个浏览器失败、全部证据；以剩余真实峰值预算选择次序，原件不删除。归档/恢复用现有显式cap与全内容核验。
3. 汇总恢复收据、逻辑/allocated/archive/restore实际量，最终重新df；不能预先承诺还能启动新全集。
4. 新候选全量验收等待额外可用空间或另一个受支持的新环境。旧环境/本环境及全部归档均保留，不搬空、不删除。若需要新的外部环境操作，按父线程工具与授权安排，不在本审查凭空执行。

现在不发布v0.52至main/版本分支作为通过成果，不预填acceptance。真实来源/Windows/前向0/60交易日等总体外部限制保持。
