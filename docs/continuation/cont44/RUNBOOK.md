# CONT44 普通首次合成试用

仅Linux替代环境的合成研究；Windows、真实接口、基准许可、策略效果及真实前向另验。请先读CHECKPOINT和review/acceptance.md的实际状态，不把候选元数据当通过。

## 安装与启动

已有工作区先停止进程并按docs/operations.md做一致性备份，保留原目录。新取得的对应私有版本需要Python3.12、Node24及锁定pnpm；在仓库目录运行：

```bash
bash scripts/install.sh
bash scripts/start.sh
```

打开终端给出的本地地址（默认http://127.0.0.1:8000），粘贴启动时显示的本地令牌。令牌不应上传报告或外部服务。首次登记需要本地owner角色，运行前需worker就绪且无持久STOP；界面显示原因，不自动解除停止。

## 从协议到报告

1. 首页“开始首次合成日线试用”，填写名称、初始现金和最大持有会话数。输入金额最多两位小数；这是研究初始账户，非真实资金。
2. 预览并核对明确标记的合成数据、固定开发/保留窗口、费用假设、持有退出、报告政策及尝试预算。确认后“登记首次试用（不运行）”。相同配置重复登记返回原试用，不盲建新计划。
3. 明确运行首次开发期研究，等待真实本地worker完成。失败进入任务详情核对原任务，不通过换ID绕过失败或未知请求；来源撤回时保留历史且禁止新运行。
4. 完成后选MONTHLY及预填的开发期报告日期，预览覆盖与固定来源，确认后生成或复用报告。查看正式成本后、FIFO持仓周期、未平仓及退出触发/受阻/实际成交；金额分解不等于退出因果收益。
5. 首次试用登记后，最终保留日期在当前研究库跨快照封存；其它入口读取同日期全量数据会收到SEALED_HOLDOUT_ACCESS。请查看已发表的开发报告，不通过换快照名或提前打开FINAL绕过。
6. 刷新后可恢复原试用ID；本地浏览器状态丢失时从已有试用列表重查。不会自动运行任务或生成FINAL。

## 统一复现

“统一复现”选择六类现有日线家族之一，填已有对象ID，明确下载固定开发期包。同时把页面给出的SHA256独立保存在可信位置。上传文件后可信SHA字段保持空白，需自行填入；不能将未知文件自带摘要当作外部信任证明。核查分别显示数值与捕获治理事实，错误摘要、篡改、不支持家族及环境差异会拒绝或NOT_RUN，不自动降门槛。

WF已有FULL只通过显式API scope=FULL导出，其FINAL必须已发布；导出不运行FINAL、不恢复盲测、不改变预算或批准。CLI用独立锚和新的输出路径：

```bash
.venv/bin/python scripts/replay-experiment-bundle.py saved-bundle.json --expected-sha256 TRUSTED_SHA256 --output new-result.json
```

规则/模型实际重算；组合/比较从固定预测输入重算，不声称重训原模型；WF开发/FULL和周期报告使用对应训练重建。全实验治理仍未恢复：捕获访问/预算/政策/月评事实不等于未登记试验不存在或新的生产准入。

## 停止、备份与恢复重查

按operations.md在安全状态完成持久停止、停止进程和一致性备份；备份不含凭据。恢复到新的目录，保留原工作区，用恢复目录启动后使用本地重新生成令牌，重查原trial/report ID及持久STOP。不要通过重新运行试用替代原对象恢复验收。

```bash
bash scripts/stop.sh
.venv/bin/python scripts/manage.py backup
.venv/bin/python scripts/manage.py restore --source BACKUP_DIRECTORY --target NEW_RUNTIME_DIRECTORY
ASHARE_VAR_DIR=NEW_RUNTIME_DIRECTORY bash scripts/start.sh
```

运行目录应使用绝对路径。是否允许重新开始业务需显式复核STOP原因；脚本不会因恢复而授予实盘权限。结束运行scripts/stop.sh时使用同一个ASHARE_VAR_DIR。
