# 实际结果

基线 f137f8645ba389682a9662fe1ad2b8252992f20b；独立续作分支 continuation/raw-directory-race-20261105。只更改 raw_inputs.py，不改变公开API、权限或原件格式。支持目录句柄的平台已加固；Windows兼容路径仍有本地替换竞态残余，不视为Windows验收。

- 后端相关回归：180通过，0失败，0跳过，114.31秒；2条已有依赖警告见backend.log。覆盖目录竞态、样本安全/导入/账户、实际UI至API合成请求、原件解析、数据连续性、影子准入、证据至模拟账本、安全权限。未重跑完整长套件。
- 前端：73通过，0失败，0跳过，4.952秒。使用前次隔离构建目录，其src文件已与本次源码逐字节核对一致。前端源码与已提交构建产物本次未变，不另行构建或浏览器验收。
- 独立复核 /root/review_action_pit：最终源码上7通过，0失败，0跳过，0.42秒；脚本和日志随附。测试覆盖目录/文件替换、FIFO、清理、错误不降级、幂等和模拟兼容路径。

实际威胁与未覆盖范围见THREAT-MODEL.md。测试仅合成数据与本机回环；无真实数据、观察、实盘或浏览器。未扩大权限，未推送。原仓库工作区保持干净；待确认分支 continuation/offline-action-pit-20261105 仍为84314530ec59eda018b054f82a5303d99c039e80。

## 复现

后端在本工作树：
```
ASHARE_VAR_DIR=/workspace/cont54-runs/raw-race-20261105/runtime /workspace/Codex-AG/.venv/bin/python -m pytest tests/test_raw_directory_race.py tests/test_checked_sample_security.py tests/test_checked_sample_accounts.py tests/test_checked_sample_import.py tests/test_checked_ui_api.py tests/test_raw_inputs.py tests/test_raw_parser.py tests/test_raw_independent.py tests/test_cont50_data_continuity.py tests/test_shadow_admission.py tests/test_evidence_paper_e2e.py tests/test_cont20_security.py -q --basetemp=/workspace/cont54-runs/raw-race-20261105/cases -p no:cacheprovider --junitxml=/workspace/cont54-runs/raw-race-20261105/backend.xml
```
前端在/workspace/cont54-runs/model-handoff-20261105/web：
```
COREPACK_HOME=/tmp/codex-ag-baseline-validation/corepack COREPACK_ENABLE_NETWORK=0 corepack pnpm --config.verify-deps-before-run=false test
```
再次运行应使用全新隔离测试目录，保留当前证据。
