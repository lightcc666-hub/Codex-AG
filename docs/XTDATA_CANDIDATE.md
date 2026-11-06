# 兴业QMT候选：只读行情准备，默认关闭

本轮依据[迅投xtdata官方文档](https://dict.thinktrader.net/nativeApi/xtdata.html)（读取2026-11-06）核对：get_market_data为缓存行情读取，K线结果是按字段组织的DataFrame；显式period=1d、dividend_type=none、fill_data=False。日历读取使用get_trading_calendar，除权元数据读取使用get_divid_factors。日线suspendFlag区分正常、停牌和当日起复牌。文档未在日线字段表明确volume/amount单位，不能直接按股/元归一化；历史首次可用时间也未证明。MiniQmt及兴业版本实际能力须另核，官方通用文档不等于券商版兼容或用户权限。

## 本轮实际代码

apps/api/xtdata_candidate.py仅供测试显式synthetic=True和注入load_fixture。没有SDK导入、安装、登录、客户端连接、订阅、下载、账户或交易调用，也没有UI/API/接收发布接线。默认调用立即拒绝。

请求计划只列三个已核对的get接口，并串行调用测试回调；请求范围最多32个自然日、20只沪深主板股票。该预算是项目合成测试限制，不是供应商限额。股票名单由测试显式提供，不假装已获得历史股票池。

回调返回的是本项目自行定义的list/dict、ISO日期投影，非真实SDK原生返回值。日历元素格式、DataFrame索引及除权索引的生产转换尚未验证。除权date也是测试投影字段，不能据此推断公告或生效时点。保留除权数值检查不等于公司行为可执行；负数/零比率等不在该候选支持范围，不声称覆盖所有真实事件。

检查拒绝重复日期/股票、缺日、非法数值、OHLC矛盾、成交量/额零值冲突、未知停牌标记及停牌却有成交量/额。不会补日、前填价格、补造成交或从0成交量猜停牌。显式标记停牌且零成交也仅是诊断行；没有撮合与收益输出。默认填充参数反例由测试核对。

无论检查结果，publishable_rows为空，license_authorized=false、real_shadow_start=BLOCKED、effective_day_increment=0、live_enabled=false。诊断代码映射可逆，但不生成DailyBar，不填写available_at、volume_unit或amount_unit，不使用历史回填增加前向日。

## 仍须核实

1. 用户是否开通兴业SMT-Q/QMT的外部Python或极简模式，实际客户端/xtquant版本及只读行情范围；本轮不读取账号或凭据。
2. 数据许可、实际用途和保存限制；本人投资用途也不能自动视为非商业或获准自动获取。
3. 股票日线单位、原生时间戳/索引与时区、空值/缓存完整性、日历覆盖及数据历史首次可用/更正时点。
4. 按时点的股票池、ST/上市状态、涨跌停、公司行为完整资料。除权因子不替代公告、登记/支付或实际available_at。
5. 获得进一步明确授权后才考虑券商客户端只读兼容验收；当前合成回调不是连接可用性证明。真实观察与实盘仍需独立准入。

H股范围已取消，相关未提交文件未接入或改动。此模块不支持H股。
