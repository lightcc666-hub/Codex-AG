# CONT46 共享研究集合契约（实现中，未验收）

RQ-Q20 关联 Q15/Q16/Q17/Q21；全部234条范围保持。仅COMPARISON与WALKFORWARD DEVELOPMENT；FINAL不读取、不改变。历史研究仍 POST_HOC_TRANSFER，登记早于新任务不代表盲测；真实基准/数据授权与外部搜索历史UNKNOWN，无晋级/实盘授权。

## API

`POST /api/v1/research-campaigns/preview` 输入：
```json
{"name":"研究集合","question":"固定问题","dataset_id":"ds_...","horizon":1,"members":[{"member_id":"a","name":"比较A","family":"COMPARISON"},{"member_id":"b","name":"逐折B","family":"WALKFORWARD"}],"budget":{"logical_runs":4,"candidate_fits":12,"comparison_arms":10,"reproductions":1},"uncertainty":{"method":"PAIRED_CIRCULAR_MOVING_BLOCK","block_length":5,"repetitions":200,"seed":17,"confidence":"0.95","minimum_sessions":20}}
```
uncertainty沿用BootstrapSpec（method字段请依其真实定义）；默认由服务端提供也可省略。member_id正则字母数字下划线连字符1..64，1..8成员唯一；所有预算整数0..10000，logical_runs至少1。返回 `{scope,campaign_id,initial_usage,legacy_attempts,existing_campaign_id,preview_sha256,...}`。

`POST /research-campaigns` 相同输入加 `expected_preview_sha256`。同事务重算预览摘要；变化409，已存在scope409。成功返回detail。所有写请求有幂等键，owner权限。scope仅dataset content SHA+horizon；改名/窗口/计划不能重置预算。旧活动任务存在时拒绝登记。

`GET /research-campaigns` → `{items:[detail...]}`；`GET /research-campaigns/{id}` → `{id,protocol,events,summary,...}`。summary包含budget/used/remaining、固定members及bindings/attempts、固定hypothesis_count、未知外部历史和INCONCLUSIVE。无赢家排序。

`GET /research-campaigns/{id}/bundle` → `{snapshot,expected_sha256,canonical_snapshot_json}`；`POST /research-campaigns/verify`接受同结构，纯离线历史重算，不读取当前DB/恢复权限。全wire最多16MiB，拒绝不截断。

## 现有计划绑定及内部事务

创建COMPARISON/WF新增可选 `campaign:{campaign_id,campaign_sha256,member_id}`。同scope已有集合则必须绑定；成员家族、scope、协议SHA严格一致，每成员仅一个实际清单。原已有未绑定计划仍可读取，新run禁止绕预算。未知外部尝试不记零。

`bind_plan(c,var,family,manifest,binding)` 在store_object后同事务；`prepare_run(c,var,family,manifest,run_kind)` 返回token或None，调用方将token写入payload.campaign_reservation；enqueue后 `commit_run(c,var,token,job_id)` 同事务追加。先处理原job幂等再prepare。COMPARISON每任务logical1/arms5，REPRODUCE另reproductions1；WF DEVELOPMENT logical1/fits=folds×alphas。失败取消仍占用，物理重试不重复扣logical。`record_job_state(c,var,job_id)` 记录任务状态attempt/fence；`verify_run(var,family,manifest,payload,job_id=None)` 执行及发布校验；`plan_status(var,family,manifest)` 供现有详情。

固定主要假设数：每COMPARISON三候选对可交易等权，每WF一个合并预测MSE诊断。缺失/失败不删分母；不从95%bootstrap倒推p，所有推断保持INCONCLUSIVE。金额归因不等于因果效果。

所有固定成员必须先绑定完整实际清单（参数/成本/窗口/来源/评价器均由清单SHA固定）；首次reservation才可执行并封闭集合，之后不能换成员或补绑定。`verify_snapshot(snapshot, expected_sha256)`是纯离线入口，expected_sha256须来自独立可信锚；包内自带摘要不证明来源。
