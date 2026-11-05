# 离线行情样本与许可文件绑定

基于24a3f598892bf15d79e2f06de82616e0d8ca82c4；分支continuation/offline-sample-inspection-20261105。待确认84314530冻结。

现有人工原件上传/标准化支持许可文字，但没有独立许可证据文件绑定。复用实际normalizer、DailyBar、canonical_rows与ReferenceImport/bind_rows，新增本地命令，不再实现行情校验规则或扩大原预检准入。用户说明见docs/OFFLINE_SAMPLE_CHECK.md，直接可运行例子见examples/offline-market-sample。

输入样本、reference、许可证据、声明都绑定SHA256。UNKNOWN/声明过期/超范围/缺证据/摘要损坏拒绝；声明和证据文件存在不认证合法授权，所有结果license_authorized=false、真实观察BLOCKED、真实日0。声明时间只控制本地检查用途声明有效区间；local_received_at由检查器实际生成，不能倒签，不替代应用或供应商接收回执。

实际命令检查6行3只证券：手×100为股，千元×1000为元，日历和历史状态一致；只创建指定新报告，拒绝覆写。原始样本/许可正文不输出。API/worker/观察/数据库均未启动或创建；原真实输入守卫无改动。

负例覆盖无权限声明、过期、错用途、空许可文件、三类坏摘要、单位缺失、闭市/缺日历/开市缺数、重复行情、未来available_at、缺字段、CSV与JSON契约；独立审查另核倒签、非合成手工声明、未来参考信息、重复JSON和CLI零副作用。

首次示例复制使用错误pytest临时目录名，实际CLI返回FileNotFoundError未生成报告；纠正路径后运行通过，失败输出保留。未运行真实供应商样本、Windows或浏览器，不暗示已取得真实许可。
