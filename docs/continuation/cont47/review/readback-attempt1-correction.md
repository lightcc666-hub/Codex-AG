# 首次独立读回失败的审查脚本修正

原失败脚本全文未另存，因此不声称恢复其完整原件。原始stderr和trace保留于final-readback.log；下列是准确已知原断言及实际修改：

```diff
-    assert len(interrupted_xml.findall('.//testcase'))==711
+    interrupted_cases=interrupted_xml.findall('.//testcase')
+    assert len(interrupted_cases)==712 and sum(bool(c.get('name')) for c in interrupted_cases)==711
+    assert len([c for c in interrupted_cases if c.get('name') is None])==1
+    assert not interrupted_xml.findall('.//failure') and not interrupted_xml.findall('.//error')
```

只读检查实际末尾占位属性为 `{'time': '0.140'}`，无name/classname/失败子节点；原日志711 passed与封套exit2未改变。修改仅纠正旧中断历史节点计数，不改变最终2759零失败门槛。

修正后从脚本入口重新完整执行全部独立读回，session57273实际exit0；结果final-evidence-verification.json和final-readback-attempt2.log。不是把首轮完成项与局部修复拼接为通过。产品、测试、冻结和原历史未改。
