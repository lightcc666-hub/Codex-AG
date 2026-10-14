# CONT32：文献检查点中文操作说明

本说明适用于本地研究环境，真实交易入口仍关闭。解析和翻译都固定创建任务时的资料版本与原文，新增论文版本不会替换运行中的旧版本。

## 本地解析

打开资料版本的“版本解析与原件”，创建原文或PDF解析任务。任务下方“文档检查点与恢复”显示已保存单元数；计数包含清单，不等于成功页数。PDF按页保存、文本按段保存，结果仍须人工核对公式与排版；扫描件不执行OCR。

请求取消后等待任务进入CANCELLED；系统在安全点停止。FAILED/CANCELLED时，所有者填写继续原因并点击“核对后继续本任务”。服务重验原文、版本、处理器、校验链及尝试状态后，用同一任务号重新排队。尝试累计上限3次，不重置预算或STOP。旧worker无权继续写入。若原文或处理器已变化，恢复被阻断；保留旧任务与证据，不能覆盖旧检查点来掩盖问题。

## 翻译恢复

本次未新增翻译发起GUI，翻译默认关闭。授权环境可通过GET `/api/v1/jobs/{job_id}/document-checkpoints`查询摘要；只有持久保存`translation:result`才可由所有者POST `/api/v1/jobs/{job_id}/resume-document`，请求含当前`expected_attempt`、`expected_fence`及`reason`。继续仅复用已经返回的完整批次，不增加供应商调用。

只有`translation:started`、网络响应不明或返回保存失败时，结果未知，禁止重发。已返回结果也不证明费用已结算：预留继续保留，actual_cost未知，需另行核对供应商结果及账单。本次验证仅MockTransport，无真实供应商请求。

## 异常及迁移

磁盘满、schema缺失、触发器或摘要损坏均有明确错误，先修复存储或审查迁移，不删除旧证据或换新幂等键盲重试。返回503经统一错误层可能显示通用中文消息，可按错误代码定位：DOCUMENT_CHECKPOINT_MIGRATION_REQUIRED、DOCUMENT_CHECKPOINT_SCHEMA_INVALID、DOCUMENT_CHECKPOINT_STORAGE_FULL、DOCUMENT_CHECKPOINT_INTEGRITY。

managed release需要显式注册迁移`offline-document-checkpoints-v1`：research_catalog.sqlite从0到1，包schema contract声明read_versions[0,1]/write_version1。迁移只在新候选代际执行；同批最多每库一条注册迁移，不支持任意SQL。不同库非全局原子事务，后续库失败时拒绝切换活动指针，保留候选用于审查；重验后可按控制器流程重试。旧运行库不由worker隐式建表。

资料正文存research_catalog.sqlite；business.sqlite仅任务、租约、事件与预算。API持业务租约事务及写协调锁完成catalog提交。若catalog提交后、业务事件提交前崩溃，可留有完整检查点而缺少事件；应以校验通过的检查点为准，不能以缺事件为由重发付费调用。

Windows仅保持既有超时边界且未真机验证；控制器Windows仍拒绝。本轮不提供生产部署或真实交易恢复授权。

## 明确保留的时钟边界

CONT32继承现有队列的墙钟租约。它验证当前worker/attempt/fence和租约值，但尚未完成通用队列的双时钟异常保护；墙钟回拨或前跳可能影响租约期限判断。发现系统时间异常应暂停受影响服务并核对，不把本文的文档继续入口当作时钟恢复批准。下一切片见NEXT-SLICE.md；此限制也是E052仍partial的原因。
