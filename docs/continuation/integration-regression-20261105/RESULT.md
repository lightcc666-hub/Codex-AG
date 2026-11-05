# 结果与复现

受测产品源码 bc2d9816：后端457项、前端60项通过；0失败、0跳过。分组及每项名称见 JUnit XML。此次没有发现需修改产品源码的确定性故障；独立复核另见 REVIEW.md。

| 分组 | 通过 | 范围 |
| --- | ---: | --- |
| shadow | 113 | 离线准备、60有效日窗口、回执、代码转换、证据流、逐决策公司行为、强制准入 |
| paper | 118 | 模拟账本、每日运行、报告、真实进程重启恢复、对账与幂等 |
| imports_backtest | 226 | 样本预检、原始导入、解析、参考数据、连续性、模型与回测、HTTP/worker集成、首次使用检查 |
| web | 60 | Node测试；未执行浏览器 |

Python 3.12.14，requirements.lock 29项均匹配已有项目虚拟环境。Node 24.19.0，缓存精确 pnpm 11.19.0，安装树内部锁文件与源码 pnpm-lock.yaml 字节相等。源码、锁文件相对7a738811无前端变动。在独立复制目录重新执行 tsc -b 与 vite build，三个产物SHA256全部与当前工作树旧dist一致。因此旧产物对应本次前端源码；不代表前端已有新增离线功能的UI。完整输入及输出摘要见 build-inputs.json。

## 实际命令

后端通用形式（每组具体测试文件可由对应XML的 classname 得到）：

```sh
ASHARE_VAR_DIR=/tmp/integration-review-20261105/GROUP-runtime /workspace/Codex-AG/.venv/bin/python -m pytest TEST_FILES --basetemp=/tmp/integration-review-20261105/GROUP-cases --junitxml=/tmp/integration-review-20261105/GROUP.xml -q
```

前端源码复制到 `/tmp/integration-review-20261105/web`（排除dist/node_modules/tsbuildinfo），仅复用原有node_modules的符号链接。未安装依赖、未改变项目锁：

```sh
COREPACK_HOME=/tmp/codex-ag-baseline-validation/corepack COREPACK_ENABLE_NETWORK=0 corepack pnpm --version
COREPACK_HOME=/tmp/codex-ag-baseline-validation/corepack COREPACK_ENABLE_NETWORK=0 corepack pnpm --config.verify-deps-before-run=false run build
COREPACK_HOME=/tmp/codex-ag-baseline-validation/corepack COREPACK_ENABLE_NETWORK=0 corepack pnpm --config.verify-deps-before-run=false test
```

## 故障和限制

初次 corepack 未指向已有缓存，报用户home缓存目录不存在；改用现有临时缓存。依赖摘要脚本初次用了系统Python，缺iniconfig；改用锁定项目虚拟环境后29项全匹配。这两项为检查脚本环境选择错误，非产品故障。

前端初次 pnpm run/test 的默认依赖状态检查试图触发install，在home存储目录创建时报ENOENT；失败日志原样保留。核对已安装锁后，仅为本次命令关闭自动安装检查，构建和测试均成功；没有修改网络、安全或持久pnpm配置。此运行证明已有锁定安装树可用，不是本轮重新下载/冻结安装成功的证据。

仍有Vite 855.44KB主JS超过500KB提示，及后端anyio弃用和Pydantic Field元数据警告。未发现此次断言失败。未运行完整后端套件、CONT54专用恢复演练、Windows原生验证、浏览器E2E或任何真实来源测试。工作树无本地.venv，验证显式复用原工程隔离环境；并不使该工作树达到Windows首次使用门槛。真实观察有效日仍为0，真实输入守卫未解除。原线程未推送成果仍待明确衔接。
