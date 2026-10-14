# CONT41 最终独立工程验收

**PASS，范围限定为合成工程研究旅程及Linux替代安装小试。不是完整S1 DONE，不是234条完成，不是真实策略或真实影子已就绪。**

独立复核者 `/root/independent_qa` 实际执行 `review/final-readback.py`，退出0，未重新启动测试或服务。原始输出见 `final-readback-command.log`，机器核验见 `final-evidence-verification.json`。337源码逐文件与冻结清单一致，SHA `8ef079ff48bb9befaf56195892267bf15985ed2446590ffca424d513a227f707`；五份最终记录均通过check_record，日志摘要、锁、源与最终根payload一致。

## 最终证据

| 门禁 | 实际结果 |
|---|---|
| 单次完整后端 | 2469 passed，0 failure/error/skip；pytest952.41秒，wrapper953.871秒；包括本轮16独立、5作者实例，全部JUnit与收集清单核对 |
| 前端与构建 | 前端12项通过，wrapper0.671秒；构建6.244秒通过 |
| 完整浏览器 | 37脚本、185流程，354.810秒；生命周期结束端口关闭，进程记录清理 |
| 本轮浏览器旅程 | 10流程：固定协议登记、五臂真实worker、短样本保留未知、刷新不新增尝试、逐臂复现、有界索引、撤回后阻断新运行并保留旧报告 |
| 隔离包演练 | 97.817秒通过；212 payload逐文件与当前工作区字节相同，包1,285,536字节，SHA `7aa327b3266abce0170bb901dabfd0ba253f34db0854f72ab1e4569f98d1f9ca`；协议报告及研究链保留、源数据库/资产/凭据事实不变、备份恢复/candidateHTTP/STOP/worker启动停止通过；未部署用户安装 |
| P018干净安装 | 四阶段退出0，wrapper25.798秒；337源码与锁一致，新venv和node_modules，关键导入、微算保存、新进程重读及资源证据齐全；详细裁决见p018-final-assessment.md |

参数化nodeid按收集清单逐项核对。已有gzip.compress参数若仅导入时mtime变化，只允许单个既定用例gzip头第4–7字节变化，其余参数/压缩字节必须完全相同；实际判定及双方原值保存在机器核验中，不是忽略全部参数。

## 失败和历史没有抹除

首轮独立15通过/1失败发现FAILED等权臂残留EXACT评价仍可参与相对统计。作者按状态门禁修复，定向3通过；最终单次完整2469已包含该独立反例。P018两次默认home缓存/数据目录ENOENT分别保留wrapper/log/原脚本及data-input摘要绑定，第三次显式隔离可写目录成功。原根目录pnpm版本查询12.11.2记录保留，实际apps/web遵从packageManager11.19.0并有独立只读确认。其它开发失败按retained-development-failures核验。CONT34原2170通过/2失败及两项定向重验六文件SHA仍匹配，不改写历史。

发布语义也已读回：当前RELEASE为v0.41候选指针，父commit `6ce63569c1c6ab3b491298ebfcc5a8139d8e7807`；原v40 RELEASE与original-delivered字节保留。根verification_status仍指向实际验收证据，不预填通过。P018小试复制发生在本轮根元数据最后更新前，不能声称其根文件等于最终候选；最终包与五门核验承担最终根元数据验证。

## 原需求与阶段边界

234行唯一，JSON和CSV的ID/状态/已实现范围一致，计数 **19 implemented / 185 partial / 26 not_implemented / 4 blocked**。仅P018状态由blocked改implemented；原条款允许明确标注替代环境，裁决仅覆盖该Linux安装小试。P002/P010/Q19/Q20/Q21/Q32仅扩充实际范围/证据而保持partial；R41整行与父版本相同，其余行未变。

本轮浏览器由真实认证API准备自著合成行情、模型及预测，再由UI完成目标、比较、报告与复现。因此是实际后台工程链，不是mock，但也不是从空白机器用户全程点击导入训练的无代码验收。比较短样本没有通过降低最小样本伪装统计充分；研究结论仍INCONCLUSIVE、方法暴露POST_HOC。

完整S1尚有内部工程缺口：P002/P010完整现场旅程与引导、单组合统计整合及完整Q19诊断、Q20跨计划搜索与推断治理、Q21自足完整实验重建、Q32完整报告口径与归因。合法真实数据/许可/PIT依据、Windows目标机器验收另列外部条件。P018微算不能替代证据包驱动训练与研究重建。

真实影子也存在内部实现门禁：当前账户只支持SYNTHETIC_SHADOW/BACKFILL，shadow_runtime拒绝非合成快照，shadow_engine保留合成模型/参考/事件守卫；真实有效日核算要求非合成SHADOW及real_forward_verified。必须另行实现并验收真实mode、adapter、版本/可用性证明、有效日计数和恢复对账；不能承诺提供真实数据即可在当前版本开始真实影子。实际有效前向观察仍0日，不能靠回放/改标签折抵60日。影子不要求实盘券商账户先就绪，实盘继续禁用。

本文件完成本轮本地工程终审；私有GitHub提交、推送及远端读回由root随后执行，不能把本地PASS称为已经发布。

提交前当前CSV仅CRLF归一为LF后，再次实际执行只读核验退出0；234行内容与JSON仍完全一致。最新CSV摘要见机器核验，追加输出及命令摘要见final-readback-after-csv-lf.log/json；未重跑任何测试，原首次读回输出保留。
