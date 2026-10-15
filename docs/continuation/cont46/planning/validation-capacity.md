# CONT46 验证容量与运行器

2026-10-15 只读实核：workspace 可用约3.1 GiB，/tmp 4.5 GiB。旧失败 `/workspace/c45b` 约4.0 GiB、旧成功 `/tmp/c45b4` 约3.9 GiB原地保留；没有删除、移动或压缩替换。平台显示的其他8.8GiB挂载是受限平台目录，不作为额外容量使用。

单一目录不足原6GiB启动预算。最终全集仍为一次pytest全tests、一个JUnit，不分片拼接。外置验证插件仅路由tmp_path_factory.mktemp到两个全新目录，默认 `/tmp/c46b/final-backend/py` 和 `/workspace/c46b-secondary/final-backend/py`。按较大剩余空间选择文件系统，同basename始终绑定原root；调用原pytest mktemp实现，保留numbered/nonnumbered语义。getbasetemp仍返回原主目录；副目录产生的tmp_path不再位于getbasetemp之下，这是明确的环境路径差异，不宣称完全保留该父子关系；实际检索现有tests未发现直接依赖getbasetemp或tmp_path_factory的产品测试。所有分配记录含前后free和实际路径，插件不删除任何目录、不改变收集或断言。

启动要求两mount不同、合计至少6GiB、每mount至少0.5GiB，后续每次分配均检查0.5GiB底线。选择为容量管理而非降低产品测试标准。单测试正在运行时的写入仍可能消耗储备，运行器每20秒记录两mount可用量，不自动重试或终止。先完成浏览器/包并核对容量，后端独占真实进程测试；构建/前端也按当前保守互斥runner依次执行。

Runner保留源清单、根元数据/依赖锁、原CONT34六份证据及CONT45三候选preservation SHA前后核验；额外保存插件自身SHA。默认不执行，必须显式--execute；原路径存在即拒绝，不覆盖历史。最终元数据修正完成再冻结、一次完整后端，定向结果不能替代。

外置插件小型自测仅为运行器验证：路由、重复basename、编号唯一、非编号冲突、路径遍历、getbasetemp不变、空间拒绝、两个空样本pytest夹具、重复路径拒绝；PASS_HARNESS_ONLY，不计产品测试。样本原目录 `/tmp/cont46-router-selfcheck-1099597797` 保留，日志见 ../evidence/harness/。独立审查待root安排；产品全集尚未运行。
