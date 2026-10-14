# CONT35 当前候选元数据独立复核

审查者 `/root/final_qa`；只读源码、根payload、历史及验证记录，没有启动测试/服务。整体验收仍等待冻结后单次完整后端。

根 `RELEASE.json` 是当前候选描述，不是不可改写历史账本。v0.17版本说明规定VERSION/RELEASE/CHANGELOG标记当前版本；README明确原交付元数据另存 `docs/releases/original-delivered-RELEASE.json`。实际包契约 `scripts/release_packages.py::_content` 要求VERSION、RELEASE.version和manifest.application_version相等。因此当前v0.35修复指针和源码摘要符合契约，没有理由保留过期根版本。原始副本与HEAD逐字节一致；CONT34六份历史2170通过2失败及定向2通过记录摘要全部匹配保存清单。CONT35六份2204通过1失败及清单修复重验记录也全部保留；浏览器409身份冲突日志及修复重验记录仍在，未改写成通过。

当前源码302文件摘要 `49e9bb059711683513e65adbc7d232bbe1e466c9c247f6fe687b69fcb7933bb6` 与冻结清单、canonical构建/前端/浏览器/包四份记录一致，check_record全通过；VERSION/RELEASE/README/Plan四个包内文件均保持冻结摘要。canonical ZIP193个payload全部与manifest和工作区相同，包SHA为 `6f73d83ec262b1c87cb3f34297903a8550d084340e5270fdc3657413da554f29`。trusted=false表示没有声称外部签名认证，内容一致不提升信任级别。

RELEASE指向CONT35的清单、当前说明、独立验收和最终单次后端路径；verification_status为SEE_FINAL_ACCEPTANCE_EVIDENCE，明确本身不声称验证通过。requirements计数明确为包冻结时验收前基线17/184/28/5；若最终证据通过，包外原需求审计可以只将E070从not_implemented调整为partial并形成17/185/27/5，不能把任何整条升级implemented。现有累积recovery/training/document/clock/library范围字段仍适用，保留不构成历史覆盖。

尚缺最终 `final-backend-after-fixture-fix` 实际退出、XML逐项结果、源码与metadata输入核验；前述历史与局部通过不能并集替代。Windows、真实接口、策略效果、前向观察不属于本轮工程PASS；实盘仍关闭。
