# CONT45 保留缺陷与修复证据

1. 新评价作者初轮2通过2失败：一项错误引用测试helper，另一项把缺公司行为/资金流的旧target夹具误当完整账本。保留initial日志；修正fixture导入及验收：旧结果必须UNKNOWN，完整comparison另验新gross-turnover定义。未改原历史报告补数。
2. 实际产品缺陷：RULE期望字典插入顺序在canonical JSON排序后不同，导致新包自验DIFFERENT。统一所有dict→arm列表的固定排序，不放宽数值比较。initial/recheck及独立diagnosis失败均保留；root作者4实例后续通过。
3. 实际产品缺陷：已撤回数据的metadata读取提前抛错，使当前资格从BLOCKED误为UNKNOWN。限定只读allow_withdrawn读取，再明确检查撤回事实；独立31实例复验通过，历史批准不改写。
4. 适配静审在最终测试前发现并修复：period valuation_cutoff键、五臂实际等权标识、无组合WF、登记预测日期轴与MODEL原日期轴。作者及独立黄金覆盖缺中间日期不可跨日伪迁移；只有发表的已标记预测样本被计入，原排除范围另列。
5. 独立初轮FIFO测试误期research_metrics顶层status，实际状态逐metric；保留原失败并纠正断言。MODEL helper返回(rows,dates)变更导致独立旧断言失败，修测试接口而不改业务期望。作者治理初轮fixture错误请求删除端点405保留。

历史CONT34原2170通过2失败和两项定向修复六份证据的原始SHA均保留，见planning/retained-historical-evidence.json。定向通过不能替代最终同源完整后端回归。最终运行失败若有，追加本记录，不删除旧日志。

6. 冻结候选1浏览器正常执行到新period导出时，Playwright二次读取大响应触发Network.getResponseBody inspector cache eviction；页面无脚本异常。完整候选证据、源码变更前文件、原元数据/源清单移至attempt-1及planning/*attempt-1，未启动后端全集。脚本改为从真实下载文件取证并校验16MiB/独立摘要，CDP缓存有界扩大；后续仍实际上传并要求EXACT，不能用文件自身声明替代独立锚。
7. 同期额外真实诊断发现独立治理快照WF/COMPARISON含float1.0，经Node JSON.parse/stringify变1后原SHA校验失败。原诊断完整保留。新增canonical_snapshot_json，严格验证原文SHA、解析digest及有限数值镜像等值后只验证还原的权威对象；bool从不当1。旧无canonical路径继续严格校验。作者32实例通过，独立真实WF运输及篡改反例1实例通过，前端8实例通过。最终新候选重新冻结，后端全集仍只在最终修复后运行，不拼接旧候选结果。

8. 冻结候选2实际period上传暴露导出16MiB与通用HTTP入口10MiB不一致，完整失败与包证据保留attempt-2。只将三个精确离线验证路由设为16MiB，导出计量包含完整验证请求；普通写入口仍10MiB，权限不变。作者边界1例及独立2例通过。随后定向浏览器使用旧source夹具被代码身份409正确拒绝，日志保留；改用当前源码新注册合成夹具，不放宽守卫。

9. 候选3最终后端全集实际2668通过1失败（1278.48秒）：独立发布脚本清单仍只列旧40项，遗漏新增cont45-browser.mjs，实际浏览器41项全通过。完整全集失败日志/XML、全部其他门及源/元数据/包完整保留attempt-3。修正预期清单加入实际新增脚本，不删除断言/用例；由独立代理核验，最终候选4重新全集，不拼接2668与定向结果。workspace已仅3.3GiB，下一全集使用独立/tmp/c45b4，保留旧工作区及所有证据。
