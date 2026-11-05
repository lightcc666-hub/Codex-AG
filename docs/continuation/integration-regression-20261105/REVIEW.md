# 独立复核

复核者 /root/review_action_pit，受测产品提交 bc2d9816。未发现新增阻断缺陷。27项独立反例通过：准入篡改、治理撤回、历史完整性、timeline更正/恢复、样本声明与格式边界。不同 PYTHONHASHSEED 的独立解释器四日回放，state/ledger/batches摘要相同，real_days=0。

接口：sample inspection不发布数据；timeline进入冻结输入和恢复包并重新选择；提交和恢复重新核验来源；离线报告不能替代准入。旧策略/恢复包代码身份变化明确拒绝，跨版本直接恢复不获保证。样本摘要含本次接收时间，因此重复检查摘要变化符合设计。

独立测试为额外复核，不能简单与主回归计数相加声称互不重复用例。仅Linux合成路径，未修改产品源码或冻结分支。

## 原始独立命令

脚本已原样归档（硬编码本环境路径），运行目录为工作树根目录。

```sh
ASHARE_VAR_DIR=/tmp/review-integration-independent-runtime PYTHONDONTWRITEBYTECODE=1 /workspace/Codex-AG/.venv/bin/python -m pytest -q /tmp/test_review_shadow_admission.py /tmp/test_review_action_timeline.py /tmp/test_review_sample.py -p no:cacheprovider --basetemp=/tmp/review-integration-independent-cases
PYTHONHASHSEED=1 PYTHONDONTWRITEBYTECODE=1 /workspace/Codex-AG/.venv/bin/python /tmp/review_integration_determinism.py
PYTHONHASHSEED=98765 PYTHONDONTWRITEBYTECODE=1 /workspace/Codex-AG/.venv/bin/python /tmp/review_integration_determinism.py
```
