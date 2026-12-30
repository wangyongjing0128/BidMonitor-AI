# Issue #10：重建通知账本以区分已提交与已送达

验证日期：2026-12-29。分支为 `issue/10-notification-ledger`，基准为 `aa224b6cd152e44923dad539a034204d0883ae83`；已逐项核对基准包含 #2–#9 与 #13 的实现和验收文档。本票只处理通知账本、证据语义、默认开关、迁移和重试，不实现 #11 的 AI 三态，也不实现 #12 的渠道支持声明或真实渠道验证。

## Interface 与实现边界

业务主 seam 为 `DesktopApplication`：

- `run_once()` 使用同一配置快照执行正常提交和后续失败重试；`notification_status()` 以真实临时 SQLite 中的逐目标记录返回 `failed` / `submitted` / `delivered`、中文标签、尝试次数及回执标识。旧 YAML 的 `email` 字典也转换为共享 `NotificationService` 目标，不在 `MonitorCore` 内另建生产通知器；显式 `email_enabled: false` 不请求，未写开关的旧配置保留原启用行为，且 `sender` 与 `receiver` 不会互换。
- `migrate_notification_ledger(confirmed=False)` 未确认时只返回 `confirmation_required`，不修改数据库；确认后先创建并验证 SQLite 一致性备份，在副本上迁移、逐行比对和完整性验证，最后才替换正式库。替换后的验证故障也会从备份恢复，恢复失败不会伪称完成。
- `test_notification()` 统一承载 GUI/CLI 的显式通知配置测试，不写公告账本、不创建数据库。GUI 邮件/短信/微信/语音对话框及 CLI `--test-email` 不再自行实例化通知器。GUI 和 CLI 分别提供旧账本确认迁移入口，CLI 为 `--migrate-notifications --yes`。
- 外部通知由可替换 Adapter 支撑。布尔 `True` 和结构化 `submitted` 都只映射为“已提交”；只有结构化 `delivered` 且带非空 `receipt_id` 才成为“已送达”。无证据的送达声明按失败处理。现有生产 bool 通知器没有真实送达回执，因此不会自行产生已送达。
- `deliveries` 新 schema 同时保留旧 `success` 供兼容，但事实状态由 `status` 表达。旧 `success=1` 在迁移和只读展示中都最多解释为已提交，绝不补造回执或已送达时间。`Storage.record_delivery()` 的旧 bool 调用也遵守同一映射。
- 收件地址、token 不以明文写入账本；账本保存不可逆收件目标摘要。渠道异常不会把未经遮蔽的异常文本或秘密复制到账本。既有 Windows 凭据存储、AI 外发披露、备份恢复、更新、路径和生命周期实现保持原 seam。

## 验收项逐项证据

| # | 验收项 | 实现与可复现证据 |
| --- | --- | --- |
| 1 | 明确区分失败、已提交、已送达；界面、日志和重试同语义 | `test_submission_and_real_delivery_receipt_have_distinct_states_and_logs` 在同一公告的三个目标上验证三态、汇总、中文标签及日志；函数成功另由 `test_history_and_csv_display_failure_submission_and_delivery_semantics` 覆盖。`test_history_and_csv_display_failure_submission_and_delivery_semantics` 验证历史 Interface 和 CSV 显示相同状态，不再使用“已完成通知”。混合目标聚合时任何失败优先显示失败，全部目标完成且有真实回执才显示已送达。停止后只完成部分目标时显示“部分目标已提交/已送达，其余待通知”，与 `notified=0` 筛选一致，不再把部分提交误报为整体已提交。 |
| 2 | 历史成功最多迁移已提交；迁移前备份且失败可恢复 | `test_legacy_success_migrates_only_to_submitted_after_confirmed_backup` 使用真实旧 schema 验证只读不改动、确认门禁、独立打开备份、原 attempts 保留、迁移/重启后状态及重复迁移不产生新备份。`test_post_publish_migration_failure_restores_backup_and_can_be_retried` 在正式库替换后注入校验失败，验证备份恢复、旧语义仍可读取及后续重试成功。`test_incomplete_migration_backup_is_not_claimed_or_retained_as_valid` 另在快照中途失败，确认原库不变、不完整备份被删除且错误明确为“备份失败、未开始迁移”。 |
| 3 | 函数成功/受理只提交，真实回执才送达 | 主 Interface 分别注入 `True`、`{"status": "submitted"}`、带 `receipt_id` 的 `delivered` 及无回执的 `delivered`。前三类预期依次证明提交、受理提交、真实回执送达；无回执送达声明为失败。`Storage.record_delivery_state()` 也拒绝无回执标识的送达写入。 |
| 4 | 新安装全部默认关闭，老用户明确启用保留 | `test_new_install_defaults_off_but_explicit_legacy_enable_is_preserved` 为联系人同时配置邮件、手机号和微信 token；缺少四个启用字段时 Adapter 调用为零，四个旧显式 `True` 则各产生一次确定性请求。真实 Tk `test_new_install_all_channels_off_and_saved_enabled_states_survive` 验证四个新安装复选框和普通保存均为关，并验证旧配置重启 GUI 后四个显式启用全部保留。`test_legacy_yaml_explicitly_disabled_email_never_opens_smtp` 与 `test_legacy_yaml_email_uses_the_same_deterministic_adapter_and_submitted_state` 分别覆盖旧 YAML 显式禁用和旧启用行为的统一 Adapter；`test_legacy_yaml_production_email_preserves_sender_and_receiver` 通过本地 SMTP 假实现验证生产路径保留不同发件人、收件人及授权码。 |
| 5 | 失败可重试，已提交/送达不重复，禁用渠道无请求 | `test_retry_resends_only_failed_targets_and_settled_targets_stay_deduplicated` 首次甲失败、乙提交，第二次只请求甲且乙 attempts 保持 1，全部提交后的第三次无新请求。新安装测试覆盖禁用渠道零请求；停止恢复测试额外证明已提交目标不重复。`test_failed_target_remains_retryable_after_temporary_channel_disable` 还覆盖邮件失败、短信提交、暂时禁用邮件再启用：禁用轮无请求且失败保持待处理，重启用只重试邮件，短信 attempts 不增加。 |
| 6 | SMTP 明确拒收为失败；模拟腾讯短信不能发送或成功 | `test_smtp_recipient_refusal_is_a_failed_target_through_the_main_interface` 通过主 Interface 走生产邮件通知器，以本地 SMTP 假实现返回 `550` refusal map，最终状态为失败。`test_simulated_tencent_sms_never_sends_or_records_success` 走生产腾讯模拟实现并禁止 `requests.post`，最终为失败且无提交/送达。 |
| 7 | 主 Interface 覆盖迁移、提交、送达证据、拒收、重试、停止、去重 | 上述测试均从 `DesktopApplication` 驱动真实临时目录/SQLite；`test_stop_halts_later_targets_and_resume_does_not_repeat_submission` 在首个目标提交后停止，证明后续目标不请求、下一轮只补未处理目标。GUI/CLI 入口测试另证明它们调用同一 Module，而不是另行拼通知。`test_history_export_respects_small_sqlite_variable_limits` 使用 101 条真实公告/账本记录并把连接变量上限设为 100，验证全量 CSV 导出按实际 SQLite 限额分块。 |

## 红绿与缺陷复现记录

原始红灯和修复后的输出保存在 `/tmp/opencode/issue-10/`。关键 red→green 循环包括：

1. `red-1-defaults.log`：Module 尚无通知 Adapter 注入；随后新安装默认关/旧显式启用测试通过。
2. `red-2-states.log`：缺少公共账本状态；随后三态、回执和日志语义通过。
3. `red-3-migration.log`：缺少迁移 Interface；随后确认、备份、迁移和重启通过。
4. `red-4-smtp.log`：SMTP refusal map 被错记为已提交；修复 `EmailNotifier.send()` 后成为失败。
5. `red-5-tencent.log`：腾讯模拟实现曾返回 `True`；修复后不请求且只记失败。
6. `red-8-history.log`：历史行缺少明确通知状态；修复查询与 CSV 后三态通过。
7. `red-9-gui-defaults.log`：真实 Tk 新安装四开关原均为开；修复后默认关且旧值保留。
8. `red-10-cli-module-correct-proof.log`：CLI 绕过 Module 直接 SMTP，被禁止断言拦截；随后使用 Module Adapter 并不创建数据库。
9. `red-11-gui-module.log`：GUI 对话框没有 Module 注入；随后测试发送经 Module。首次修正后测试因未选择列表项而打开真实警告框，已通过 faulthandler 定位、终止且未计为通过；修正选择和 Tk 清理后重跑通过。
10. `red-12-cli-migration.log` / `red-13-gui-migration.log`：两个入口原先均不存在；随后分别通过同一 Module 完成确认迁移。
11. `red-14-legacy-disabled.log`：旧 YAML 明确禁用仍调用 SMTP；修复后无请求。`red-review-h1-adapter.log` / `red-review-h1-constructor.log` 进一步证明旧路径曾绕过 Adapter 并构造生产通知器，统一后两项均消除。
12. `red-15-reenable-failed.log`：失败渠道暂时禁用再启用后未重试；保留失败为待处理后只重试失败目标。
13. `red-review-m1-partial-history.log`：停止后的部分提交被整体显示为已提交；修复后显示部分完成并待通知。
14. `red-review-m2-variable-limit.log`：101 条导出在变量上限 100 的真实连接上出现 `OperationalError`；按连接实际限额分块后通过。
15. `red-review-l1-backup.log`：半成品快照曾被误称已保留备份；修复后删除并明确未开始迁移。
16. `red-review-l2-help-correct-proof-2.log`：`--yes` 帮助漏掉通知迁移；已补齐。
17. `red-review-n1-sender.log`：共享旧邮件路径曾用 receiver 登录；修复后生产 Adapter 的 login/sendmail 均保留 sender → receiver。

## 本轮实际测试

隔离 Python 3.12.3；标准桌面套件并额外将 `ResourceWarning` 升为错误：

```bash
PYTHONWARNINGS='error::ResourceWarning' xvfb-run -a \
  /tmp/opencode/bidmonitor-desktop-venv/bin/python \
  -m unittest discover -s apps/desktop/tests -v
```

初始提交快照曾为 **196 tests，OK**；#10 审查修复后为 203 项；合入 integration 的 Windows #8 修复及新增 alias 回归后，本轮最终桌面结果为 **Ran 204 tests，OK（15.272s）**。本票最终新增 15 项主 Interface 测试、3 项真实 Tk 功能测试和 3 项 CLI 测试；全部既有桌面凭据、AI 透明、备份恢复、更新、路径、生命周期及打包测试一并通过。Xvfb 只证明 Linux Tk 功能，不构成 Windows 100%/150% 验收。

仓库根目录既有工作台/历史 Web 回归：

```bash
/tmp/opencode/bidmonitor-issue-4-venv/bin/python -m unittest discover -s tests -q
```

本票审查修复阶段结果：**Ran 215 tests，OK（170.849s）**。首次误用桌面虚拟环境时因缺 `fastapi`/`httpx`/`json5` 产生 16 个导入错误，未计为通过；换用完整隔离依赖环境后完整重跑通过。仅有既有 StarletteDeprecationWarning。

另已执行：

- 三个 workflow 的 actionlint：退出码 0、无诊断；portable 工作流已加入本分支触发器。
- 桌面包 `compileall`：通过。
- `git diff --check`：通过。

所有通知均为无网络确定性 Adapter 或本地 SMTP 假实现；没有调用真实邮件账号、付费短信/语音、AI 或其他付费渠道，没有读取真实私人配置、数据库或 Windows 凭据。

## 2026-12-30 Windows 云端反馈与连接闭环

三个 run 的精确云端 HEAD 均为 `b23b76ee4bab4e696550a4e82fdc77c29257e73c`：

| Workflow | Run / Job | 实际结果 |
| --- | --- | --- |
| Desktop Windows UI smoke | [52649485034](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52649485034)，100% job `162930962871`、150% job `162930963299` | 两个 job 均在确定性桌面测试失败；各 `Ran 203 tests`、`failures=8, errors=6, skipped=6`，真实 UI 步骤未执行。 |
| Desktop Windows portable | [52649485049](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52649485049)，job `162930963090` | 同样为 203 项测试的 8 failures / 6 errors；构建和打包验收被失败测试阻断，未伪称执行。 |
| Workbench delivery checks | [52649485058](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52649485058)，job `162930963781` | `success`，包含根目录 unittest、JS 检查、构建和本机发布验收。 |

原始失败日志保存在 `/tmp/opencode/issue-10/cloud-<run-id>/`。其中 6 个旧 #8 失败断言来自 Windows 8.3 路径别名和删除保护。先按要求把本地 integration 最新 HEAD `21bc2929525d0f4ee569cb7ae5d018e6664ed659` 普通合并到 #10，merge 为 `dae28b5ea195d272ceac6cb2c6797bde3de45234`，无冲突。随后 5 个定向测试（覆盖 6 个失败断言）全部通过，输出为 `merge-21bc-old-issue8-targeted.log`。

#10 的 `PermissionError` / WinError32 通过 `windows_connection_repro.py` 建立了本地确定性反馈环：使用真实临时 SQLite 和原 `DesktopApplication` 迁移路径，跟踪每个 `sqlite3.Connection.close()`，并在 `os.replace` 处模拟 Windows 的文件占用拒绝。首轮 `windows-connection-red-1.log` 精确命中 `PermissionError`，并定位唯一打开连接来自测试夹具，而不是猜测生产库被外部程序占用。

根因是 Python SQLite 的连接上下文管理器只提交/回滚事务，**不会关闭连接**。迁移测试在 `with sqlite3.connect(...)` 退出后立即替换数据库，Windows 因而拒绝；临时目录清理也因夹具仍占用而报 WinError32。修复仅把相关夹具改为 `contextlib.closing(...) as connection, connection`，保证先提交再关闭；备份和恢复后的只读检查也用 `closing`。没有修改或删除原断言，没有忽略清理错误，没有放宽事务、备份或恢复条件。

生产作用域也逐项经 guard 验证：`_snapshot_database()` 的源/目标、`_apply_schema()` 副本、`_legacy_rows()`、`_verify_migration()`、迁移后计数及 `DesktopApplication.notification_status()` 的 History 连接均在替换/返回前关闭；`_restore_backup()` 不持有 SQLite 连接。正常迁移、备份失败、post-publish 恢复、CLI 和 GUI 五个原用例联合重放为 **5 tests，OK（0.532s）**，且无未关闭连接，见 `windows-connection-all-green.log`。post-publish 仍要求并观察到“已从迁移前备份恢复”，随后原重试断言通过。GUI 没有另存状态缓存；成功迁移后重新读取真实数据库，`migration_required=False`。这些是 Windows 语义的本地确定性复放，不冒充真实 Windows 云端通过。

## 独立审查与未运行边界

主 reviewer 因模型不可用未执行；`reviewer-fallback` 在取得精确 diff、Issue 正文和 HEAD 文件快照后完成一次独立 Spec 审查。初审发现旧邮件旁路、部分完成的历史误聚合、CSV SQLite 变量上限、半成品备份提示和 `--yes` 帮助五项问题。相同审查会话的定点复核确认五项全部 resolved，并进一步发现统一旧邮件时 sender 被 receiver 覆盖；该问题已由 `red-review-n1-sender.log` / `green-review-n1-sender.log` 闭环；同一会话最后定点确认 N-1 resolved、N-2 说明准确充分，无剩余 findings。审查期间另主动复现并修复了“失败渠道禁用后重启用无法重试”。

旧 `email` 块与联系人同时存在时，联系人中明确启用的邮件、短信、微信、语音现在也会经过共享账本执行；此前旧邮件旁路会整体忽略这些联系人。旧 `email` 块自身未保存开关时保持旧版启用，联系人目标则要求对应显式启用。此变化落实“老用户明确保存的启用状态保留”，已在 README 说明，不属于新增渠道支持声明。

审查器只读静态审查且无 shell；桌面与根目录结果均为本实现会话实际执行，未声称审查器独立复跑。没有重复发起整批 Standards/Spec 审查。

- 上述 b23b76 三个历史 run 已如实记录；本轮连接修复形成的新 HEAD 仍只提交、不推送，因此**修复后精确 HEAD 的 GitHub Actions 尚未运行**，不能把 guard 或 Linux 结果写成云端通过。
- Windows 真实 Tk 100%/150%、Windows 便携 ZIP 构建及打包后启动/通知验收 **未在修复后 HEAD 运行**。基线已有能力不能替代本提交的云端复验。
- 真实第三方通知和真实送达回执验证 **未执行**，属于 #12 的证据工作；本票不据此新增任何渠道支持声明。
- #11 的 AI 相关公告、已筛除公告、待复核公告三态能力未由本票实现。
