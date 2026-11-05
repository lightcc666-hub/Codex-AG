# 当前续作本地环境安装与预检

源码44cddda03294b8fe69f82a4a7726bb0824a64e32，目录/workspace/Codex-AG-action-pit。本次在该目录新建独立.venv及apps/web/node_modules；未清理或修改原工程环境。Python3.12.14、Node24.19.0、pnpm11.19.0。

按scripts/install.sh同等步骤执行，明确指定官方PyPI与npm registry：

```
python3 -m venv .venv
env -u PIP_EXTRA_INDEX_URL -u PIP_FIND_LINKS PIP_CONFIG_FILE=/dev/null PIP_INDEX_URL=https://pypi.org/simple .venv/bin/python -m pip install --no-cache-dir -r requirements.lock
# 在apps/web内，复用既有精确版本Corepack缓存，不下载新包管理器
COREPACK_HOME=/tmp/codex-ag-baseline-validation/corepack COREPACK_ENABLE_NETWORK=0 corepack pnpm install --frozen-lockfile --registry=https://registry.npmjs.org --store-dir=/workspace/cont54-runs/local-install-20261105/pnpm-store
COREPACK_HOME=/tmp/codex-ag-baseline-validation/corepack COREPACK_ENABLE_NETWORK=0 corepack pnpm --config.verify-deps-before-run=false run build
# 回到项目根目录
.venv/bin/python -m pip check
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/manage.py check
```

全部退出0。29项Python锁定依赖一致，pip check无破损依赖；pnpm冻结锁安装成功；tsc类型构建与Vite构建通过。产物index-C3_uRimO.js、index-BGuMY2hj.css与已有提交逐字节一致，git diff为空。源码/锁文件/产物SHA256见provenance.json。

只读预检返回LOCAL_PREREQUISITES_PRESENT，项目venv、Python、锁定依赖、前端资源及本机时钟五项通过。检查前后既有var中8个文件摘要不变；未初始化新运行库、启动API/worker或读取账户令牌。为验证副作用比对了文件摘要，未导出内容。

保留提示：Vite主包863.68KB超过500KB；pip check提示默认缓存不可写但检查成功，未修改权限。无需升级pip或依赖。本次没有重复运行功能长套件，未做Windows/浏览器验收，未触碰原线程或真实交易；冻结84314530不变。

当前已消除“缺项目.venv”的Linux前置阻塞。启动后的API/worker健康与已有运行库恢复尚未在本次验收；下一步需按既有安全流程启动并diagnose，本任务未启动服务。
