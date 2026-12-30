# Issue #18：修复 Spec 审查发现的运行、证据与升级边界

验证日期：2026-12-31。分支为 `issue/18-spec-fixes`。开工前基线为 `61463564bbd648846e1a16d4eb75d9bb811389c3`；首轮独立审查后按主会话指令把本地 `integration/desktop-1.8.0`（`cfbc012b5b8da4ccd0f8802321668851c262f3cf`，含 #17 合入）合入本分支（合入提交见 Git 历史），本文件的验收数字对应合并后的代码。业务主 seam 为 `DesktopApplication`，并通过真实 `main` CLI 入口与 `MonitorGUI` 按钮/对话框入口跨同一 seam 验证；外部采集、AI、HTTP/DNS、凭据均由确定性 Adapter 或外部传输边界替换，未调用真实采集站、付费 AI、短信、语音或邮件服务。

开工前工作树已有前任因订阅中断留下的 `test_gui_credentials.py` 未提交改动（`GuiRunSnapshotTest.test_unchecking_ai_before_single_run_disables_the_snapshot_and_makes_no_request`）。按要求完整保留该测试与全部原断言，仅在其按钮 `invoke()` 期间补齐 `messagebox` 模态框 patch（原测试在真实 Tk 下会被联系人提示框阻塞在到达断言之前），其余新测试不再 mock Module 方法或统计内部调用次数。

## 验收项逐项证据

| # | 验收项 | 实现与确定性证据 |
| --- | --- | --- |
| 1 | GUI 当前 AI 启用复选框与启动快照一致；取消启用后启动绝不创建 AI 请求，首次启用仍需 #9 明确确认 | 普通保存 `_save_config(ai_update=False)` 保持 `preserve_ai=True` 与 #17 的完整 `load_config()` 基线，不改动 AI 启用状态或任何未展示字段（避免主题/联系人等普通保存或 AI 面板未加载时静默关闭 AI）。仅在启动路径 `_crawl_once` / `_start_monitor` 调用 `_prepare_ai_for_run_start`：复选框未勾选时把已持久化的 AI 配置仅改 `enable=False` 经 `save_config(preserve_ai=False)` 保存（无需同意，保留端点/模型/筛选标准/确认摘要），随后普通保存与 `_capture_run_config` 均读到该状态；复选框勾选且持久化未启用时走 #9 `_save_config(ai_update=True)` 真实披露确认，取消则恢复复选框为 `False` 且不启动本轮运行，确认后才进入普通保存与快照。与 #17 协调点：`_capture_run_config` 仍以 `load_config()` 全量配置为基线，由于启动前已把复选框开关写入 Module，快照 AI 开关与复选框一致且不丢任何非 AI 字段。证据：`GuiRunSnapshotTest` 覆盖取消勾选后单次检索（快照/持久化禁用、零 AI 请求、关键词入库 1 条）、取消勾选后真实持续监控（进入轮间 `monitoring`、零 AI 请求、历史 1 条，点停止按钮回 `idle`）、首次勾选经**真实披露对话框**点击“取消”（对话框文本含端点/完整标题/正文前 800 字符/标准/费用，取消后 `ai_status_var` 提示、零请求零历史、复选框回退）与点击“确认并启用 AI”（真实采集后 `ai.requests` 1 条且端点精确、历史 1 条、配置启用）、以及未勾选复选框时普通 `_save_config()` 仍保留已启用 AI。 |
| 2 | CLI 持续监控通过 DesktopApplication 生命周期 Interface，停止可中断等待及后续处理 | `main.py` 移除 `Scheduler` 导入与构造，默认持续监控调用 `app.start_monitoring(...)` 并以 `finished.wait(0.1)` 短等待（Windows Ctrl+C 可中断）和 `app.stop()` 停止；透传 `schedule.interval_minutes` / `schedule.run_immediately` 到 Module。`start_monitoring` 在线程启动前校验间隔并计算 `interval_seconds`，支持 `run_immediately=False` 的可停止初始等待；每轮后若 `stop_event` 已置位立即退出循环。退出码在用户已停止（`stopped=True`）时不因运行收尾异常误报失败。证据：`DesktopCliContinuousMonitoringTest` 两条用例通过真实 `main([], application=app)` 线程断言轮间保持 `monitoring`、`app.stop()` 后 CLI 线程退出且回到 `idle`、`crawler.calls` 不再增长；以及活动爬取在 `stop()` 后通过 `stop_event` 被中断并退出。`test_scheduler_does_not_start_with_empty_sources` 保留全部返回码/stdout/stderr 断言，并以 `crawler.calls == 0`、`lifecycle_status() == "idle"` 的外部行为替代原先对内部 `main.Scheduler` 的 mock 断言。 |
| 3 | 恢复备份会使与恢复配置不匹配的旧渠道证据失效，不把其他配置/目标的证据展示为已验证 | `DesktopApplication.restore_backup` 在 `_state_lock` 内通过上下文管理器 `_channel_evidence_retired_during` 把现有证据文件原子移入同目录隔离临时名，再执行 `restore_backup_archive`：成功时活证据路径不存在（删除隔离文件，界面与 CLI 均显示未验证）；任何失败/回滚时把隔离文件 `os.replace` 放回活路径（恢复原匹配证据）；若证据文件被占用导致最初移出失败，则在改动配置/数据库**之前**以含“证据”的 `BackupError` 中止恢复，绝不出现“数据已替换却报恢复失败且旧证据仍显示已验证”。旧数据受控迁移（含回执发布）也在同一上下文内执行，回执失败回滚会一并恢复原证据（与 #17 的 `BackupRecoveryError`、sidecar 撤回诊断合并保留）。证据：`test_restore_invalidates_stale_channel_evidence_only_after_successful_restore`（恢复前 `verified` → 损坏包恢复抛错后仍 `verified` → 恢复配置 B 后 Interface、CLI `--notification-channels` 与重启后均 `unverified`/`not_run`）、`test_restore_aborts_before_replacing_data_when_evidence_file_is_locked`（模拟 Windows 文件占用下 `os.replace`/`unlink` 抛 `PermissionError`，断言抛 `BackupError` 且原配置字节与证据 `verified` 均不变）、`test_legacy_migration_failure_preserves_existing_channel_evidence`（回执发布失败回滚后证据字节完整保留、目标已撤回）、以及真实 Tk 窗口测试 `test_restored_other_target_config_is_not_shown_as_verified_channel`（恢复前显示“邮件：已验证”，恢复后只显示“邮件：未验证”）。 |
| 4 | 停止可中断生产阿里云语音内部退避及后续请求，保持账本真实 | `AliyunVoiceNotifier.call_with_evidence` 用局部 `request_sent` 跟踪是否已调用 `requests.get`；循环顶部、`requests.get` 前与 DNS/连接退避（`stop_event.wait`）检查停止，返回 `{"status": "failed", "stopped": True, "sent": request_sent}`。`VoiceNotifier.call_with_evidence` 提供结构化结果，`call` 保持布尔兼容包装。`NotificationService._send` 对生产语音走 `call_with_evidence`；`_outcome` 对停止结果保留 `stopped`、`request_sent` 并把原因写为“已停止，呼叫未获提供方受理”（状态仍为 `failed`，不伪造已提交/已送达）。`send_pending` 在停止发生于任何第三方请求发出之前（`stopped and not request_sent`）时**不写 `record_delivery_state`、不计 `attempted`** 直接返回；若已发出过请求且真实失败，则如实记 `failed` 后立即停止后续目标/批次，不执行 `mark_notified`。证据：`test_stop_interrupts_production_voice_backoff_and_keeps_ledger_truthful`（生产 `NotificationService`/`VoiceNotifier`/`AliyunVoiceNotifier`，仅 patch 全局 `requests.get` 与标准库 `socket.gethostbyname`，首次连接失败后退避中被 Module `stop()` 在 1.5s 内停止，HTTP 总数为 1、只打目标一、账本 `{failed:1, submitted:0, delivered:0}` 且 `failure_reason` 含“停止”；随后正常轮次两目标均只记 `submitted`）与 `test_stop_before_any_voice_request_records_no_phantom_delivery_failure`（在 `socket.gethostbyname` 内触发 `stop_event`，断言 `requests.get` 零调用、账本 `entries == []` 三态全 0、公告仍为 `pending`/“待通知”）。 |
| 5 | 只有普通配置或只有数据库的安装也可创建/验证升级备份并安全恢复；覆盖缺任一文件的测试 | `prepare_upgrade` 经 `allow_partial=True` 只归档实际存在且有普通设置的成员（配置剥离秘密后为空或仅含秘密键时省略 `config.json` 退化为仅数据库备份；非空普通设置仍经 `_ordinary_config` 全部严格秘密检查）；清单 `files` 与 ZIP 成员严格相等，格式版本不变；`verify_backup` 支持完整或部分归档并校验 SHA-256、SQLite 完整性与秘密。`restore_backup_archive` 只替换并回滚保护备份内成员，未包含的现有配置/数据库不改动，恢复消息、GUI 确认框、GUI 日志（改记 `result["message"]`）与未确认提示（“备份中包含的普通配置或数据库”）均如实反映范围。手工 `create_backup` 保持完整配置+数据库契约及 `test_missing_or_empty_configuration_cannot_be_published_as_valid_backup` 原断言。`paths.completed_legacy_migration` 调用 `data_protection.archived_backup_members` 与共享成员常量核对目标文件，不再重复硬编码成员格式。证据：`InstallerUpgradeTest` 覆盖仅配置（创建/验证/回执/CLI 验证/CLI 恢复、保留恢复前新建的现有数据库）、仅数据库（CLI 创建/验证、确认前提示含“备份中包含”、恢复数据库且不伪造/覆盖配置）、纯秘密配置退化为仅数据库备份、仅配置/仅数据库旧数据受控迁移后重启识别为 `installed` 且数据可读、以及手工完整备份缺配置仍拒绝。 |
| 6 | 红绿回归通过公共 Interface/真实入口，不削弱现有断言；桌面全套及云端检查 | 新测试跨 `DesktopApplication`、真实 `main()` 与真实 Tk 窗口/披露对话框执行；除按要求逐字保留的前任用例外，不 mock Module 启动方法、不统计内部调用次数；唯一调整的既有测试 `test_scheduler_does_not_start_with_empty_sources` 保留全部状态与输出断言并以更强外部行为替代内部 mock。合并 #17 后本地 Linux Xvfb 桌面全套 291 条通过（`-W error::ResourceWarning` 亦 291 条通过）。合并提交后运行 `windows_gui_smoke` 与 `windows_lifecycle_smoke` 100%/150% `--functional-only` 均 `passed`（`windows_acceptance: not_run_functional_only`，GUI smoke `actions[0].version.commit` 与快照 HEAD 一致；随审查快照提供 4 份 JSON 与运行前后 HEAD/干净工作树 provenance 记录），**不构成 Windows 原生缩放/黑盒验收**。Workbench 本地锁定依赖 215 条测试 OK、`node --check` 与 `build_release.py` 通过（#17 与本票均未改动 Workbench 文件）。**按指令不推送、不合并到集成分支、不关闭票据**，GitHub Actions Windows UI / portable / installer / Workbench 云端检查在本分支 HEAD 上均为 **not_run（未运行）**。 |

## 首轮独立审查与修复闭环

首轮快照 `/tmp/opencode/review/issue-18-c930f12-6146356`（基准 `61463564...`，HEAD `c930f12...`）由两个全新独立 `reviewer`（`opencode-go/minimax-m4#max`，MiniMax M4，与实现模型 `kimi-k3.2-flash` 不同模型 ID）分别完成 Standards 与 Spec 审查：

- Standards 会话 `ses_d384b8791ffevmFliw1JgnIhlr`：11 项（硬性 3：S-1..S-3；判断性 8：S-4..S-11）。
- Spec 会话 `ses_d384b878fffekXWHnEEIlmSLbq`：9 项（中 3：F1..F3；低 6：F4..F9）。

处理摘要：

- F1/S-8：普通保存恢复原 `preserve_ai=True`，AI 开关持久化收敛到 `_prepare_ai_for_run_start`（启动路径专属）。
- F2/S-10：结构化 `stopped`/`sent` 贯通到 `_outcome` 与 `send_pending`，未发请求不写失败账本，已发请求失败原因写明“已停止”。
- F3：在最终提交完成后重跑全部 4 组 smoke（100/150 GUI 与 lifecycle），提供带对应 commit/时间/provenance 的 JSON 证据并如实标为 `not_run_functional_only`。
- F4/S-6/F5：证据退休改为 `_channel_evidence_retired_during` 隔离搬移上下文，恢复前锁定失败即中止，失败/回滚原样放回，覆盖普通恢复与迁移回执路径。
- F6：剥离秘密后为空/仅秘密键的配置在 `allow_partial=True` 时退化为仅数据库备份，普通非空设置仍全量秘密校验。
- F7：未确认恢复提示改为中性“备份中包含的普通配置或数据库”。
- F9：用户已停止时 CLI 不因收尾 `MONITOR_RUNTIME_ERROR` 返回非零。
- S-1/S-4：删除 `main.py` 的 `Scheduler` 死导入及测试中的内部 mock/调用次数断言。
- S-2：语音测试只 patch 外部网络传输（全局 `requests.get`、标准库 `socket.gethostbyname`），删除私有 `_pre_resolve_dns` patch 与失效 `time.sleep` patch；明确记录这与 AC4“生产内部退避”的关系——生产 `NotificationService`/`VoiceNotifier`/`AliyunVoiceNotifier` 全部真实运行，只替换外部网络出口。
- S-3/F8：本票新 GUI 用例改为真实披露对话框按钮点击与真实运行/真实 `ai.requests`/历史/状态断言；监控用例真实运行并通过 `stop_btn` 停止；S-3 提到的跨测试导入测试辅助函数沿用仓库既有惯例（与 `StaticCrawler`、`IsolatedCredentialStore` 等跨测试文件导入一致）。
- S-5：`data_protection` 提供 `archived_backup_members` 与成员常量，`paths` 复用。
- S-7：删除 `application._create_backup` 中重复的 `allow_partial` 空配置转换，统一由 `data_protection` 处理。
- S-9：`_monitoring_loop` 去掉无用 `interval_seconds=None` 默认与重复换算。
- S-11：GUI 恢复日志改记 Module `result["message"]`。

## 首轮红绿与回归记录

关键日志保存在 `/tmp/opencode/issue-18/`：

1. 首轮红：`red-ac1-preserved.log`（`snapshots[0]["ai"]["enable"]` 仍为 True）、`red-ac1b.log`（首次勾选直接启动无披露且沿用旧关闭）、`red-ac2.log`（CLI 绕过 Module 生命周期）、`red-ac3.log`（恢复后仍显示已验证）、`red-ac4.log`（退避中停止未在 1.5s 生效）、`red-ac5.log`（仅配置/仅数据库升级备份报错）。
2. 审查修复轮红：`red-review-round1.log`（普通保存误关 AI、停止先于请求记假失败、证据锁定报原始异常且已改配置、迁移回滚丢证据、纯秘密配置阻断升级、`failure_reason` 不含停止、确认提示文案不符等 5 failures + 2 errors）。
3. 审查修复轮绿与合并回归：`green-review-round1` 项、`desktop-final.log`（合并后 291 条 OK）、`desktop-rw-final.log`（`-W error::ResourceWarning` 291 条 OK），4 组最终 smoke JSON 在最终提交后生成并纳入审查快照 `inputs/test-evidence/`。

## 边界说明

- 版本号重复（S4）归 #15；#17 项已通过合入 `integration/desktop-1.8.0` 纳入本分支（本票不再重复修改 #17 独有代码）。
- 手动 `create_backup` 仍是完整配置+数据库备份；只有 `prepare_upgrade` 升级安全备份允许部分成员。
