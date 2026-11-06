# Windows只读安全诊断（未准入）

基于655d13f6独立续作，未改冻结84314530，未推送、不涉及真实数据或实盘、不启用浏览器。前轮默认合成var可能被测试导入初始化的记录仍原样保留于migration-preview-handoff-20261106/RESULT.md；本轮所有pytest显式指定新ASHARE_VAR_DIR。

## 用户入口与实际功能

`python scripts/preview-workbench-migration.py C:\project\var --windows-security --output C:\reports\new-preview.json`

复用已有预览，结果始终BLOCKED/退出2，不迁移、修ACL、提权或授权启动。windows_security子报告提供逐级祖先到目标的只读诊断（根目录诊断不代表其所有子文件）。同一接口也可诊断单个文件。只有常规绝对盘符路径和GetDriveTypeW报告固定介质才进入采样；UNC、设备路径、ADS、点段和保留名拒绝。

CreateFileW仅使用OPEN_EXISTING、READ_CONTROL和FILE_READ_ATTRIBUTES，句柄不继承，允许共享读写删除，不阻止运行。OPEN_REPARSE_POINT与BACKUP_SEMANTICS用于目录/重解析点采样，不开启备份权限。每级持有句柄读取文件标识、链接数、属性、owner是否存在、DACL是否存在/非NULL/保护位、ACE数。GetSecurityInfo与元数据使用同一句柄；缓冲区LocalFree，句柄逆序关闭。不存在写ACL、修改权限、读取凭据文件内容、枚举进程环境或输出SID/原始描述符的调用。异常只返回稳定错误码。

NULL DACL直接拒绝，空DACL记录ACE数0并以单独的EMPTY_DACL错误保守拒绝（可用性待核验），不当作NULL；两者均不授权工作台。ACL保护位、非空ACL甚至稳定快照均不证明有效权限安全：没有判断各ACE主体、组成员、拒绝顺序、条件ACE、完整性或所有者修改权限。两次只比较所采集摘要字段，不能发现同数量同属性的ACE权限变化。句柄共享删除允许目录替换，因此这只是时点证据，不能授权后续通过路径打开的对象。固定介质也不证明支持所有文件系统安全语义。报告一直acl_effective_access=NOT_EVALUATED、admission_allowed=false、queue_usable=false。

## 官方依据与启动域结论

- [GetTickCount64](https://learn.microsoft.com/en-us/windows/win32/api/sysinfoapi/nf-sysinfoapi-gettickcount64)只给启动后的毫秒数，不是不可混淆启动身份。
- [NtQuerySystemInformation](https://learn.microsoft.com/en-us/windows/win32/api/winternl/nf-winternl-ntquerysysteminformation)警告接口未来可能变化或不可用；本轮所查公开契约未建立可直接采用的稳定boot GUID协议。不调用未承诺的SystemBootEnvironmentInformation数值，不用墙钟减uptime、WMI启动时间或随机文件充当可信域。此结论是当前证据不足，不是断言Windows绝无可用方案。
- [GetSecurityInfo](https://learn.microsoft.com/en-us/windows/win32/api/aclapi/nf-aclapi-getsecurityinfo)提供句柄关联描述符；释放要求采用LocalFree。
- [CreateFileW](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew)支持OPEN_EXISTING及目录/重解析点标志；失败不提高权限重试。
- [GetSecurityDescriptorControl](https://learn.microsoft.com/en-us/windows/win32/api/securitybaseapi/nf-securitybaseapi-getsecuritydescriptorcontrol)读取WORD控制位。
- [NULL和空DACL](https://learn.microsoft.com/en-us/windows/win32/secauthz/null-dacls-and-empty-dacls)权限语义不同；不能只凭“有DACL”判定安全。
- [GetAclInformation](https://learn.microsoft.com/en-us/windows/win32/api/securitybaseapi/nf-securitybaseapi-getaclinformation)取得ACE数量；不是AccessCheck。
- [GetDriveTypeW](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getdrivetypew)及[GetFileInformationByHandle](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getfileinformationbyhandle)仅用于卷类型与同句柄对象证据。

## 仍须Windows实机完成

原生ABI和资源释放、真实ACL读取/拒绝、空与NULL DACL、受限用户与组、父目录可替换权限、junction/symlink/重解析点、共享冲突、盘符映射/网络盘/文件系统限制，及运行中ACL与路径变更。未评估有效访问前不能开放。可信启动域仍需选定有可验证契约的机制，并跨冷启动/快速启动/休眠/恢复/墙钟变化验证；原生锁竞争与崩溃释放还需现有Windows原生测试。三个原生测试在Linux明确跳过。guarded_workbench、release平台锁和queue_clock原有门禁完全不变。

## 验证结果

最终集成41通过、3原生测试跳过、1实际release启动用例有意不选（本轮未改发布运行时），详细耗时见tests-final2.log。独立13项通过包含于该集，不重复加总。覆盖元数据只读标志、不继承句柄、API结构布局/缓冲寿命替身、异常释放、空/NULL DACL、路径别名、句柄关闭失败与CLI退出2。真实Windows接口未执行。

独立首轮发现空DACL未区分拒绝、上标设备名遗漏，均修复；失败日志保留。[微软命名文档](https://learn.microsoft.com/en-us/windows/win32/fileio/naming-a-file)确认COM¹/²/³与LPT¹/²/³也为保留名。CLI使用原始输入做安全路径校验，避免Path先消除点段。本轮不重跑无关前端/长后端套件，无源码外安装或安全设置修改。
