# Issue #18：修复 Spec 审查发现的运行、证据与升级边界

验证日期：2026-12-31。分支为 `issue/18-spec-fixes`。开工前基线为 `61463564bbd648846e1a16d4eb75d9bb811389c3`；首轮独立审查后按主会话指令把本地 `integration/desktop-1.8.0`（`cfbc012b5b8da4ccd0f8802321668851c262f3cf`，含 #17 合入）合入本分支（合入提交见 Git 历史），本文件的验收数字对应合并后的代码。业务主 seam 为 `DesktopApplication`，并通过真实 `main` CLI 入口与 `MonitorGUI` 按钮/对话框入口跨同一 seam 验证；外部采集、AI、HTTP/DNS、凭据均由确定性 Adapter 或外部传输边界替换，未调用真实采集站、付费 AI、短信、语音或邮件服务。

开工前工作树已有前任因订阅中断留下的 `test_gui_credentials.py` 未提交改动（`GuiRunSnapshotTest.test_unchecking_ai_before_single_run_disables_the_snapshot_and_makes_no_request`）。按要求完整保留该测试与全部原断言，仅在其按钮 `invoke()` 期间补齐 `messagebox` 模态框 patch（原测试在真实 Tk 下会被联系人提示框阻塞在到达断言之前），其余新测试不再 mock Module 方法或统计内部调用次数。

## 验收项逐项证据

| # | 验收项 | 实现与确定性证据 |
| --- | --- | --- |
| 1 | GUI 当前 AI 启用复选框与启动快照一致；取消启用后启动绝不创建 AI 请求，首次启用仍需 #9 明确确认 | 普通保存 `_save_config(ai_update=False)` 保持 `preserve_ai=True` 与 #17 的完整 `load_config()` 基线，不改动 AI 启用状态或任何未展示字段（避免主题/联系人等普通保存或 AI 面板未加载时静默关闭 AI）。仅在启动路径 `_crawl_once` / `_start_monitor` 调用 `_prepare_ai_for_run_start`：复选框未勾选时把已持久化的 AI 配置仅改 `enable=False` 经 `save_config(preserve_ai=False)` 保存（无需同意，保留端点/模型/筛选标准/确认摘要），随后普通保存与 `_capture_run_config` 均读到该状态；复选框勾选且持久化未启用时走 #9 `_save_config(ai_update=True)` 真实披露确认，取消则恢复复选框为 `False` 且不启动本轮运行，确认后才进入普通保存与快照。与 #17 协调点：`_capture_run_config` 仍以 `load_config()` 全量配置为基线，由于启动前已把复选框开关写入 Module，快照 AI 开关与复选框一致且不丢任何非 AI 字段。证据：`GuiRunSnapshotTest` 覆盖取消勾选后单次检索（快照/持久化禁用、零 AI 请求、关键词入库 1 条）、取消勾选后真实持续监控（进入轮间 `monitoring`、零 AI 请求、历史 1 条，点停止按钮回 `idle`）、首次勾选经**真实披露对话框**点击“取消”（对话框文本含端点/完整标题/正文前 800 字符/标准/费用，取消后 `ai_status_var` 提示、零请求零历史、复选框回退）与点击“确认并启用 AI”（真实采集后 `ai.requests` 1 条且端点精确、历史 1 条、配置启用）、以及未勾选复选框时普通 `_save_config()` 仍保留已启用 AI。 |
| 2 | CLI 持续监控通过 DesktopApplication 生命周期 Interface，停止可中断等待及后续处理 | `main.py` 移除 `Scheduler` 导入与构造，默认持续监控调用 `app.start_monitoring(...)` 并以 `finished.wait(0.1)` 短等待（Windows Ctrl+C 可中断）和 `app.stop()` 停止；透传 `schedule.interval_minutes` / `schedule.run_immediately` 到 Module。`start_monitoring` 在线程启动前校验间隔并计算 `interval_seconds`，支持 `run_immediately=False` 的可停止初始等待；每轮后若 `stop_event` 已置位立即退出循环。退出码在用户已停止（`stopped=True`）时不因运行收尾异常误报失败。证据：`DesktopCliContinuousMonitoringTest` 两条用例通过真实 `main([], application=app)` 线程断言轮间保持 `monitoring`、`app.stop()` 后 CLI 线程退出且回到 `idle`、`crawler.calls` 不再增长；以及活动爬取在 `stop()` 后通过 `stop_event` 被中断并退出。`test_scheduler_does_not_start_with_empty_sources` 保留全部返回码/stdout/stderr 断言，并以 `crawler.calls == 0`、`lifecycle_status() == "idle"` 的外部行为替代原先对内部 `main.Scheduler` 的 mock 断言。 |
| 3 | 恢复备份会使与恢复配置不匹配的旧渠道证据失效，不把其他配置/目标的证据展示为已验证 | `DesktopApplication.restore_backup` 在 `_state_lock` 内先拒绝与进行中的渠道验证并发（`self._active_channel_tests > 0` 时抛出“请先等待渠道验证结束，再恢复备份”），再经 `_channel_evidence_retired_during` 把旧证据原子移入同目录隔离临时名并递增 `_evidence_epoch`：成功时活证据路径不存在；完整预检失败或完整回滚时把隔离文件放回（原匹配证据保留）；**回滚/撤回不完整（`BackupRecoveryError`）时不放回旧证据**并清理隔离文件，避免把旧证据贴到已部分替换的数据上；最初移出失败（文件被占用）则在改动配置/数据库之前抛含“证据”的 `BackupError` 中止。`test_notification` 在 `begin_verification` 时记录 `_evidence_epoch` 并在 `record_evidence` 前校验代次（期间若发生配置变更或恢复退休则拒绝写证据，返回 `evidence_error` 且 `release_state=unverified`），`finally` 释放计数；`save_config` 通知配置变更也在 `_state_lock` 内递增代次并删旧证据，彻底封堵“验证在途、恢复完成后写回旧证据”竞态。迁移路径（含回执发布）共用同一上下文，完整撤回失败恢复证据、撤回不完整不放回（与 #17 `withdrawal_failed_paths`/`BackupRecoveryError` 合并保留）。正常路径断言无 `.notification-evidence-*.retire` 残留；隔离放回失败时保留原证据字节并在 `BackupError` 中给出保留路径。证据：`test_restore_invalidates_stale_channel_evidence_only_after_successful_restore`、`test_restore_aborts_before_replacing_data_when_evidence_file_is_locked`、`test_restore_refuses_while_channel_verification_is_in_flight`（在途验证阻塞时恢复被拒且原配置不变，验证结束后恢复成功即 `unverified` 且无 `.retire` 残留）、`test_incomplete_restore_rollback_does_not_restore_mismatched_evidence`（模拟配置已换成 B 但回滚失败，断言旧证据未放回且显示 `unverified`）、`test_legacy_migration_failure_preserves_existing_channel_evidence`、`test_incomplete_migration_withdrawal_does_not_restore_stale_evidence`，以及真实 Tk 窗口 `test_restored_other_target_config_is_not_shown_as_verified_channel`。 |
| 4 | 停止可中断生产阿里云语音内部退避及后续请求，保持账本真实 | `AliyunVoiceNotifier.call_with_evidence` 用局部 `request_sent` 跟踪是否已调用 `requests.get`；循环顶部、`requests.get` 前与 DNS/连接退避（`stop_event.wait`）检查停止，返回 `{"status": "failed", "stopped": True, "sent": request_sent}`。`VoiceNotifier.call_with_evidence` 提供结构化结果，`call` 保持布尔兼容包装。`NotificationService._send` 对生产语音走 `call_with_evidence`；`_outcome` 对停止结果保留 `stopped`、`request_sent` 并把原因写为“已停止，呼叫未获提供方受理”（状态仍为 `failed`，不伪造已提交/已送达）。`send_pending` 在停止发生于任何第三方请求发出之前（`stopped and not request_sent`）时**不写 `record_delivery_state`、不计 `attempted`** 直接返回；所有 `call_with_evidence` 失败返回（含第 5 次最后尝试、DNS 耗尽、非 OK 响应与异常分支）均携带 `sent`（停止时携带 `stopped`），非停止的 DNS 耗尽（未发出请求但渠道确未调用成功）记 `failed` 且 `failure_reason` 明确写“未发出请求（DNS 解析失败，未创建语音呼叫）”而非“渠道返回失败”；已发出过请求且失败则如实记 `failed` 后立即停止后续目标/批次，不执行 `mark_notified`。证据：`test_stop_interrupts_production_voice_backoff_and_keeps_ledger_truthful`（生产 `NotificationService`/`VoiceNotifier`/`AliyunVoiceNotifier`，仅 patch 全局 `requests.get` 与标准库 `socket.gethostbyname`，首次连接失败后退避中被 Module `stop()` 在 1.5s 内停止，HTTP 总数为 1、只打目标一、账本 `{failed:1, submitted:0, delivered:0}` 且 `failure_reason` 含“停止”；随后正常轮次两目标均只记 `submitted`）与 `test_stop_before_any_voice_request_records_no_phantom_delivery_failure`（在 `socket.gethostbyname` 内触发 `stop_event`，断言 `requests.get` 零调用、账本 `entries == []` 三态全 0、公告仍为 `pending`/“待通知”）、`test_voice_last_attempt_stop_and_dns_exhaustion_record_ledger_truthfully`（第 5 次 DNS 中停止零账本行；非停止 DNS 耗尽两个目标各记 `failed` 且原因含“未发出请求”）。语音测试均以 `try/finally` 恢复 `socket.getdefaulttimeout()`，避免 `_pre_resolve_dns` 的 `setdefaulttimeout` 影响同进程其他用例。 |
| 5 | 只有普通配置或只有数据库的安装也可创建/验证升级备份并安全恢复；覆盖缺任一文件的测试 | `prepare_upgrade` 经 `allow_partial=True` 只归档实际存在且有普通设置的成员（配置剥离秘密后为空或仅含秘密键时省略 `config.json` 退化为仅数据库备份；非空普通设置仍经 `_ordinary_config` 全部严格秘密检查）；清单 `files` 与 ZIP 成员严格相等，格式版本不变；`verify_backup` 支持完整或部分归档并校验 SHA-256、SQLite 完整性与秘密。`restore_backup_archive` 只替换并回滚保护备份内成员，未包含的现有配置/数据库不改动，恢复消息、GUI 确认框、GUI 日志（改记 `result["message"]`）与未确认提示（“备份中包含的普通配置或数据库”）均如实反映范围。手工 `create_backup` 保持完整配置+数据库契约及 `test_missing_or_empty_configuration_cannot_be_published_as_valid_backup` 原断言。`paths.completed_legacy_migration` 调用 `data_protection.archived_backup_members` 与共享成员常量核对目标文件，不再重复硬编码成员格式。证据：`InstallerUpgradeTest` 覆盖仅配置（创建/验证/回执/CLI 验证/CLI 恢复、保留恢复前新建的现有数据库）、仅数据库（CLI 创建/验证、确认前提示含“备份中包含”、恢复数据库且不伪造/覆盖配置）、纯秘密配置退化为仅数据库备份、仅配置/仅数据库旧数据受控迁移后重启识别为 `installed` 且数据可读、以及手工完整备份缺配置仍拒绝。 |
| 6 | 红绿回归通过公共 Interface/真实入口，不削弱现有断言；桌面全套及云端检查 | 新测试跨 `DesktopApplication`、真实 `main()` 与真实 Tk 窗口/对话框执行（普通保存保留测试也改为真实联系人开关 `TCheckbutton.invoke()`，不调用私有 `_save_config`）；除按要求保留的前任用例快照包装外，不 mock Module 启动方法、不统计内部调用次数；唯一调整的既有测试 `test_scheduler_does_not_start_with_empty_sources` 保留全部状态与输出断言并以更强外部行为替代内部 mock（经两轮 Standards/Spec 审查确认不削弱）。CLI 持续监控轮内出现 `source_error`（非停止）时返回 2（与 `--crawl-once` 配置错误一致），未启动成功时不在 `finally` 空等 10 秒。本地 Linux Xvfb 桌面全套 297 条通过（`-W error::ResourceWarning` 亦 297 条通过）。最终提交完成后在干净工作树运行 `windows_gui_smoke` 与 `windows_lifecycle_smoke` 100%/150% `--functional-only` 均 `passed`（`windows_acceptance: not_run_functional_only`，GUI smoke `actions[0].version.commit` 与快照 HEAD 一致；4 份 JSON 与运行前后 HEAD/空工作树 provenance 保存在审查快照 `inputs/test-evidence/`），**不构成 Windows 原生缩放/黑盒验收**。Workbench 本地锁定依赖 215 条测试 OK、`node --check` 与 `build_release.py` 通过（#17 与本票均未改动 Workbench 文件）。**按指令不推送、不合并到集成分支、不关闭票据**，GitHub Actions Windows UI / portable / installer / Workbench 云端检查在本分支 HEAD 上均为 **not_run（未运行）**。 |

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

## 第二轮独立审查与修复闭环

在 HEAD `56e9c47`（基准 `cfbc012`）快照 `/tmp/opencode/review/issue-18-56e9c47-on-cfbc012` 上，两个全新独立 `reviewer`（`opencode-go/minimax-m4#max`，MiniMax-M4）完成第二轮复审：

- Standards 会话 `ses_d381fa122ffegVvL1Tu0tWKI8v`：11 项（硬 1：R2-H1；判断性 10：R2-J1..R2-J10）；首轮 S-1/S-2/S-5/S-9/S-10/S-11 判已解决，确认 `test_scheduler_does_not_start_with_empty_sources` 改动不削弱断言。
- Spec 会话 `ses_d381fa120ffeo6bjEt3o45heEV`：7 项（中 2：R2-1/R2-2；低 5：R2-3..R2-6）；首轮 F1..F9 全部判已解决，确认本地证据与文档一致、云端 `not_run` 记录准确。

处理摘要（全部先红后绿或明确为安全覆盖）：

- R2-H1：普通保存守卫测试改为真实联系人 `TCheckbutton.invoke()` 并断言联系人已写入 + AI 未变，不再调用私有 `_save_config`。
- R2-1：`_active_channel_tests` 互斥（在途验证时恢复拒绝）+ `_evidence_epoch` 代次校验（配置变更/恢复退休后拒绝写回旧证据）。
- R2-2 / R2-J7：`BackupRecoveryError`（普通恢复回滚不完整、迁移撤回不完整统一类型）不放回旧证据并清理隔离文件，两分支各有红绿测试。
- R2-3：预检失败清理也加保护；正常路径断言无 `.retire` 残留；放回失败时保留原证据字节并在 `BackupError` 中明确给出保留路径（不静默丢证据、不把已提交恢复误报为失败）。
- R2-4：语音所有 `failed` 返回统一带 `sent`，最后尝试 `else` 分支补停止检查；非停止 DNS 耗尽 `failure_reason` 写“未发出请求”。
- R2-5 / R2-J8：CLI 轮内 `source_error`（非停止）返回 2；`started` 标志避免 `start_monitoring` 抛错时空等 10 秒。
- R2-J9：语音测试恢复 `socket` 默认超时。
- R2-J3：`data_protection` 内统一使用 `MANIFEST_MEMBER`/`CONFIG_MEMBER`/`DATABASE_MEMBER` 常量。
- R2-6：补部分归档哈希篡改、多余成员、清单登记不一致、数据库损坏的红绿回归（在公共 `verify_backup`/`restore_backup` 上拒绝且不触碰现数据）。

保留的判断性项及理由：

- R2-J1/R2-J2（保留草稿内的局部 `widgets` 遍历与 `start_single_run` 委托式快照包装）：用户明确指令保留 `test_gui_credentials.py` 未提交改动及现有断言；该包装委托真实 `start_single_run` 运行（两轮审查均认可非空洞），不为消除外观重复而改动受保护草稿。
- R2-J4（`scheduler/runner.py` 模块文件保留但 `main.py` 已零引用）：ADR 0001 迭代上游代码、小步重构；CLI 运行时不再导入 APScheduler，删除上游模块文件/依赖属打包与依赖清理范围（需同步 `requirements`/打包与依赖契约），不在 #18 扩张。
- R2-J5（两层空/格式检查）：上层保留 `test_missing_or_empty_configuration_cannot_be_published_as_valid_backup` 要求的精确中文报错，下层 `data_protection` 保证归档结构不变量，属防御分层。
- R2-J6（`_prepare_ai_for_run_start` 位于 GUI）：它编排的是 GUI 模态披露对话框 `_save_config(ai_update=True)`，持久化动作本身仍全部经 Module `save_config`；已消除重复 `load_config()`。
- R2-J10（既有测试名保留）：保留 `test_scheduler_does_not_start_with_empty_sources` 名称以维持与既有验收文档 `issue-5.md` 的可追溯性；`test_gui_notifications` 中的直接构造已改为复用类内 `self.application(...)` 辅助。

## 首轮红绿与回归记录

关键日志保存在 `/tmp/opencode/issue-18/`：

1. 首轮红：`red-ac1-preserved.log`（`snapshots[0]["ai"]["enable"]` 仍为 True）、`red-ac1b.log`（首次勾选直接启动无披露且沿用旧关闭）、`red-ac2.log`（CLI 绕过 Module 生命周期）、`red-ac3.log`（恢复后仍显示已验证）、`red-ac4.log`（退避中停止未在 1.5s 生效）、`red-ac5.log`（仅配置/仅数据库升级备份报错）。
2. 审查修复轮红：`red-review-round1.log`（普通保存误关 AI、停止先于请求记假失败、证据锁定报原始异常且已改配置、迁移回滚丢证据、纯秘密配置阻断升级、`failure_reason` 不含停止、确认提示文案不符等 5 failures + 2 errors）。
3. 审查修复轮绿与合并回归：`green-review-round1` 项；第二轮审查修复红 `red-review-round2.log`（在 `56e9c47` 上 5 个明确失败：在途验证恢复未拒绝、回滚不完整放回旧证据、第 5 次 DNS 停止记假失败、迁移撤回不完整放回证据、轮内 `source_error` 返回 0），修复并修正一处测试目标数笔误（2 个语音联系人各失败应 `failed: 2`）后转绿。最终回归日志与 4 组在最终 HEAD 干净工作树运行的 smoke JSON 及 provenance 均纳入审查快照 `inputs/test-evidence/`（数量 297 条，含 `-W error::ResourceWarning`）。

## 边界说明

- 版本号重复（S4）归 #15；#17 项已通过合入 `integration/desktop-1.8.0` 纳入本分支（本票不再重复修改 #17 独有代码）。
- 手动 `create_backup` 仍是完整配置+数据库备份；只有 `prepare_upgrade` 升级安全备份允许部分成员。
