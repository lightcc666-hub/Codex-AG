# 联合结果

最终16项联合/相关测试通过，69项前端测试通过，类型检查和Vite构建通过；独立复跑4项实际loopback旅程通过。没有重跑完整后端套件。既有2项后端警告和Vite862.82kB主包提示保留。

实际旅程：组件四文件onChange及明确勾选 → 前端原件摘要/声明 → 真正api.ts生成身份绑定幂等请求 → 临时uvicorn校验和发布 → 丢弃已成功响应 → 页面锁定 → 同体同键重试 → 90行历史训练和240行观察快照 → 实际模型完成 → BACKFILL账户 → 两日、2笔模拟成交 → 同日重放不重复 → 报告读回，真实有效日0。回执见journey-receipt.json与ui-receipts.json。实际模拟账户/报告步骤使用既有TestClient，而非浏览器驱动。

用户纠错：到期声明通过前端文件校验后被实际后端拒绝，错误显示CHECKED_SAMPLE_REJECTED且未发布；改为有效声明自动取消勾选，重新同意后使用新请求并成功发布。

已修复两处实际失败：未知写入期间切换身份会重发；未知写入重试收到401/403会清掉原键/解锁。现在pending同时绑定原请求和发起身份，身份改变不发送请求；api.ts仅在已有pending签名的重试遇401/403时继续保留原键，首次明确401/403或422仍可正常纠错。身份恢复且确认成功后才释放原键。原始失败日志保留。

独立核对未发现凭据输出或遗留对应uvicorn。此验证没有使用浏览器，没有覆盖真实DOM、视觉、键盘、Windows或完整页面重载；未知请求体仍只在当前页面内存，刷新后不能凭页面状态认定失败或换键补做。真实行情与实盘仍关闭，待确认分支未变，不推送。

运行命令：项目.venv/bin/python -m pytest tests/test_checked_ui_api.py tests/test_checked_sample_import.py -q（全新ASHARE_VAR_DIR和--basetemp）；Node测试是pnpm11.19.0 test，构建为pnpm11.19.0 run build，两者在隔离源码副本、COREPACK_ENABLE_NETWORK=0和单次verify-deps-before-run=false下执行。
