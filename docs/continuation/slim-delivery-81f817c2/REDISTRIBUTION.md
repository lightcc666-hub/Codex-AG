# 来源、依赖与再分发说明

本文件记录候选实际包含的内容，不授予任何新权限。项目根没有LICENSE/COPYING/NOTICE；这里没有替项目选择开源许可证，也没有将用户此前的本地开发授权解释为公开发布授权。上传、推送和对外发行仍未执行。

## 合成数据

examples中的样本和声明是项目自编合成夹具，按各目录license.txt及declaration.json描述使用。它们不包含已授权的真实供应商行情，也不证明交易所或供应商许可。不能修改synthetic标志后作为真实来源使用。

## Python依赖与构建工具

交付不包含.venv、Python解释器、node_modules、包缓存或依赖wheel；安装按requirements.lock及pnpm-lock.yaml从官方包源取得。版本锁定不等于许可证审查。安装后各依赖自身许可证仍适用；若未来将解释器、wheel或node_modules一起发行，必须另列完整组件和许可文本，不能沿用本清单认定已覆盖。

## 前端产物

附带dist包含第三方前端代码。THIRD_PARTY_NOTICES.txt保留本次已安装包中的React、React DOM、Scheduler、Lucide React及Vite许可证原文与版本、文本SHA256。React相关包标记MIT，Lucide React标记ISC并保留其Feather来源说明，Vite原文一并保留。该列表依据锁定安装及项目导入/构建路径整理，并非通用法律意见，也不声称已逐字溯源最终bundle全部代码。

如果更改依赖、构建插件或产物，应重新核对组件和通知；不能把此次记录套用于新的包版本。公开发行之前仍需项目权利人确定项目许可、确认最终bundle通知覆盖及适用再分发义务。本候选只用于已授权的本地隔离验收。
