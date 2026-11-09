# iQuant 文档参数与假账户拒绝微测（可移植微测）

只含自制诊断请求描述符和13项stdlib微测，不是供应商SDK或真实账户适配器。
没有安装、登录、行情/账户连接、凭据、报单或撤单；真实准入保持关闭。
未知单位、可用时点、历史股票池/状态、完整日历、公司行为时点与仿真命名空间继续阻断。
代码前缀只作fixture语法检查，自然日期不证明交易日。

## 固定放置关系

这四个文件位于仓库的 `docs/continuation/managed-sixty-20261109/iquant-prep/`。
测试从自身位置的 `parents[2] / managed-long-20261109/account-isolation/readonly_isolation.py`
读取原有假分派器，仍核验SHA256
`3b59823e330b2c9cd833accc4ba8365524a4733dae832854e886c1cc3df69e5a`。
该分派器自身继续核验相邻既有fake_adapter.py；两者都必须保持完整。
没有复制旧项目、运行库或供应商SDK。FixtureIdentity、get_cash/get_positions均为项目假契约，不能映射成国信权限。

## Linux执行

在上述iquant-prep目录执行：

```sh
python3 -B run_checks.py /用户控制的已有父目录/尚不存在的本次输出目录
```

输出目录必须尚不存在，父目录已存在。runner用0700创建新目录，已有目录（即使为空）及符号链接均拒绝；
日志和result.json使用x模式创建，失败现场保留。再次运行请明确选择另一新目录。
runner在独立进程中设64MiB地址空间/5秒CPU上限并拒绝socket构造与连接，仅执行固定13项unittest。
每项账户测试确认订单与撤单调用为0；结果记录源文件摘要、耗时、RSS及网络尝试计数。
无需第三方安装，不运行项目pytest；不依赖原审计/tmp目录或固定工作区绝对路径。

已在上述真实仓库相对布局用 Linux stdlib 运行13项，全部通过；对同一输出目录重试返回2，原结果摘要不变。
原12项版本、旧缺陷复现与修订13项通过证据保留在本次独立审计记录，不是runner运行前提。
这些是同一测试集不同布局的验证，不能累加为26个独立测试；不是Windows、客户端或真实权限验收。

## 官方资料范围

[2019官方API课堂入口](https://www.guosen.com.cn/gs/iquant/iQuantClassRoom_detail.html?channelid=000100010002000300020003&id=31761)
及[官方V1.0手册](https://www3.guosen.com.cn/guosen/newxwfiles/20190902/1567416998056.pdf)仅支持狭窄ContextInfo参数计划。
强制显式起止日期、日线、none未复权、count=-1及skip_paused=False；未转换供应商行情响应。
行情成交量/额单位未确认；毫秒转换不证明时区或首次可用时间；单证券K线日期不证明交易所完整日历；
除权日和因子不证明公告、支付、税费时点。均不得据此补造字段、发布数据或解锁账本。

此前Parallel缓存提取的软件列表样本（acquired_at=2026-10-26）曾显示V3.13/2026-09-16；
父线程本轮web查找未匹配iQuant，当前软件版本及与2019文档的兼容性未知。
此前提取的公共账户模板也不是用户登录状态；注册成功、stock类别或SIM标签不授予API权限。
原资料链接：[软件列表](https://www.guosen.com.cn/gswz-web/software/list/1.0)、
[试用帮助](https://www.guosen.com.cn/gs/iquant/help.html)、[公共账户页面](https://www.guosen.com.cn/gs/iquant/account.html)。
