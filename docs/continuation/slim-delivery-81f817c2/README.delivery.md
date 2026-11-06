# A股合成研究：Linux精简候选

应用源码固定为81f817c2b43c6d344f56d007e21fe104ef2ec3a0。本目录只包含研究运行源码、锁文件、附带合成样本、前端产物与交付说明；不是完整开发仓库，不含测试套件或历史证据。Windows完整工作台、真实行情、真实观察及实盘均关闭。原线程尚未推送成果不包含在此候选中。

## 首次离线研究

在全新目录、已安装Python3.12时执行；已有.venv时直接使用，不覆盖环境：

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install --index-url https://pypi.org/simple -r requirements.lock
.venv/bin/python scripts/offline-research.py --example --output offline-report.json --confirm-self-authored-research
```

确认参数仅允许这次自编合成研究，不能授予供应商数据权限。成功返回0与中文说明；报告包括configuration、result.metrics、equity_curve、trades、现金/等权对照。附带例子预期80个样本会话，不代表真实交易日历或策略收益。不创建账户、运行数据库或前向观察日。

输出文件必须不存在且父目录已存在，不能覆盖旧报告；改新文件名重试。失败返回2并给出错误码。自定义样本时去掉--example，完整提供--sample、--reference、--license-evidence、--declaration、--config；每份原件必须与声明摘要匹配，不接受真实行情。

## 中文工作台

附带dist已经由该候选源码构建；使用它启动不需要重新构建前端。运行：

```sh
.venv/bin/python scripts/manage.py check
.venv/bin/python scripts/manage.py start
.venv/bin/python scripts/manage.py diagnose
```

check通过只表示本机前置条件通过。start会显示本机地址及登录令牌，请在自己的获准浏览器中登录，进入“开始首次合成日线试用”；按照页面完成协议预览、确认、研究与报告。令牌和数据库在默认var目录，或由ASHARE_VAR_DIR指定独立本地目录。不要分享auth_tokens.json，不要直接接管旧数据库。

结束使用时执行`.venv/bin/python scripts/manage.py stop`，再次start后可以查询原报告。这里没有真实券商账户或交易权限。

需要重建前端时使用Node24、精确pnpm11.19.0：

```sh
cd apps/web
corepack pnpm install --frozen-lockfile --registry=https://registry.npmjs.org
npm run build
```

若Corepack缓存或pnpm store目录不可用，可用COREPACK_HOME、XDG_CACHE_HOME和pnpm的--store-dir指定本用户可写的新目录，不改变系统权限。精简版本没有前端测试文件；不要把npm test失败当安装失败，完整开发测试请使用原开发仓库。

## 交付和权限

来源和第三方声明见[再分发说明](REDISTRIBUTION.md)及[第三方许可证原文](THIRD_PARTY_NOTICES.txt)。项目没有新增开源许可证，本目录不构成发布许可。当前未上传或推送。源码历史、原验收证据及旧文档不随精简目录发布，因此本说明不引用这些缺失链接。

Linux本地安装与研究可验收；Windows原生安装、文件持久化、ACL和监督恢复尚未完成，工作台门禁仍关闭。浏览器自动化未执行，不把API测试当作浏览器验收。真实数据来源许可与接收适配未接入，实盘硬关闭。
