# 合成纸面表单配套构建

源版本：`d96f9336b6f8c248a0964346cf0d7afb846fed88`。仅补齐其中文表单静态产物与相关验证，未改应用源码、权限、锁文件或交易守卫。

Linux 本地工作台按根目录启动说明启动后，选择“纸面准备检查”（`#paper-workbench`），可预览固定两证券合成样例，明确确认登记，再单独确认历史演练。登记不自动运行，不连接真实行情或券商，不增加真实观察天数。来源撤回、未知请求结果和停止状态仍由后端独立检查。

使用已有锁定依赖：Node 24.19.0、TypeScript 5.7.3、Vite 6.4.3；未安装或下载软件。实际受控命令如下，完整命令和监控结果见 `evidence.json`：

```bash
node apps/web/node_modules/typescript/bin/tsc --noEmit -p apps/web/tsconfig.json
node apps/web/node_modules/vite/bin/vite.js build apps/web --outDir /tmp/ag-paper-starter-delivery-c96zf8nj/dist --emptyOutDir false
```

上述 `/tmp` 路径是本次新建现场，复验须另建独立输出目录，不能原样覆盖现场。监控设置 Node 堆上限 1024 MiB、Go 单工作线程和 128 MiB 软内存目标；保留 cgroup 原始内存余量 2 GiB、开发盘 1 GiB，并提前停止接近限额的本任务子进程。未调整系统设置或终止其他工作。

构建退出 0，Vite 用时 3.49 秒，1664 个模块；全应用类型检查退出 0。3 条实际 API/React 事件桥通过，覆盖新手登记与独立演练、登记回包丢失后原请求确认、工作台两日合成记录及审核过期/撤回。使用本轮实际 API 响应的 24 项组件检查全部通过、无跳过。测试均为合成或假接口，无真实浏览器。

93 份构建输入前后摘要一致。先在新目录构建并解析产物依赖，再仅新增 `assets/index-C9pwhBRK.js`（989732 字节），复用内容一致的 CSS，最后原子更新 `index.html`。8 个旧资产摘要保持不变，无目录清空或旧资产删除。

实际 FastAPI ASGI HTTP 检查中，首页、SPA 回退和新 JS/CSS 返回 200，响应字节与构建产物一致；8 个旧资源仍能读取。未认证访问新状态接口返回 401，隔离合成所有者访问返回 200，真实运行/实盘标志仍关闭，真实观察天数为 0。未启动 TCP 监听、浏览器或生命周期调度器；这不是 Windows 原生、浏览器操作或完整服务启动验收。

警告保留：Vite 单块超过 500 kB；Starlette TestClient 的 BlockingPortal 别名弃用警告。辅助解析器路径探针首次因 pnpm 符号链接解析位置返回 `MODULE_NOT_FOUND`，改为依赖实际路径后 AST 检查通过，未更换依赖。前轮构建失败仍保存在旧证据中；本轮未重跑完整后端或整个前端测试套件。

原 `.agents/skills` 及 `/workspace/.agents/skills` 不存在，未读取或执行其他仓库技能。H 股未跟踪文件保持原样。没有删除、备份、推送、环境重启或真实交易操作。独立复核及资源监控见本目录证据。
