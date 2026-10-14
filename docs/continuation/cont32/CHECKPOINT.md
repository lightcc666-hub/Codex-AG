# CONT32 文献页段检查点与受控继续

状态：2026-10-14恢复后，冻结版本后端1979项、前端10项、构建及29个浏览器脚本通过。发布包与远端证据登记见下文。保留暂停前1978通过/1失败及独立修复记录。

基线：同一恢复工作区，远端main与versions/v0.31.0-rc.1均为cdb99c047b0e304aeffbeb3b52059e719aa2905e。创建versions/v0.32.0-rc.1继续，未删除旧工作区或宣称恢复旧不可读文件。14:18连接警报后14:19实际终端读写成功，证据planning/connection-check.json。

E052切片：固定原文/任务/版本/处理器的不可变catalog检查点；API持租约写入，真实worker经HTTP逐页/段存储；旧worker、取消、过期租约、错序、异值重写、损坏均拒绝。owner显式恢复同一失败/取消任务，历史尝试最多3次，预算和STOP不重置。翻译调用前持久化意图，已返回结果可离线续发布，意图无结果不重发。

三条真实agent线采用互斥文件所有权：cost_settlement负责catalog；publication_recovery负责执行器及真实worker测试；independent_qa预登记并独立审核；root负责集成、权限、UI、迁移与发布。任务契约planning/tasks.json。

独立发现文本缓存锚点/公式标记/质量字段漏校验，已修；最后补布尔整数类型拒绝与运行中schema完整性验证。保留所有失败日志。测试夹具迁库、异常类别及先发生schema失败的修正均单列，不删失败证据；不以修改预期放过产品缺陷。

## 四轮实际证据

1. 最小解析链：evidence/round-1/checkpoint-core.json，35项通过；为开发期代码证据。
2. 领域、权限及真实worker恢复：evidence/round-2/checkpoint-contract-corrected.json，77项通过。预先误指未生成文件、迁库夹具及异常类别错误均保留原日志。
3. 完整后端：evidence/round-3/resumed-final-backend.json/xml，1979 passed，745.46秒，退出0；独立34项包含其中。旧final-backend.json的1978通过/1失败保留，失败为既有发布清单遗漏新脚本，独立核对后修复，未放宽清理或脱敏断言。
4. 发布候选：evidence/round-4/resumed-frontend.json 10项；resumed-build.json构建通过（仍有既有大bundle提示）；resumed-browser.json 29脚本/122记录流程，288.516秒退出0。真实本地API/worker/Chromium，合成研究输入，无页面错误。生命周期正常停止、进程记录清理、端口关闭，令牌脱敏。

最终四份记录check_record均PASS，277文件源码摘要`aa0a2c991c35dee7e2c985853b808069ddfaa60efdda3d754259661da3dd3fc9`。独立结论见review/acceptance.md及final-evidence-verification.json。实际操作见RUNBOOK.md。下一切片的缺口、接口和四轮黄金场景见NEXT-SLICE.md，尚未实现，不计为完成。

234条仍17 implemented/184 partial/28 not_implemented/5 blocked；E052仍partial，真实网关重连对账、Windows、时钟/关键索引全部故障组合尚未齐。无真实行情/券商/模型调用，无策略效果或前向观察新增证据，实盘关闭。

## 发布包

工程包 `/workspace/Codex-AG-artifacts/0.32.0-rc.1-engineering-catalog1.zip` 已构建并独立重读检查，SHA256 `153e321deb8724bbe336c166766c2171e96365347c83e379e477e214f3b4e861`，1,137,401字节。注册catalog 0→1迁移，其他库限定user_version0。仅工程包检查；trusted=false，未加入批准目录、未在用户安装目录部署，不声称所有schema基线均可升级。完整信息evidence/round-4/package-inspection.json。

## 私有远端核验

工程提交 `16b3c570e657a12c9103294ae30ba2cc2536cd45` 已原子同步main及versions/v0.32.0-rc.1。独立ls-remote读取两ref一致，再fetch并逐一读回277源码SHA以及VERSION、RELEASE.json、独立验收记录，全部一致；证据evidence/remote-readback.json。追加本段仅文档，不改变已测试源码。
