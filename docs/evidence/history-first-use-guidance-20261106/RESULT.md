# 历史文件入口：小型合成旅程与中文错误指引

基于088c6902；独立分支continuation/history-input-guidance-20261106。产品只新增INVALID_DAILY_BAR中文错误解释，不修改schema、校验、费用、撮合或权限。新增两项真实校验拒绝回归，最终关联16项通过（0.85秒，1条既有Starlette/AnyIO警告），独立复核无剩余文案阻断。此前088c6902完整套件成绩不冒充本增量的完整回归。

## 实际操作链

新目录/workspace/cont54-runs/history-first-use-088c6902-20261106/verified；仅4行自编行情、1只格式示例证券、4个人工会话及SH/SZ各4行日历。

1. 按中文准备清单编写CSV、证券/日历JSON及自编夹具许可说明。
2. 调用桌面向导实际generate核心，生成declaration.json和research-permission.json；原件摘要绑定。
3. 运行真实scripts/check-market-sample.py CLI，技术检查通过。
4. 运行真实scripts/offline-research.py历史模式CLI，导出中文HTML。
5. 桌面HistoryFlow→compute→finish实际引擎导出，报告SHA匹配，2笔模拟成交。
6. 验证取消不写报告、选新文件名重试成功、原输出不覆盖。

报告位于verified/CLI人工报告.html及verified/桌面核心人工报告.html；完整数值与身份见report-result.json，执行命令/返回码见sample-check.json、cli-report.json，八个反例及余量见result.json。未打开浏览器或真实窗口，未连接API/供应商。

这些文件都是明确标注的人工格式夹具，不是真实行情或证券事实。为测试历史入口，schema必须使用synthetic=false/manual_declaration；此布尔值不改变材料实际为人工构造的性质。来源标识、许可原文、研究名称及旁证均标明SELF_AUTHORED_SYNTHETIC_FORMAT_TEST。不能将夹具作为供应商授权或真实前向证明。

结果license_authorized=false、effective_forward_days=0、real_shadow_start=BLOCKED、live_enabled=false、account_created=false。旅程未创建运行数据库。关联pytest因既有conftest导入在本次新test-bootstrap目录初始化合成测试数据库，不能把“旅程无DB”扩大成整个验证目录无DB。

## 错误与修复

首次自造样例用浮点加减产生10.299999999999999价格，实际被INVALID_DAILY_BAR正确拒绝；原CSV与journey.log保留在外层。该失败属于夹具精度问题，不放宽原始数据校验。后续样例用明确Decimal值重建在全新子目录，未改旧文件。

确认的操作缺陷是中文错误仅显示内部INVALID_DAILY_BAR码。新增提示说明代码、日期/带时区时间、正数价格最多6位小数、按声明单位换算后非负整数股数及状态；明确不要猜测或静默四舍五入修补原件。不显示原始数据、路径或堆栈。独审指出原始lots可非整数，最终措辞已按换算后股数更正。

最终八个反例均失败关闭：未确认本次研究、输出已存在、缺amount、缺available_at、缺涨停价格、参考日历缺SZ、未确认研究用途、声明目录已存在。前两列缺失提示列出必要列；涨停缺失在研究阶段明确拒绝；声明未勾选/目录已存在使用真实GUI declaration_error的中文提示。中间corrected/result.json两项误用一般研究错误格式化器，保留作过程记录，最终以verified/result.json为准。

## 普通用户仍遇到的障碍

- 可以只先准备3份材料，再由向导生成两份声明；无需手写声明摘要和研究参数JSON。但证券历史/参考日历JSON仍需用户准备，没有供应商格式自动转换或主数据向导。
- 即便只有上海证券，schema仍要求上海与深圳完整自然日日历。缺SZ的消息仍是主数据格式不符，用户需按清单核对，不应猜造日历。
- 通用样本检查允许不带涨跌停信息，历史研究才要求明确上下限；向导通过不等于可回测，必须保留第二阶段拒绝。
- 真实许可、历史available_at、证券状态与无公司行为事实不能由本测试证明。4会话只用于流程检查，不能得出策略有效性。
- 实际Tk桌面、文件对话框、浏览器报告打开和Windows原生未测；本轮证明CLI和桌面控制器核心，不宣称普通用户完整图形体验验收。

## 空间与冻结

执行前320036864字节可用，设256MiB硬停止线；每个旅程步骤核对余量，关联测试预留10MiB预算，结束约307679232字节（293MiB），未低于停止线。新增约12MiB，主要是两次关联测试的全新合成fixture；无项目备份、归档、现场删除或迁移。

旧失败、阶段报告及最新报告全部保留在本轮独立目录，不覆盖旧成果。冻结fc7ee98d/84314530未变。上一份发行清单继续固定088c6902，不把本次提示修正悄悄混入；若后续选择新提交发行，须更新对应单文件摘要及说明。未推送/上传。
