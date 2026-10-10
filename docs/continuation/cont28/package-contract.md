# CONT28 整应用 ZIP 包合同

实现：`scripts/release_packages.py`；仅标准库，不导入包内应用、不安装依赖、不执行迁移或任意脚本。控制器负责人 owns `application_releases.py`，包负责人不修改控制器或审批目录。

## 函数与边界

- `build_package(source_root, archive_path, *, release_id, application_version, schema_contract, config_contract, migrations=None)`：明确本地构建，目标必须不存在；返回下述 inspection。不批准。
- `inspect_package(archive_path)`：逐项检查 ZIP 和清单、内容摘要、前端引用、版本和锁；返回 `trusted:false`。完整性不是可信执行许可。
- `register_package(install_root, archive_path, release_id)`：重新核对控制器既存批准目录与当前 Python 环境，解包到新的完整版本槽；无审批参数。重复完全相同登记可读回；未批准包不得建立槽。
- `verify_registered_release(install_root, release_id)`：在控制器 precheck、activate、rollback 前调用；重新读批准目录、原始 ZIP、槽逐字节内容与当前环境。返回 inspection + `trusted:true, release_id, slot_path, environment_fingerprint`。
- `environment_contract(requirements_lock_bytes)`：校验每个精确锁依赖的本机已安装版本，返回环境字段；缺依赖或版本不符抛错，不安装。
- 统一错误 `PackageError(ValueError)` 带 `.code`，不含认证令牌或正文内容。

Inspection：`{archive_sha256, manifest_sha256, source_identity_sha256, manifest, trusted}`。所有 SHA 使用完整 bytes 的 SHA256。源码身份是排序 file_manifest 的规范 JSON 摘要，不是提交签名。环境 fingerprint 是 python/platform/machine/locked_dependencies 四项规范 JSON 摘要。

## 批准与布局

`install_root/controller/approved-builds.json` 由已有可信控制器/内部审核流程事先写入：

```json
{"format_version":1,"entries":{"release-a":{"approved":true,"application_version":"1.0.0","archive_sha256":"<64hex>","manifest_sha256":"<64hex>","source_identity_sha256":"<64hex>","approval_provenance_ref":"内部审查证据标识"}}}
```

包模块没有 `approve` 函数、审批 CLI 或自报 expected SHA 参数。register 不能把一个任意包写入目录后自己批准。此目录是进程外信任输入，包模块不声称能抵抗同一 OS 身份恶意修改可信目录。

登记原包保留在 `packages/<release_id>.zip`，版本槽在 `releases/<release_id>/`。登记用独占文件锁防并发，临时完整槽校验后 rename。进程异常留下登记锁会阻塞；恢复由控制器核对事实后处理，不猜测过期锁。重新验证检查槽文件无添加、缺失、字节变化、符号链接、硬链接或额外空目录。启动环境必须 `PYTHONDONTWRITEBYTECODE=1`，不向已安装槽写 pycache。

## Manifest format 1（禁止未知字段）

- `format_version:1, release_id, application_version, source_identity_sha256`。
- `file_manifest:[{path,size,sha256}]`：按路径排序；不含 manifest 本身。
- `dependency_locks:[{path,sha256}]`：精确两个：`requirements.lock`、`apps/web/pnpm-lock.yaml`。
- `environment_contract:{python,platform,machine,locked_dependencies,dependency_fingerprint}`：Python 完整版本、操作系统、体系结构、锁定 Python 包版本。已构建前端不需要安装 Node 依赖；前端锁仍被冻结校验。不声称验证另一个 Windows 环境。
- `frontend_entry:"apps/web/dist/index.html"`：入口本地 script/stylesheet 必须在包中，无外部 CDN；必须至少一个 JS。
- `schema_contract:[{database,version_basis:"SQLITE_PRAGMA_USER_VERSION",read_versions:[0],write_version:0}]`：四个数据库必须且只能各出现一次：business.sqlite、research_catalog.sqlite、ledger_shadow.sqlite、artifact_publication.sqlite。读集合须含写版本。实际是否匹配运行数据由控制器检查，包模块不打开业务数据库。
- `config_contract:{format_version:1,required_keys:[],forbidden_keys:[]}`：设置键名的声明，不携带真实配置秘密。禁止两集合冲突。控制器核对实际 settings。
- `migrations:[{registered_id,database,from_version,to_version,reversible}]`：只校验声明形状，不执行。root 批准的已知 handler 为 application-release-history-v1、business.sqlite、0→1、reversible:true；未知或不可逆迁移即使包完整，也必须在激活阶段 BLOCKED，交人工决定。不可把包中 reversible 声明当作已实现逆迁移。
- `compatible_controller_versions:["1"]`。

`VERSION` 文本与 `RELEASE.json.version` 必须等于 application_version。RELEASE 其他历史验证说明原样保留，不当作审批证据。

## 收录、预算与安全校验

完整运行源码树：apps/api、services、packages、scripts、config；前端 apps/web/src 与已构建 dist，必要 web 配置/包文件/锁；根 VERSION、RELEASE.json、requirements.txt/lock、既有 README/AGENTS/PRD/Plan、无秘密的 .env.example，以及存在时 apps/__init__.py。排除 var、第三方 node_modules、.venv、docs 证据、缓存、pyc/tsbuildinfo。不会打包用户资料或运行数据库。禁止已知凭据文件名与密钥/数据库/行情文件扩展名；此过滤不是任意正文秘密扫描，批准流程仍须复核来源。

ZIP 仅普通文件且只接受 stored/deflate，拒绝未知 extra/comment、加密、链接/特殊文件、绝对/上级/反斜线路径、非 NFC、Windows 保留名/冒号/尾点尾空格、重复路径/大小写冲突、额外/缺失文件和不符摘要。没有 `extractall`。

上限：10000 个应用文件，单文件 16 MiB、总展开与包 bytes 各 128 MiB，展开/压缩比不超过 200。读取构建文件前检查预算；解包前校验整个 ZIP，且保留原包再次摘要核对避免两次读取变化。没有调用包内 import/install/migration。

## 实测与限制

第一轮 33 项测试通过；加固后 37 项通过，含真实当前完整 checkout 的 ZIP 构建与检查（仍只是未批准检查，不运行包代码）。测试的批准目录由显式测试控制器夹具建立，不是产品提供的自批准功能。恶意包 Python 内容故意抛错，登记/校验未执行它。

包模块不宣称实现服务停写、数据库备份恢复、升级原子切换、激活后健康检查或回滚门禁；这些由控制器独立验证。本模块尚待独立安全审查与最终冻结版本集成测试。

## 可执行的最小构建示例（Python API）

在受审查控制器 checkout 的根目录执行，使用已经满足 requirements.lock 的现有 `.venv`。示例只创建 ZIP，不登记、不批准、不启动服务。先把输出路径改为私有构建目录内**尚不存在**的文件；SOURCE 必须是有权使用且已构建前端的完整源码目录。不要把运行目录当作 SOURCE。此命令不会替你构建前端或安装依赖。

以下默认生成四库 `PRAGMA user_version=0`、不迁移的版本。必须先由控制器预检核对实际库版本；这些 0 是本轮已核验基线，不能套用到其他安装。`application_version` 读取源 VERSION，RELEASE.json.version 必须相同；示例不修改二者。

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python - <<'PY'
import json
from pathlib import Path
from scripts.release_packages import build_package, inspect_package

SOURCE = Path.cwd()  # 当前受审查源码；也可改为已审查的独立 staging 绝对路径
ARCHIVE = Path('/absolute/private-build-output/research-release.zip')
RELEASE_ID = 'research-build-a'  # 仅包标识，不代表已审批
APPLICATION_VERSION = (SOURCE / 'VERSION').read_text(encoding='utf-8').strip()

# 只有已审查的目标版本确需固定 0→1 迁移时，才显式改为 True。
# 不要为“让预检通过”而猜测或扩大版本范围。
INCLUDE_HISTORY_MIGRATION = False
schema_contract = [
    {
        'database': name,
        'version_basis': 'SQLITE_PRAGMA_USER_VERSION',
        'read_versions': [0, 1] if name == 'business.sqlite' and INCLUDE_HISTORY_MIGRATION else [0],
        'write_version': 1 if name == 'business.sqlite' and INCLUDE_HISTORY_MIGRATION else 0,
    }
    for name in (
        'business.sqlite',
        'research_catalog.sqlite',
        'ledger_shadow.sqlite',
        'artifact_publication.sqlite',
    )
]
config_contract = {
    'format_version': 1,
    'required_keys': [],   # 本示例无新增设置键要求；按已审核目标契约填写，不放实际配置值。
    'forbidden_keys': [],
}
migrations = [{
    'registered_id': 'application-release-history-v1',
    'database': 'business.sqlite',
    'from_version': 0,
    'to_version': 1,
    'reversible': True,
}] if INCLUDE_HISTORY_MIGRATION else []

result = build_package(
    SOURCE, ARCHIVE,
    release_id=RELEASE_ID,
    application_version=APPLICATION_VERSION,
    schema_contract=schema_contract,
    config_contract=config_contract,
    migrations=migrations,
)
checked = inspect_package(ARCHIVE)
assert checked == result
assert checked['trusted'] is False
print(json.dumps({
    'archive_path': str(ARCHIVE),
    'release_id': RELEASE_ID,
    'application_version': APPLICATION_VERSION,
    'archive_sha256': checked['archive_sha256'],
    'manifest_sha256': checked['manifest_sha256'],
    'source_identity_sha256': checked['source_identity_sha256'],
    'file_count': len(checked['manifest']['file_manifest']),
    'trusted': checked['trusted'],
}, ensure_ascii=False, indent=2))
PY
```

也可从**已验证的既有 source_manifest** 复制 schema_contract/config_contract，再针对获批变更显式修改；这不会自动证明新数据版本兼容，仍需控制器核对实际库。迁移只能是上述固定声明或空列表；其他/不可逆声明即使形状通过 inspect，也不能激活，须人工决定。真正回滚按原备份恢复，不从 `reversible:true` 推导任意逆向执行能力。

构建结果输出三个摘要，供有权审核流程核对实际来源与兼容范围；不要直接将输出复制成自批准目录。仅在**事先已有**授权 `controller/approved-builds.json` 且所有字段匹配时，才可按 RUNBOOK 使用 `register --archive ... --release-id ...`。随后使用实际返回的 ID 和代际预检/初始化/激活，不能跳过控制器门禁。

### 包收录与登记中断的操作说明

根 `tests/`、`apps/web/tests/`、测试运行目录、`var/`、真实凭据和数据库不进入包。`scripts/` 下已有浏览器验收脚本及 validate-release 等诊断入口**可以随源码保留**；它们是文件，不会因 inspect/register 自动执行。收录这些入口不等于运行过它们，也不代表其产物或测试运行数据入包。构建后应复核 file_manifest，确保源码树中没有误放的用户文件；路径过滤不能证明任意文本里没有秘密。

若登记进程中断并返回 `REGISTRATION_BUSY`，应先停止尝试，人工核对 `controller/package-registration.lock`、原包摘要、暂存目录、最终版本槽和是否仍有登记进程；保留首次失败证据。模块不会判定“过期”或自动抢锁，`release-manager recover` 也不能代替包登记锁的人工核查。不得直接删除锁来绕过一致性检查；恢复步骤应由有权维护者按已核实的现场事实决定。
