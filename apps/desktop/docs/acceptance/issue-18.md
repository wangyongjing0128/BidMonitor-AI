# Issue #18：修复 Spec 审查发现的运行、证据与升级边界

验证日期：2026-12-31。分支为 `issue/18-spec-fixes`，开工前基线为 `61463564bbd648846e1a16d4eb75d9bb811389c3`。业务主 seam 为 `DesktopApplication`，并通过真实 `main` CLI 入口与 `MonitorGUI` 控件入口跨同一 seam 验证；外部采集、AI、HTTP/DNS、凭据、时钟/退避睡眠均由确定性 Adapter 或本地假边界替换，未调用真实采集站、付费 AI、短信、语音或邮件服务。

开工前工作树已有前任因订阅中断留下的 `test_gui_credentials.py` 未提交改动（`GuiRunSnapshotTest`）。按要求完整保留该测试与全部断言，仅在其按钮 `invoke()` 及结果等待期间补齐 `messagebox` 模态框 patch（原测试在真实 `Tk` 显示下会被 `_validate_input` 的联系人为空提示框永久阻塞，无法到达断言），并在此基础上补齐其余验收的红绿回归。

## 验收项逐项证据

| # | 验收项 | 实现与确定性证据 |
| --- | --- | --- |
| 1 | GUI 当前 AI 启用复选框与启动快照一致；取消启用后启动绝不创建 AI 请求，首次启用仍需 #9 明确确认 | `gui.py` 普通保存（`ai_update=False`）在复选框未勾选时以 Module 已持久化的 AI 设置为底保留端点/Key/模型/筛选标准/确认摘要并显式持久化 `enable=False`，快照随之 `enable=False`；勾选但尚未持久化启用时 `_prepare_ai_for_run_start` 复用 `_save_config(ai_update=True)` 弹出 #9 `AITransparencyDialog`，取消则恢复复选框为未启用且不启动采集，确认后快照与复选框同为启用。证据：`GuiRunSnapshotTest` 四条用例覆盖立即检索取消启用（快照禁用、`load_config` 禁用、零 AI 请求、关键词入库 1 条）、启动监控取消启用、首次勾选后取消确认（弹披露、不调用 `start_single_run`、零请求零历史、复选框回退）与首次确认后运行（快照启用、端点精确、AI 请求 1 次）。 |
| 2 | CLI 持续监控通过 DesktopApplication 生命周期 Interface，停止可中断等待及后续处理 | `main.py` 默认持续监控不再构造 `Scheduler`，改为 `app.start_monitoring(...)`、`app.stop()` 与 `app.lifecycle_status()`/`finished` 可中断短等待，透传 `schedule.interval_minutes` / `schedule.run_immediately` 到 Module；`DesktopApplication.start_monitoring` 在启动线程前校验间隔，支持 `run_immediately=False` 的可停止初始等待，运行后若 `stop_event` 已置位立即退出循环。证据：`DesktopCliContinuousMonitoringTest` 两条用例通过真实 `main([], application=app)` 线程验证轮间保持 `monitoring`、Module `stop()` 中断轮间等待并回到 `idle`、零后续采集、`Scheduler` 从未实例化，以及 Module `stop()` 中断活动爬取。 |
| 3 | 恢复备份会使与恢复配置不匹配的旧渠道证据失效，不把其他配置/目标的证据展示为已验证 | `DesktopApplication.restore_backup` 仅在 `restore_backup_archive` 成功返回后（同一 `_state_lock` 内）删除旧渠道证据文件；恢复失败或回滚时不触碰当前匹配证据。旧数据受控迁移成功后同样退休目标目录旧证据。证据：`test_restore_invalidates_stale_channel_evidence_only_after_successful_restore` 验证恢复前配置 A 证据为 `verified`、损坏备份恢复抛错后仍为 `verified`、恢复配置 B 后备份外目标 B 生效且 Interface、CLI `--notification-channels` 与重启后均显示 `unverified`/`not_run`；`test_restored_other_target_config_is_not_shown_as_verified_channel` 在真实 Tk 窗口中验证恢复前显示“邮件：已验证”、恢复后只显示“邮件：未验证”。 |
| 4 | 停止可中断生产阿里云语音内部退避及后续请求，保持账本真实 | `AliyunVoiceNotifier.call_with_evidence` / `call`、`VoiceNotifier.call` 与 `NotificationService._send` 贯通 `stop_event`；DNS 与连接/超时重试改用 `stop_event.wait(retry_delay)`，并在循环顶部与 `requests.get` 前检查停止。`send_pending` 如实写入本次实际观察结果后若 `stop_event` 已置位立即返回，不再请求后续目标/批次、不把未发送公告标为已通知。证据：`test_stop_interrupts_production_voice_backoff_and_keeps_ledger_truthful` 走生产 `NotificationService`/`VoiceNotifier`/`AliyunVoiceNotifier`（`notification_adapter=None`），首次连接失败后进入退避，调用 Module `stop()` 后 1.5s 内完成、HTTP 请求总数为 1、无第二目标请求、账本为 `{failed: 1, submitted: 0, delivered: 0}`；随后非停止轮次重试两个目标并记为 `{failed: 0, submitted: 2, delivered: 0}`（目标一 `attempts=2`，全部只到 `submitted`）。 |
| 5 | 只有普通配置或只有数据库的安装也可创建/验证升级备份并安全恢复；覆盖缺任一文件的测试 | `prepare_upgrade` 经 `_create_backup(..., allow_partial=True)` 和 `create_backup_archive(..., allow_partial=True)` 只归档实际存在的非空普通配置与 SQLite 快照（至少一项），清单 `files` 与 ZIP 成员严格一一对应，格式版本与无秘密校验规则不变；`verify_backup` 支持完整或部分成员并做同样的 SHA-256、SQLite 完整性与秘密检查；`restore_backup_archive` 只替换并回滚保护备份内成员，未包含的现有配置/数据库不改动，消息如实说明范围。手工 `create_backup` 保持“普通配置与数据库齐全且普通配置非空”的原契约与断言不变。`paths.completed_legacy_migration` 按已校验哈希备份包内成员核对目标文件，使部分旧数据迁移重启后仍被识别为已完成。证据：`InstallerUpgradeTest` 三条新用例覆盖仅配置（创建/验证/回执/CLI `--verify-backup`/CLI `--restore-backup`，恢复配置且不删除备份后新建的现有数据库、无秘密）、仅数据库（CLI `--prepare-upgrade` 创建/验证、CLI `--verify-backup`、清空历史后恢复数据库公告且不伪造配置、也不覆盖后来新建的配置）、以及旧版目录仅配置/仅数据库经 `--target-installed` 迁移后重启选中安装目录且数据可读、旧目录哈希不变。 |
| 6 | 红绿回归通过公共 Interface/真实入口，不削弱现有断言；桌面全套及云端检查 | 全部新测试跨 `DesktopApplication`、`main()` 或 `MonitorGUI` 公开入口执行，未修改或删除任何已有断言；前任未提交断言逐字保留。本地 Linux Xvfb 桌面全套 283 条通过（另以 `-W error::ResourceWarning` 运行亦 283 条 OK），`windows_gui_smoke` 与 `windows_lifecycle_smoke` 100%/150% `--functional-only` 通过（证据明确标记 `not_run_functional_only`）。Workbench 本地锁定依赖 215 条测试 OK、`node --check` 与 `build_release.py` 通过。**按任务指令不推送、不合并、不关闭**，GitHub Actions Windows UI / portable / installer / Workbench 云端检查在本提交上均为 **not_run（未运行）**，不能报告为通过。 |

## 红绿与回归记录

关键红绿输出保存在 `/tmp/opencode/issue-18/`：

1. `red-ac1-preserved.log`：前任保留用例补齐模态框隔离后真实失败于 `snapshots[0]["ai"]["enable"]` 仍为 `True`（0.31s 完成，无卡死）；实现后转绿。
2. `red-ac1b.log`：首次经复选框启用直接运行时未弹披露且快照沿用旧关闭状态（2 条失败）；实现 `_prepare_ai_for_run_start` 后转绿。
3. `red-ac2.log`：CLI 持续监控绕过 Module 生命周期，Module `stop()` 无法驱动 CLI 生命周期（2 条失败）；改用 `start_monitoring`/`stop` 后 `test_cli`/`test_lifecycle`/`test_application` 共 80 条转绿。
4. `red-ac3.log`：恢复配置 B 后 `notification_channels()` 与 GUI 状态文本仍显示邮件“已验证”（Interface 与真实 Tk 两条失败）；在恢复成功后退休旧证据后 46 条相关测试转绿。
5. `red-ac4.log`：生产阿里云语音退避中 `stop()` 未能在 1.5s 内停止（`stopped_promptly=False`，清理在 1.57s 内完成且无真实网络）；接入 `stop_event` 可中断退避后 38 条通知相关测试转绿。
6. `red-ac5.log`：仅配置升级报“数据库不存在”，仅数据库升级报“普通配置文件不存在”（1 failure + 3 errors）；支持部分升级备份/验证/恢复后 64 条备份、升级、路径和安装器相关测试转绿。
7. 全套回归：`desktop-full-final-precommit.log`（283 条 OK）、`desktop-rw.log`（`-W error::ResourceWarning`，283 条 OK）；Workbench `workbench-tests-venv.log`（按 `deploy/test-requirements.lock` 安装后 215 条 OK）。

## 边界说明

- 硬编码/重复版本号（Standards S4）属于 #15，不在本票改动。
- Standards S1–S3、S5 等由 #17 处理，本票不重复修改（例如 `application.py` 既有的 `BackupRecoveryError` 导入缺口留给 #17，避免跨票冲突）。
- 手动 `create_backup` 仍是完整配置+数据库备份；只有 `prepare_upgrade` 升级安全备份允许部分成员，保持 `test_missing_or_empty_configuration_cannot_be_published_as_valid_backup` 原断言不削弱。
