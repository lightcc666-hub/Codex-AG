# CONT34 / v0.34.0-rc.1：资料裁决唯一索引缺失的受控恢复

状态：最终冻结回归执行中，尚未宣称交付验收。父提交 `37517f3b1fdeaa394640af78816ec48ebd8c3a66`；沿原工作区建立 `versions/v0.34.0-rc.1`，启动核验时无未提交改动，没有覆盖或重建旧目录。真实终端、Git远端和依赖检查通过，见 planning/connection-check.json。

## 当前实现范围

E052 有界 Linux 本地研究恢复：登记 `library_import_decision_once` 唯一索引，保护一次导入冲突裁决。新库初始化与旧库诊断分开；启动前核对固定131对象catalog定义，目标写入在缓存重放前及事务内双重守卫；普通资料请求只核验schema，不建表。可选FTS与object_versions必须整组缺失或正确；未知对象、缺少其他权威结构、重复/非法引用、内容与来源摘要不一致均拒绝。

停机控制器复用安装writer/lifecycle排他锁与真实进程归属扫描，先核健康队列时钟。预览制作SQLite一致性备份并实际隔离恢复，比较完整数据库/资产事实，绑定安装代际、控制文件与全部后端恢复实现摘要。批准只运行注册DDL，catalog同事务写不可变成功收据；原操作重放返回原收据，不冒充当前健康状态。STOP、预算、未知费用、attempt/fence、clock epoch和文档版本/检查点不变，不自动启动或继续任务。

显式catalog迁移先核完整既有结构再添加恢复审计表，不能补空丢失的检查点表。本轮发布包仅计划支持business3保持、catalog1→2及其余库0；注册实现另覆盖完整legacy v33结构的catalog0→2单元路径，不等于所有早期版本兼容。实盘保持关闭。

## 四轮验证口径

1. 分类与既有业务：85项通过；原pytest入口导入失败记录保留，改用Python模块入口。
2. 来源、CAS和权限：73项通过，含真实默认/相对路径存活进程阻断。该记录为实现过程中的源码，不充当最终冻结证据。
3. 恢复故障：15项包含实际os._exit三窗口与两种存活进程路径；独立存储/集成38项、受限安全STOP集成9项、迁移与发布清单43项以及最终迁移缺表反例3项分别通过。这些集合重叠，不相加为总覆盖数。真SQLITE_FULL由SQLite页上限触发，不宣称宿主磁盘耗尽。
4. 最终冻结：源码296文件，SHA256 `c99d69f8f9d4308db46a775e878fd7d8008b48801d671b4c3cfe09243aaf532b`。前端10项和生产构建通过；首个后端全集为2170通过、2失败，原日志/XML保留；两项metadata定向复验通过，但按用户追加门禁不作为最终全量通过。修正元数据后新的单次完整后端、真实浏览器和包迁移结果待更新；最终摘要同时保存于planning/final-source.json。构建保留581.50 kB bundle提醒。

迁移与请求缺表门禁补强前的两次完整回归主动停止，原始日志/XML与退出码分别保留为 `*-before-migration-guard` 和 `*-before-request-guard`。三类入口全部修复后的相关151项统一通过，含全部33项独立测试，独立check_record PASS；后续最终全集仍独立完成。发现的缺陷、修复和旧证据见 DEFECTS.md、review/findings.md；独立非作者审查状态以review/acceptance.md为准。

## 原需求与未验收项

原234条仍17 implemented /184 partial /28 not_implemented /5 blocked，新增整条完成0，E052仍partial。物理数据库页损坏仅拒绝并保留，不修复；其他关键约束、FTS完整重建、容量故障完整用户旅程、跨故障组合及Windows安全适配尚待补齐。真实行情/券商/模型接口、策略效果和真实前向观察未由工程测试替代；真实观察仍0，不新增凭据、付费服务或权限。

操作说明见 RUNBOOK.md；下一切片与优先级重排见 NEXT-SLICE.md 和 planning/PRIORITY-REASSESSMENT.md。最终远端SHA和逐文件读回证据待验收后填写。

## 最终发布门禁补充

用户要求修正元数据后单次完整后端回归，不以旧全集与定向用例拼接替代。根RELEASE为当前候选元数据，历史副本与Git对象保留；独立依据见review/metadata-semantics.md。旧全量2170/2及定向2原记录均未覆盖。根元数据改为引用最终验收记录，不预先声称成功。浏览器首次完整链CONT34轮询失败；独立小链正常，带响应诊断的完整链仍在核验，见round-4原始记录。

最终浏览器已完成：`final-browser-scoped` exit0，323.174秒，31脚本全部PASS，含CONT34索引故障和CONT33队列时钟故障；managed API/worker停止、端口关闭及进程记录移除均通过。最终源码构建与前端10项也通过。修正metadata后的完整后端已实际单次启动，label `final-backend-after-metadata`，明确将VERSION/RELEASE纳入输入摘要；等待结果，不重复启动。
