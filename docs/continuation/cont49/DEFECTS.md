# CONT49 有界缺陷与验证记录

所有记录均为本地合成工程范围；原234条范围不变，不表示S1或全PRD关闭。

- 领域阶段：固定Decimal精度显示极大数可能溢出，改为整数HALF_UP；20通过旧记录保留，修正后21通过，不累加。
- 现金流阶段：错误中间件返回HTTP500，注入用例误期待异常穿透。修正测试为500+独立持久化未发生+同key重试唯一生效；33通过1失败保留，修正后39通过。独立重hash反例补协议synthetic/transport、bool整数与来源空白检查。
- stage3静审：早盘“收盘”时点混合日末事实，固定INITIAL/SESSION_END为上海15:00精确时点；旧价微秒和未来available_at拒绝；坏结构使用422。
- stage3静审：单次选择未构成持久政策，新增不可变policy及命令链、CAS版本；真实时钟预登记UNKNOWN，LOCAL_SIM登记事件边界显式验证。关闭周期仅影响后续报告，不删历史。
- stage3静审：旧价可借CURRENT标签绕过近似登记，按实际valuation_time比较；报告内容hash不含创建审计时间，同内容换业务key复用身份。
- stage3 attempt1：105通过1失败，canonical尾空格被继承输入配置自动去除。产品VerifyInput禁用字符串strip，不放宽原409断言。原现场/tmp/cont49-period-stage3-attempt-1及JUnit/log/result保留；部分新源码已原hash拷贝source-snapshot，未拷到的已变文件在snapshot-record明确列出，不声称完整冻结副本。
- stage3扩展静审：完整历史缺少政策未引用版本/命令证据、前缀倒退和同账户分叉可拼接风险。新增全policy archive、独立命令request hash、链单调、report policy属于全集、report events为最终ledger精确前缀与protocol相同。
- stage3 attempt2：单次111通过、0失败/错误/跳过，1项既有anyio弃用警告，22.45秒。包含作者与非作者的手算、45会话跨月、政策篡改、真实子进程提交前后丢失和STOP恢复。运行源码hash稳定，现场约121MiB保留。仅为定向，不替代最终全集。

尚待：新UI预检、最终候选冻结后的完整适用后端/前端/浏览器/隔离包、独立最终验收与私有同步。任何新失败继续保留，不自动删除或通过降低标准交付。

- UI预检1：真实浏览器在政策select精确可访问名称定位失败；为新组件全部9个select补aria-label，不修改共享Field或放宽定位。运行目录及截图保留。
- UI预检2：JSON.stringify比较对象键顺序误报历史改写；独立只读DB、原创建响应、下载anchor证明内容与SHA一致。改为严格deepStrictEqual并另核独立SHA，完整读回存档，不放宽历史不变要求。
- UI预检3：真实浏览器用户旅程通过，7秒量级UI步骤（完整构建/启停约15秒），纯现金入出金、政策/报告/周关闭保留、真实下载完整历史、坏锚拒绝均通过。源码前后不变，服务正常停止；不代替最终全浏览器。

## 最终包首轮：旧输入身份守卫（07:31 UTC）

完整浏览器已通过。隔离包首例 rule_baseline-unified 返回 NOT_RUN / RESOURCE_OR_ENVIRONMENT_DIFFERENCE，numerical/governance 均未运行；原 final-package.log、package-result.json、输入、ZIP 和隔离目录全部保留。输入来自 v48 当时的 current-reconstruction-inputs，当前 v49 apps/api identity 已变化，守卫正确拒绝。不能修改旧输入 identity 或降低 EXACT 标准。修正方案为当前冻结 API 重新生成原15类研究案例，结合本次全浏览器真实下载的5类账户历史输入，保持20项完整范围后单次重跑包检查。产品445文件和元数据不改，后端2896与全浏览器只绑定此冻结身份。

## 归档v2前置计量失败（07:39 UTC）

实际exit1，runtime-preservation-v2.log保留；源130733成员逐项统一追加100字节的保守估计超过48MiB门，尚未创建staging或持久归档目录。修正限定为与writer完全同构的UTF8 JSON行字节估计（普通文件64字符SHA占位，目录/链接无SHA），48MiB实际manifest限制、每副本250MiB和每挂载512MiB reserve不变；v2源码留存，新v3须独审后执行。不得把本失败当保全通过或删除任何现场。
