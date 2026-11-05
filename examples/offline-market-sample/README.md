# 可直接运行的自编合成样本

这里的6行/3只证券、工作日日历和许可文字均为自编软件夹具，不是供应商数据或真实许可证。金额输入单位为千元，成交量为手（每手100股），转换由既有导入器执行。

在仓库根目录使用已装锁定依赖的Python运行（Linux用`.venv/bin/python`，Windows换成`.venv\Scripts\python.exe`；Windows尚未真机验收）：

```sh
.venv/bin/python scripts/check-market-sample.py --sample examples/offline-market-sample/sample.json --reference examples/offline-market-sample/reference.json --license-evidence examples/offline-market-sample/license.txt --declaration examples/offline-market-sample/declaration.json --output sample-check-result.json
```

输出文件必须不存在。退出0只表示离线样本技术检查通过；许可授权始终false、真实观察始终BLOCKED。不会导入运行数据库或发布快照。完整契约和将来供应商样本步骤见[离线样本检查说明](../../docs/OFFLINE_SAMPLE_CHECK.md)。
