# 候选2双根运行现场保全独审

cleanup_review；2026-10-16；只读静态审查，未运行归档、测试、服务或删除。初审脚本身份 `80a9407d288810c200c783ca29d5a4abfb191f0f06a38c5c3ad59052a6aba1fb`。

已核对：两个固定源为 `/tmp/c50-candidate2-secondary/candidate-2-backend` 和 `/workspace/c50-candidate2-final/candidate-2-backend`，分别绑定协调收据secondary_temp/temp；458文件候选2源码及freeze字节SHA固定。只接受有finished_at及整数exit_code的PASS/FAIL终态，失败保全不冒充测试通过。默认PLAN，显式quiescent ack与同c48锁，源/暂存/持久路径隔离且拒绝已存在输出；未见删除动作。

逐项完整清单、原件重复hash、全tar流成员集合/内容/mode/uid/gid/mtime/硬链接组/符号链接文本核验完整。secondary恰8个样本；primary不足8个普通文件时要求全部且受单文件/总量限制，零普通文件仅声明全流核验。样本真实恢复并核内容及元数据，不打开数据库或重启服务。复制后hash/metadata和源不变性复核；持久PASS槽最后落盘。

预算分额算术正确：secondary224MiB=压缩159MiB+辅助64MiB+目录1MiB，primary32MiB=压缩15MiB+辅助16MiB+目录1MiB，总256MiB每挂载，reserve512MiB不变。初审待修三项：

1. finally只有逻辑st_size和workspace reserve，须以实际allocated（含目录、inode去重）核每成员及双成员合计256MiB，并检查最终tmp reserve。预先rounded allocation加目录余量不能替代实际终态核算。
2. other_complete仅检查状态，应绑定另一成员精确source/member、同freeze/run SHA、固定份额，并重新验证持久archive/manifest hash；不能把不匹配收据当预算已消费的有效成员。
3. 两根整体完成须显式记录配对核验，仍不得把全文件/样本保全称作SQLite/WAL恢复或完整应用重启。

已通知作者补强，当前版本暂不建议执行。全部备份仍是单环境副本，不具异地备份保障。

## 修订后终审

已只读核对最终脚本 SHA256 **`8d8a3af8050d9823c3097fb71bd4ae8fd32b3a1d64ec669c7d9cdf09a8d60244`**。上述三项阻塞闭合，允许root在后端终态、全部写入停止、同锁与原预算门全部满足后执行固定两成员；本次没有执行任何保全命令。

allocated_bytes以lstat/st_blocks计所有文件和目录、按dev/ino去重；allocation_guard在起始及终态核224/32MiB成员份额、双根每挂载合计256MiB和两个512MiB reserve。终态收据槽已预分配，最终写回不扩展文件。

verify_peer要求另一成员暂存/持久64KiB收据逐字节相同，精确member/source/目录及固定预算、同helper与run/freeze/source身份、完整流与源复核标志，重新hash两端archive/manifest并核实际分配。partial或身份不符阻塞而不删除。第二成员终态必须再次得到同一peer证据，才写VERIFIED_TWO_ROOT_FILE_EVIDENCE；第一成员明确INCOMPLETE_TWO_ROOT_SET。若源漂移，可保存失败证据但source_identity_unchanged为false，test_pass_claim固定false，避免把保全成功等同测试通过。

计划文档仍列初审脚本SHA；执行应使用本终审固定SHA，文档需由root或作者更新或明确标为初审历史。该文档同步不影响冻结产品源码。仍未验证完整运行重启、SQLite/WAL联合恢复或异地第二副本。
