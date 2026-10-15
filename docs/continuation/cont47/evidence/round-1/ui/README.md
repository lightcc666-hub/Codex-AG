# CONT47 UI 开发期检查

尚未构建浏览器产物、未启动API/worker/browser，未运行前后端全集。

- types-1：apps/web cwd，`./node_modules/.bin/tsc -b`，失败：UUID推断template literal不能接受用户编辑业务键。
- types-2：修改脚本错误相对路径未运行成功，因此同一TS错误仍在，保留日志。
- types-3：显式useState<string>后同命令通过。
- types-4与unit-1：实际命令 `./node_modules/.bin/tsc -b > /tmp/cont47-ui-types-4.log 2>&1 && node --test tests/cont47AccountLifecycle.test.mjs > /tmp/cont47-ui-unit-1.log 2>&1` 退出0。2项定向渲染测试通过：签名金额pattern与明确批准初态；未知查询/派发/待撤确认分开且不会渲染时写入。

上述为开发期检查非最终冻结证据；随后补充了批准前固定账户事实与差异说明，待后续统一检查。真实普通用户八旅程仍需独立浏览器验收。
