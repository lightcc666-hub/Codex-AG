# 冻结候选1运行期间发现的浏览器清单断言差异

只读确认，未修改任何源码/测试，未运行新进程，未中断当前完整后端。此时尚无本轮完整实际失败结论。

`tests/test_cont17_release_independent.py` 的 `test_success_checks_all_browser_scripts_and_redacts_token` 以精确列表校验全部浏览器脚本。现预期在cont46-browser.mjs后直接接browser-cont33-queue-clock.cjs；`scripts/validate-release.py` 在二者之间实际执行cont47-browser.mjs。两者不一致，预计该测试失败，但必须等待完整真实JUnit/日志，不提前替代结果。

最小审查建议（暂不实施）：仅在该测试预期tuple的cont46-browser.mjs后加入一行 `'cont47-browser.mjs',`。保留其余顺序、所有43脚本、start/diagnose/stop/diagnose、令牌不泄漏及失败仍清理自有runtime的断言。不得移除新浏览器脚本或改为子集匹配让测试通过。

该列表维护遗漏是冻结前集成检查缺口；独立针对新功能的17cases与此前定向不能替代全仓回归。若最终确认为失败，完整保留候选1源码/根元数据/所有运行证据及原失败结果，再落实唯一修正、重新冻结候选2并运行修正后单次完整后端；不拼接旧成功项。新全集须先核容量，若不足准确报阻塞，禁止擅删旧目录。
