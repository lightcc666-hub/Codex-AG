# 公共资料元数据只读模式独立复核

结论：当前修复后无剩余阻断发现。独立 tests/test_independent_literature_metadata.py 共 11 passed（2.42 秒），1 项既有 Starlette 弃用警告。全部 HTTP 为明确 httpx.MockTransport，未连接外网、浏览器、真实资料或真实服务；仅 monkeypatch 测试环境配置。

覆盖：metadata_only 对 true/1/空值/拼错及含空白大小写值失败关闭；DocumentFetcher 在 DNS/HTTP/文件创建前拒绝；元数据检索仍可返回明确 SYNTHETIC_FIXTURE，来源不完整发表日期原样保留，许可 UNKNOWN，下载/翻译/再分发/本地解析/第三方用途仍 UNKNOWN；下载入队拒绝且 jobs 数不变；先获准排队、后切换 metadata_only 的任务执行拒绝；执行入口在读取 task/staged asset 之前拒绝；模拟耗时解析后确认页接收时间在解析前捕获且同页两条一致。

审查建议与收口：
- 原 retrieved_at 在解析后逐记录 now()，与“响应接收”文字不完全相符；主线程改为 http.get 返回后立即 capture page_received_at，再给同页记录复用。独立测试验证此顺序，不把本地响应接收当历史信息可获得时点。
- 原 execute_download 已暂存原件分支可能只读复验旧本地证据而跳过 fetch 守卫，本身不是新网络下载绕过；主线程进一步在执行入口统一检查，使未发布 staged 任务也暂停。已发布资产读取不因此撤销。
- LiteratureMetadata 以 React 文本输出摘要/地址/原始时间，没有 HTML 注入或自动访问来源；明确来源文本未核实、许可标记非下载/翻译/再分发许可。旧记录缺 retrieved_at 明确不补造。

失败日志保留：first.log 8 passed / 1 failed 是独立测试把所有 rights 都应非 ALLOW 写得过宽。既有 save_metadata=ALLOW 是元数据保存能力；测试更正为五项原件及派生用途均 UNKNOWN，同时显式确认 save_metadata 的既有语义。未据此修改生产许可逻辑。final.log 最终 11 passed。

命令（仓库根，重跑请新目录）：
```sh
ASHARE_VAR_DIR=/workspace/cont54-runs/literature-review-independent-20261106/var-final .venv/bin/python -m pytest -q tests/test_independent_literature_metadata.py --basetemp=/workspace/cont54-runs/literature-review-independent-20261106/temp-final
```

范围边界：metadata_only 是远程元数据检索/原件获取模式，不是禁止本地元数据导入写库，也不撤销已发布本地资产。仅配置开关不会证明真实端点可用、全文许可、文献方法复现或研究采用。前端静态复核，不宣称浏览器验收。
