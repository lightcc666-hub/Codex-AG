# RQData 日线候选：仅合成接口准备

核查日期：2026-11-06。未安装 rqdatac、注册服务、连接数据接口或提供凭据；仅阅读官方公开文档。

## 文档确认与停止项

依据 [RQData Python 通用 API](https://www.ricequant.com/doc/rqdata/python/generic-api)：get_price 提供 OHLC、volume、total_turnover 与涨跌停价；显式 none 复权及不跳过停牌，后者可能填充停牌前数据。all_instruments 可指定日期筛选，交易日历按市场查询。

依据 [RQData A 股 API](https://www.ricequant.com/doc/rqdata/python/stock-mod)：is_suspended 查询全天停牌；is_st_stock 的标记从公告后下一交易日开始。

补充同页约束：get_price 默认 adjust_type='pre'，pre/post 会按拆分因子调整 volume；候选明确传 none，禁止依赖默认值。字段表只将 volume/total_turnover 标为成交量/成交额，本轮单位仍未确认。is_data_ready.update_time 表示最近一次更新成功时间，不是历史首次可得时间；ready 或 expected_date 也不能补足这一证明。候选不调用该状态接口，不接受把 update_time/available_at 添加到日线投影来绕过时点缺口。

上述接口描述不等于许可，也不证明结果在历史决策时已知。本次所读字段表未明确股票量额单位，未取得历史首次发布时间/更正版本保证。因此停止实际单位换算、历史 available_at 推导、交易所级参考日历生成和正式导入；不从其他产品 RQAlpha 的文档、示例数值或市场惯例猜测。

## 本次可验证代码

apps/api/rqdata_candidate.py 无 API 路由、CLI、供应商客户端、配置启用开关或存储写入。inspect_candidate 默认禁用；只有显式 synthetic=True 且注入测试回调时才处理。tests/test_rqdata_candidate.py 提供完整人工样例。回调返回的是本项目自定义内存投影，不是假称已验证的 SDK DataFrame/网络响应。

请求描述固定中国市场、日线、显式日期、未复权；按每个注入交易日分别取股票池，再核验相同日/证券的两种布尔状态及日线字段。仅支持项目现有沪深主板代码前缀，超出范围拒绝，不静默过滤。数值投影使用明确十进制字符串，不声称已适配 SDK 浮点/索引类型。

字段名候选映射：total_turnover→amount、limit_up/down→limit_up/down_price；其余 OHLC/volume 同名。数值只保留原值，units=UNVERIFIED_RAW_VALUES，不乘 100 或 1000。停牌保留单独排除说明，不把填充价量当成交；ST 布尔单独保留，不推算 ST 涨跌停幅度、不冒充公告可用时间。

覆盖检查包括重复日期/证券、区间越界、逐日股票池、状态缺失/非布尔、行情缺列/缺行/错日、OHLC/涨跌停关系、非整数数量/非有限值及零量额冲突。对新增股无涨跌停或缺失价格等超出当前边界的情况失败关闭，不填造数据。只证明所注入日期列表内覆盖一致，无法证明该列表没有漏交易日或当时信息已可得。

合成检查通过也固定 publishable_rows=[]、available_at=None、许可 UNVERIFIED、真实启动 BLOCKED、有效日增量 0、实盘 false。结果不进入数据发布器、历史研究报告或真实影子；不能通过把 synthetic 改 false 来接通，false 在调用依赖前拒绝。依赖异常统一固定码，不回显异常正文。

## 实际接入前必须补齐

1. 用户确定历史研究/前向用途；取得并人工核验实际服务许可、账号主体、缓存和派生使用范围、到期及留存条件。现有许可材料登记仍是未审核。
2. 官方明确股票 volume、total_turnover 和价格单位，未复权/停牌填充的各字段行为；用获授权小样本核对实际 SDK 版本、DataFrame 索引/列/缺失值/浮点转换，再实现真实投影。当前没有该代码。
3. 证明按日股票池、停牌/ST 的有效日期和首次可得时间、更正历史；cn 日历到沪深各交易所的覆盖及可得证据；公司行为版本另行绑定。没有证据不能推断零缺失或历史无幸存者偏差。
4. 获准后再设计服务端接收、原件和来源审核事件绑定；历史下载只进历史研究。前向必须从协议冻结后的实际及时接收和当日决策开始，接入逐日纸面账本/恢复/对账后才可能派生有效日。

本轮仅推进第 2/3 项的结构性合成检查，未知部分明确停止；不重复建立接收库或授权系统。Windows、供应商真实响应、真实行情及真实前向均未验收。
