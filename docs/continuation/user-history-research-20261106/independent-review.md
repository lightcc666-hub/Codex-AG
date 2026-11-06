# 用户声明历史文件研究独立审查

最终本轮范围未发现剩余阻断。只新增 tests/test_independent_user_history.py，共 21 个独立用例。修复版先运行 19 独立 + 11 主测试，30 passed（3.24 秒），final.log；另新增空字符串/None 交易状态 2 项，2 passed，empty-first.log。每次使用独立 ASHARE_VAR_DIR/basetemp。仅人工构造数据，不是实际供应商或真实用户行情；无联网、服务、浏览器或 Windows 执行。

## 发现与修复

first.log 保留初轮 10 passed / 2 failed：历史原始行缺 company_action 或 price_type 时，DailyBar 默认补 NONE/raw，仍成功研究，未声明的经济语义被当作无公司行为/原始价。主线修复为历史模式在标准化补值前读取原始 JSON/CSV，要求明确 NONE/raw 与 trade_status；原合成路径不变。

修复后：JSON 删除上述任一字段拒绝；有效 CSV 成功、缺 company_action 列拒绝；空字符串/None trade_status 也被既有检查拒绝。显式 DIVIDEND/UNKNOWN/adjusted 输入拒绝。没有通过修改已有公司行为或复权处理器扩大支持范围。

## 许可与输出验证

独立研究声明不被样本检查许可替代；要求显式历史确认，不能混用 --example 或合成确认。四个 CLI 缺失/混用组合均在读文件前拒绝，无报告或 runtime 产生。独立声明 scope、有效期、带时区日期、未知字段均验证；改变许可原件后只更新样本声明摘要仍拒绝研究；两个声明摘要一致的空白许可原件也拒绝。

重哈希报告不能把 license_authorized 改为 true、real_shadow_start 改为 READY 或许可状态改成 VERIFIED；HTML 拒绝这些伪造授权标志。历史报告明确 synthetic=false、声明未经独立验证、真实观察 0、无账户与实盘授权。主用例还验证晚于研究期但早于本地接收的修订不改变早期决策；原先 2030 夹具失败是已有接收时点检查正确拒绝，不是放宽依据。

最后 CLI 中文提示增量仅静态复核，准确解释声明来源/摘要/有效期/明确经济字段及预检工具，没有输出任意异常文本或新增准入。后续最终联合回归由主线运行。

## 限制

这是用户显式声明的本地历史回测许可，不是供应商授权认证。available_at、无公司行为、raw 价格和涨跌停字段仍来自输入声明，程序校验不证明其历史真实性。仅支持当前引擎范围；没有接入真实行情/账户、没有前向观察或持久恢复。HTML 内容摘要不等于许可认证或防回滚锚点。

SHA256：
- apps/api/offline_research.py: b040e5c5c1c219ae3d8e0ff57c8fbbb4e513e8a33544cc21eb512879510640bb
- apps/api/offline_report.py: 9d008d13faac1083952779d8839ef2a9655a20f34aa704452b5704d6ada677e4
- scripts/offline-research.py: 9fbaab9d709b7cbe404004a10bdd080eaa60e27c86da924aef43e79c1a924573
- tests/test_independent_user_history.py: 25b43e0f7c1f014f94857141115c07d015ccb74e3011dea744cccc64813e2696
