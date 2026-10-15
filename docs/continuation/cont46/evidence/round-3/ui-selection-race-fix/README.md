# 当前计划身份及操作就绪修正

读取第三次真实浏览器api.log确认：先A开发409，创建B后实际开发POST指向B，而harness等待A响应。HTTP响应不能作为React创建写入完成或选择详情已更新的证据。

产品修正：当前选中身份显式显示；列表按钮aria-pressed；旧id详情不再展示为当前d；开发执行在busy、未知写入、detail loading/error、detail.id与selected不一致时禁用，并在handler复核。DOM提供当前selected、实际detail-id、ready状态，用户旅程可等待真实状态而非延时。

新增测试按“B创建中→B响应而仍旧A详情→B就绪→切A但仍旧B详情→刷新中→读取失败→写入未知→A就绪”验证操作状态及渲染，不启动服务。

实际命令：cwd /workspace/Codex-AG，`npm --prefix apps/web run build > /tmp/cont46-ui-build-9.log 2>&1 && npm --prefix apps/web test > /tmp/cont46-ui-test-4.log 2>&1`，工具退出0，build PASS、33 tests PASS。原三次浏览器失败证据不覆盖；修复后真实浏览器尚待root统一执行。
