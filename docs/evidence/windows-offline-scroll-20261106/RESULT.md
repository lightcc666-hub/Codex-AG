# Windows 离线研究首用路径检查

基线 692644778da7948e3c05ebae90011bb0aa0cf76d，分支 continuation/windows-offline-scroll-20261106。

环境仅 Linux，无 pwsh/powershell/wine。只读核查 install.ps1/start.ps1/start-history-research.cmd、锁定依赖安装器、桌面预检及用户说明。未修改安装源、安全配置或工作台门禁。确认现有 GUI 主表单固定高度且无滚动，文件/声明/费用/提示较多时无法保证底部操作可达；声明向导同样缺滚动。

最小修复：ScrollableForm 供两个现有窗口复用，双轴滚动条、屏幕约束的初始尺寸、内容子控件 FocusIn 跟随；没有 bind_all、全局键盘钩子、浏览器、研究算法或数据写入变化。鼠标滚轮暂不绑定，以滚动条和 Tab/Shift+Tab 使用。

测试：first.log 保留误用不存在测试文件名导致未收集的退出证据；改正命令后 corrected.log 为 64 通过、1 既有 Starlette/AnyIO 警告、3.16 秒。范围含新滚动算术/控件接线替身、桌面启动、撮合提示、历史GUI、独立GUI、Windows离线入口替身、声明向导及独立声明测试。不是原生 Windows 验收。

外部 /workspace/cont54-runs/windows-offline-scroll-20261106/journey.py 实际 Linux 调用：新中文空格目录内运行 manage offline check、desktop --check、offline example HTML。两次预检与首次报告退出0，重复目标退出2，原报告SHA256不变，未创建运行目录。journal输出为 journey.json，报告保留在“中文 空格验收”子目录，未打开报告。最终提交回归见 committed.log。

独立复核 /root/review_action_pit 通过：未发现生命周期或权限阻断；多屏/DPI/弹窗焦点与Windows原生待测。详细步骤在 docs/WINDOWS_RESEARCH_ACCEPTANCE.md。未推送，不覆盖原线程，不修改真实影子或实盘守卫。
