# Issue #12：按验证证据启用通知渠道支持

验证日期：2026-12-30。分支为 `issue/12-channel-evidence`，基线为 `f07674fd6bfc903444e3d03b10ad76c951097b66`；已核对基线包含 #2–#10 与 #13。业务主 seam 为 `DesktopApplication`，渠道生产 Adapter 的传输均由本地假实现替换；本票没有调用真实邮件账号、PushPlus、阿里云短信、阿里云语音或其他付费服务。

## Interface 与证据模型

- `notification_channels()` 以只读方式返回邮件、PushPlus、阿里云短信、阿里云语音、腾讯云短信和企业微信六个记录。每项包含 `capability`、`verification_state`、`verified_at`、`last_attempt_at`、`evidence`、`enabled` / `enabled_label`、`release_state`、`disabled_reason` 和 `support_statement`。`release_notes` 分别列出已验证、未验证、禁用渠道，不能由 GUI 或 CLI 自行推断。
- `test_notification(channel, config, recipient=None, consent=False)` 统一承载真实渠道验证。未明确同意时返回 `consent_required`，不构造请求、不写证据；配置缺项、非法 SMTP 端口和未知服务商也不会进入 Adapter。腾讯模拟与企业微信在任何同意状态下都返回 `disabled`。
- 证据写入当前数据目录的 `notification-channel-evidence.json`，采用临时文件、`fsync` 和原子替换。记录只含固定状态、时间和证据类型；不保存 AccessKey、Secret、授权码、Token、邮箱、手机号、收件目标散列，也不保存 `BizId` / `CallId` / 回执标识的值或散列。证据文件独立于普通配置，不要求为记录证据而绕过 #7 的明文凭据迁移闸门。
- 真实请求返回 `submitted` 时只验证“本次请求提交能力”，`verified_at` 不等于送达时间。只有带真实回执的结构化 `delivered` 才产生送达证据；持久化内容若没有有效回执类型，公开投影会降回未验证。失败及无效配置记录为 `failed`，`release_state=unverified` 且清空 `verified_at`，覆盖此前的通过展示；经 Module 修改通知配置或收件目标会删除旧证据，避免沿用到新配置。
- 四个目标渠道的新安装开关仍默认关闭；旧 YAML 邮件及旧显式开关保留。旧开关处于启用时，声明仍明确“未验证”，不把用户设置解释为验证证据。普通备份不包含渠道证据文件，不能用其他实例的证据替代本实例验证。
- 真实请求前先经过 `_require_writable_data()` 和证据写入预检，预检失败返回 `evidence_unavailable` 且 Adapter 零请求。请求后落盘失败保留实际 `submitted` / `delivered` 响应，但 `ok=false`、`release_state=unverified`，并明确不要直接重复可能收费的重试；不会把存储故障伪写成渠道失败或通过。
- `NotificationService` 的 #10 逐目标账本、状态迁移、失败重试、已提交/已送达去重和 SMTP 拒收语义保持。腾讯云模拟及企业微信现在直接退出自动目标集合，不产生伪造成功或无意义的失败账本条目。`BizId` / `CallId` 只记录是否取得对应字段，不保存标识，也不作为送达回执写入账本。未知语音服务商在状态、验证和自动流程中一致禁用。

## GUI、CLI 与发布声明

- GUI 邮件、短信、微信和语音对话框先经 Module 取得披露，再由用户确认；只有确认后第二次调用才带 `consent=True`。拒绝后不发送、不显示成功。设置页展示 Module 返回的六渠道状态和支持声明，每次验证结果返回后立即刷新。
- CLI `--notification-channels` 是独立只读查询，不创建配置、数据库或证据文件。`--test-email` 未带 `--yes` 返回确认要求及退出码 2；只有 `--test-email --yes` 才执行真实验证。既有 `--migrate-notifications --yes` 与账本行为不变。
- 发布说明位于根 `README.md` 的“桌面通知渠道验证与发布状态”。本提交实际结论为：**已验证渠道无；邮件、PushPlus、阿里云短信、阿里云语音未验证；腾讯云短信、企业微信禁用。** 缺少真实或付费账号不阻塞其他核心能力，也不得以确定性测试结果填充真实已验证列表。

## 验收项逐项证据

| # | 验收项 | 实现与确定性证据 |
| --- | --- | --- |
| 1 | 每个渠道有能力、验证时间、证据和启用状态，声明与证据一致 | `test_release_state_lists_four_unverified_and_two_disabled_channels` 核对六渠道及发布分组；`test_legacy_switches_remain_visible_but_simulated_providers_stay_disabled` 核对旧开关和禁用状态；四个 Adapter 用例分别断言成功时间、能力证据和提交语义，邮件用例还以新 Module 实例验证重启后记录一致。 |
| 2 | 邮件、PushPlus、阿里云短信、阿里云语音的确定性 Adapter 覆盖请求、响应、失败和状态映射 | `test_email_adapter_covers_smtp_request_acceptance_refusal_and_state_mapping` 以本地 SMTP 假实现检查 SSL、登录、发件人/收件人、MIME 主题、受理与 550 拒收；PushPlus 用例检查 URL、JSON、超时、200/999；短信用例固定 nonce/时间并检查 `SendSms`、签名参数、模板和 OK/失败；语音用例检查 `SingleCallByTts`、TTS、显号、nonce/时间和 OK/失败。四者均从 `DesktopApplication` 观察公开状态。 |
| 3 | 真实验证需要合法配置和明确同意，记录无秘密/完整私人收件信息 | `test_real_verification_requires_consent_and_failure_never_becomes_verified` 证明未同意零请求且证据文件不存在；`test_invalid_configuration_never_calls_adapter_or_records_a_pass` 覆盖缺 token、非法端口和未知语音服务商。四渠道测试检查证据文件不含秘密、完整目标和原始请求标识；GUI 同意/拒绝分别由 `test_email_dialog_uses_module_for_explicit_test_send`、`test_email_dialog_rejected_consent_never_sends` 覆盖。 |
| 4 | 未验证默认禁用或明确标记，缺付费账号不阻塞 | 默认目录测试得到 0 个已验证、4 个未验证、2 个禁用，全部四个目标开关为关；旧配置仅保留开关且支持声明明确未验证。发布文档列出真实结论，不要求购买账号。 |
| 5 | 腾讯模拟不可启用，企业微信未接自动流程不得宣传可用 | `test_tencent_placeholder_and_enterprise_wechat_never_enter_automatic_flow` 证明全局开关打开时仍零 Adapter 请求、零账本条目，直接验证也返回 disabled；发布表和界面均标为禁用。 |
| 6 | 失败不能写通过，受理不能写成送达 | 四个渠道均有失败后 `release_state=unverified`、`verified_at=None` 的断言。`test_channel_delivery_evidence_requires_a_real_receipt_and_stores_only_its_type` 验证有回执才 delivered、只存回执类型、无回执送达声明变失败；`test_unsubstantiated_or_unsafe_persisted_delivery_evidence_is_not_publicly_verified` 防止无回执或含原文的持久化内容变成公开送达声明。 |
| 7 | 发布说明准确列出已验证、未验证和禁用 | `test_notification_channel_status_is_read_only_and_lists_release_claims` 验证 CLI 输出 0/4/2 和六渠道；README 与本文均明确已验证为空，没有把本地伪传输写成真实渠道验证。 |

## 红绿与缺陷复现记录

原始输出保存在 `/tmp/opencode/issue-12/`，关键循环为：

1. `red-1-channel-catalog.log`：Module 没有渠道状态 Interface；随后六渠道 0/4/2 记录通过。
2. `red-2-consent-failure-evidence.log`：原测试路径没有明确同意门禁；随后未同意零请求、失败脱敏落盘通过。
3. `red-3-enable-state.log` / `red-4-disabled-automatic-flow.log`：旧 YAML 邮件开关未在状态中保留；腾讯/企业微信仍进入自动目标。修正后兼容旧状态且禁用渠道零请求、零账本。
4. `red-5-email-adapter.log`：证据缺少可区分 SMTP 受理的类型；补齐后通过。首次修正测试直接搜索 MIME 编码中的明文主题而失败，随后改用标准邮件解析器，见 `green-5-email-adapter-correct-proof.log`，没有把错误断言算作通过。
5. `red-6-pushplus-adapter.log`：测试消息预设“测试成功”；改为中性渠道验证措辞后，200 仅映射已提交、999 为失败。
6. `red-7-aliyun-sms-adapter.log` / `red-8-aliyun-voice-adapter.log`：验证证据没有 `BizId` / `CallId` 的受理字段标记；在保留自动通知 bool 兼容接口的同时增加结构化验证结果，原始标识不落盘。
7. `red-9-cli-consent.log`：CLI 未同意时返回一般失败而非确认要求；随后 `--yes` 门禁通过。`red-10-cli-channel-status.log` 证明只读状态命令原先不存在。
8. `red-11-gui-consent.log`：GUI 仅调用一次 Module，没有用户确认。首次复现因未遮蔽错误弹窗而阻塞，已 SIGTERM 终止且不计为通过；补遮蔽后的 `red-11-gui-consent-no-modal.log` 是稳定红灯。共享确认路径及取消测试随后通过。
9. `red-12-gui-channel-status.log`：设置页没有 Module 渠道状态；随后六渠道声明可见。
10. `red-13-invalid-config.log`：未知语音服务商曾进入 Adapter；配置闸门修复后零请求。
11. `red-16-recipient-log-privacy.log`：SMTP/短信/语音日志仍含完整收件目标；移除后三个用例共同通过，证据和日志均不记录完整目标。
12. `red-18-portable-trigger.log`：便携工作流没有本分支触发器；补入 `issue/12-channel-evidence` 后通过。未推送，因此这只是触发配置测试，不是云端运行。
13. `red-19-evidence-integrity.log`：无回执的持久化 delivered 曾被公开为已验证；强制有效回执类型后降回未验证；审查后又移除所有目标/标识散列。

## 实际测试与边界

基线 `f07674f` 在本机 Python 3.12.3、`ResourceWarning=error`、Xvfb 下为 **204 tests，OK**。实现完成后的最终桌面套件为 **217 tests，OK（17.556s）**，日志为 `final-desktop-prereview.log`；根目录既有工作台/历史 Web 套件为 **215 tests，OK（179.943s）**，仅有既有 StarletteDeprecationWarning，日志为 `final-root-prereview.log`。另以 actionlint 1.7.7 检查全部三个 workflow，退出码 0；桌面包及测试 `compileall`、`git diff --check` 均通过。所有通知测试使用无网络确定性 Adapter、本地 SMTP 假实现或 mock 传输，没有真实第三方请求。

- 真实邮件、PushPlus、阿里云短信、阿里云语音验证：**未执行**；没有合法用户配置和明确同意，也未读取私人账号或 Windows 凭据。
- Windows 真实 Tk 100%/150%、便携 ZIP 构建和打包验收：**本提交未运行**。Linux/Xvfb 只证明功能测试，不替代 Windows 云端证据。
- GitHub Actions：**未运行**。本票只提交、不推送；因此没有与最终 HEAD 关联的云端 run，不能沿用基线结果冒充本提交通过。
- 独立 Spec 审查在本票完成后只发起一次；结果和定点修复在最终回报及本节补充，不重复整批审查。

## 独立 Spec 审查与定点闭环

主 reviewer 因 `zai/glm-5.4` 不可用未执行。`reviewer-fallback` 首次因 worktree 权限和无 shell 明确报告未审查；随后在同一审查会话提供精确 diff、全部修改文件和新文件快照，完成了实质只读 Spec 审查。审查未复跑测试，测试结果均由实现会话执行。

初审发现六项，均已建立定点回归并修复：

1. **M1 配置与旧证据**：无效配置尝试原先保留旧通过；现记录失败并回到未验证。经 Module 修改通知配置或目标会删除旧证据，见 `test_invalid_attempt_and_module_config_change_invalidate_prior_verification`。
2. **M2 无盐散列与 Token 目标**：已完全移除验证证据中的收件人、Token、手机号及请求/回执标识散列，只保留固定证据类型；不是把“不可逆”表述换个说法。
3. **L3 GUI 陈旧状态**：四个对话框均带验证完成回调，主设置页经 Module 立即刷新；邮件真实 Tk 用例断言回调，取消不触发。
4. **L4 语音服务商**：状态、验证和自动目标统一要求 `aliyun`，未知提供商零请求、零账本，见 `test_unknown_voice_provider_is_disabled_consistently_in_status_and_automatic_flow`。
5. **L5 写入预检与请求后失败**：不可写数据闸门和证据预检先于 Adapter；请求后保存失败不改写渠道状态事实，但操作不成功且公开发布状态为未验证。对应 `test_non_writable_data_gate_blocks_request_before_adapter`、`test_evidence_preflight_failure_blocks_the_channel_request`、`test_post_request_evidence_failure_is_visible_but_never_changes_submitted_to_failure`。
6. **文档证据偏差**：PushPlus 失败路径已补 `release_state=unverified` 和 `verified_at=None` 显式断言，文档名称与测试一致。

审查修复后的完整桌面套件为 **222 tests，OK（16.504s）**，日志为 `review-full-desktop.log`；修复后的根目录既有套件最终复跑为 **215 tests，OK（177.985s）**，日志为 `final-root-postreview-fixes.log`。初审主 reviewer 的失败和 fallback 的权限阻塞均不计为审查通过；只有上述实际读取快照后的审查计入本票唯一一次独立审查。修复后的定点复核已在同一 fallback 会话发起，但因余额不足（1008）**未执行**，因此不声明“复核无剩余 findings”；六项修复以对应回归和完整套件为证，不另起整批审查。

## 合并 #11 后的联合验收

本票在 `d1163ad12f2ca968a8208aa8c50909e67ca05e2b` 上合并本地 `integration/desktop-1.8.0` 的精确 HEAD `88b64101f52fae767bf92195db26a77a3e80ee79`。冲突仅涉及 portable 分支触发器、`application.py` 和 `main.py`；解决时同时保留 #11 的三态存储、查询、纠正、有界重试与迁移，以及 #12 的渠道证据、同意门禁、配置作废和禁用规则。CLI 的 `--yes` 不被跨动作复用，GUI 的 AI 与渠道状态仍分别经 Module 获取。

通知筛选与状态声明由 `test_channel_verification_and_ai_transitions_share_ledger_without_state_conflicts` 联合覆盖：

- 先以无网络 Adapter 形成邮件“本次请求提交能力已验证”证据，再产生 AI 相关、已筛除、待复核三条公告。
- 初次通知只包含 AI 相关公告；已筛除/待复核分别为 `ai_rejected` / `ai_pending`，不会被写成已提交或已送达，账本也只含相关公告。
- 人工纠正已筛除公告后只请求该新相关目标；显式重试把待复核转为相关后同样只请求该目标。三次公告通知各一次，账本 attempts 均为 1。
- 渠道证据时间和 `release_state=verified` 不被 AI 状态转换篡改；重复纠正和空待复核重试不增加 AI 或通知请求。

合并冲突消除后的双方既有套件首先为 **233 tests，OK**；加入上述联合回归后的最终结果为 **234 tests，OK（17.668s）**，日志为 `merge-11-final-desktop.log`。actionlint 1.7.7 对全部 workflow 无诊断，桌面源码/测试 `compileall` 与 `git diff --check` 通过。合并未调用真实 AI 或通知渠道，也未推送或触发新 HEAD 的 GitHub Actions；本合并不重复发起整批独立审查。

## 云端 d3e83c 反馈与线程测试可靠性修复

真实云端提交为 `d3e83c69ffcd34e5d40d25ac1c3f2b22be23490c`。它与此前本地合并提交 `d5100f4` 的文件树完全相同（tree `7df56a479201c61acc3e3417e513fd76ede7fe54`），修复前已把本地分支锚定到实际云端历史，未制造重复功能合并。

| Workflow | Run | 真实结果 |
| --- | --- | --- |
| Desktop Windows portable | [52665398642](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52665398642) | `success` |
| Workbench delivery checks | [52665398824](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52665398824) | `success` |
| Desktop Windows UI smoke | [52665398704](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52665398704) | 100% job `162983633793` 为 `success`；150% job `162983634155` 为 `failure` |

150% job 的确定性桌面步骤实际为 **234 tests，7 failures、7 errors、6 skipped，73.368s**。失败集中于 `test_lifecycle` 的 1 秒 `crawler.started.wait(1)`、`first_result.wait(1)` 和 `finished.wait(1)`；超时后测试线程仍活动，tearDown 随即清理临时目录，在 Windows 产生七个 `bids.db` WinError32。真实失败日志保存在 `/tmp/opencode/issue-12/cloud-52665398704/failed.log`。该 job 后续真实 DPI、GUI、托盘步骤均因测试失败而跳过，不能写成已执行或通过。100% 成功也不能替代 150% 结果。

本地反馈环 `lifecycle_delay_repro.py` 把真实生命周期用例的 crawler 启动延迟 1.25 秒：修复前在 1.013 秒精确出现等待断言失败，失败后仍有一个线程存活，随后访问已清理数据库；见 `lifecycle-delay-red.log`。修复后为 1.299 秒通过且 `alive_after_test=0`，见 `lifecycle-delay-green.log`。这支持根因为测试超时与清理所有权，而不是通过修改生产 stop 或 SQLite 行为来掩盖。

修复仅涉及测试：

- `test_lifecycle.py` 的所有启动、完成事件等待及 worker join 改为明确有界的 **10 秒**；新增 1.25 秒延迟启动回归，不跳过任何用例，也不降低 stopped/idle/账本等原断言。
- 每个通过 `application()` 创建的 Module 都登记到 `self.applications`，包括原先直接构造的损坏配置场景；手工 `run_once` worker 登记到 `self.workers`。tearDown 先对所有应用执行 `stop()` / `close()`，再 join 手工 worker、应用 monitor 线程和专用单轮线程，确认无存活线程后才清理临时 SQLite。清理异常不会在循环中吞掉；若线程越界仍存活，会明确失败并保留现场，而不是继续删除数据库制造 WinError32。
- `test_application.py` 的手工 worker 纳入同一失败路径清理，等待/join 改为 10 秒；`test_backup_restore.py` 已有 finally 停止语义不变，2 秒事件等待与 6 秒 join 提高到有界 10 秒，防止高负载下的下一处短超时。
- 定向结果为 **83 tests，OK（4.808s）**。另有故意失败探针验证“断言失败时 tearDown 仍回收线程”，结果为预期一个故意失败、零 tearDown errors、`alive_after_teardown=0`；该探针不计为产品通过或失败。
- 最终桌面全套为 **235 tests，OK（19.090s）**，日志为 `thread-reliability-final-desktop.log`；actionlint 1.7.7 对全部 workflow 无诊断，`compileall` 和 `git diff --check` 通过。

以上云端结果只属于 `d3e83c`。本次可靠性修复的新提交仍只在本地，**未推送，因而修复后 HEAD 的 GitHub Actions 尚未运行**；不能提前继承 portable、Workbench 或 UI 100% 成功，也不能宣称 150% 已云端恢复。
