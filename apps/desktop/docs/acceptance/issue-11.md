# Issue #11：保留 AI 相关、已筛除和待复核公告

验证日期：2026-12-30。分支为 `issue/11-ai-review-states`，基准为 `f07674fd6bfc903444e3d03b10ad76c951097b66`；该基准包含 #2–#10 与 #13。本票只实现 AI 三态追溯、纠正、有界复核和旧待复核迁移，不扩展 #12 的渠道支持声明或真实渠道验证。

## Interface 与实现边界

业务主 seam 仍为 `DesktopApplication`：

- `run_once()` 将 AI 启用后的关键词命中分别保存为 `relevant` / `rejected` / `pending`，对应“AI 相关公告 / 已筛除公告 / 待复核公告”。公告主表保存判定理由、复核轮次、下次复核时间、人工纠正理由及纠正时间；AI 未启用保存 `ai_state=NULL`，不伪造三态。
- `query_history(ai_state=...)`、`export_history()` 和 `ai_review_status()` 提供分态查询、CSV 和只读计数。旧 schema 在迁移前仍可读取普通历史，不能凭旧记录反推一个 AI 状态。
- `correct_ai_rejection(url, correction_reason=...)` 只允许已筛除 → AI 相关，保留原 AI 理由并另存人工理由。重复纠正返回 `already_relevant`，不重新发送。首次纠正后的正常通知继续使用 #10 的共享 `NotificationService` 和逐目标账本。
- `retry_ai_pending(urls=None, stop_event=None)` 只执行一轮显式复核，可在待复核来源已经下线时工作；自动复核最多 3 轮，间隔 60 秒，耗尽后不再自动请求。显式操作可开启新的有界预算，停止令牌会中断 Guard 的退避等待和后续公告。
- `migrate_ai_review_states(confirmed=False)` 未确认时不写库；确认后快照真实 SQLite，在暂存副本增补字段并迁移已有 `ai_pending`，验证公告身份、理由、完整性和既有 deliveries 不变后原子替换。发布后验证失败会恢复备份。迁移本身不调用 AI 或通知，也不删除旧旁表。
- `Storage.get_unnotified()` 只选无 AI 判定的关键词结果或 AI 相关公告；已筛除、待复核不会进入通知账本。无 AI 判定的原关键词通知流程保持，历史与 CSV 不把“待复核/已筛除”写成“已提交/已送达”。
- GUI 历史页和 CLI 均只调用上述 Module。GUI 增加 AI 状态筛选、状态/理由列、选中详情、纠正、显式重试和停止；CLI 增加 `--history-ai-state`、`--correct-ai`、`--retry-ai`、`--migrate-ai-review`。#9 的显式端点、完整外发披露和确认摘要未改变。

## 验收项逐项证据

| # | 验收项 | 实现与确定性证据 |
| --- | --- | --- |
| 1 | 三态在模型、主 Interface 和 GUI 明确区分 | `test_three_states_survive_restart_and_only_relevant_enters_notification_ledger` 在一次真实临时 SQLite 运行中查询三种状态、理由、分态筛选和重启保留。`test_history_distinguishes_states_and_buttons_use_the_main_interface` 用真实 Tk 检查三态、理由和筛选。 |
| 2 | 相关正常通知；筛除保留理由、默认不通知且可复查 | 同一测试的通知 Adapter 只收到相关公告，账本也只有该 unique_id。`test_pending_to_rejected_retains_reason_and_never_notifies` 覆盖待复核 → 已筛除、中文通知语义和 CSV 理由，且通知/账本均为零。 |
| 3 | 用户纠正尊重通知开关与既有账本，不重复 | `test_user_correction_preserves_reason_respects_switch_and_deduplicates_ledger` 先验证关闭时零请求，再开启并纠正；两条已纠正公告各提交一次，重复纠正与重启均不增加请求或 attempts。原筛除理由与人工理由分别保留。 |
| 4 | 待复核保留原因，有界、可停止，无紧密循环/无限即时费用 | `test_pending_retry_is_delayed_bounded_and_explicitly_restartable` 验证退避前零请求、最多三轮、预算耗尽后零自动请求、预停止零请求及显式新预算。`test_network_backoff_is_stoppable_without_a_tight_retry_loop` 在首次网络异常时停止，实际只产生一次 Adapter 请求并保存停止原因。 |
| 5 | AI 未启用不伪造三态，关键词流程保持 | `test_disabled_ai_has_no_phantom_state_and_keyword_notification_is_unchanged` 验证 `ai_state=None`、“无 AI 判定”、零 AI 请求及关键词公告正常进入账本；#9 原有精确外发测试继续通过。 |
| 6 | 旧待复核迁移不重复公告/通知，历史未入库筛除不伪称恢复 | `test_legacy_pending_migration_preserves_identity_ledger_and_recovery_truth` 使用“仅旁表 + 已有公告/已提交账本”的真实旧库，验证确认前不改库、迁移只新增一条、重启身份/理由不变、账本 attempts 不变；人工复核后只补发从未通知的一条。返回和 GUI 均明确“过去未入库筛除无法恢复”。 |
| 7 | 主 Interface 覆盖转换、纠正、重试、通知、重启和迁移 | 上述九项主 Interface 测试覆盖 pending → relevant/rejected、rejected → relevant、停止、通知开关、重启去重及迁移。`test_migration_rollback_and_reuse_count_include_only_actual_pending_duplicates` 另验证发布后失败恢复、无 AI 旧公告保留和准确迁移计数；CLI 测试实际执行历史、分态、纠正、重试与迁移入口。 |
| 8 | 中文相关页面在 Windows 100%/150% 验收 | **脚本已接线，真实 Windows 本提交尚未运行。** 共享 `windows_gui_smoke.py` 实际启用 AI、生成三态、读取可见理由、点击纠正和重试，检查公告总数不增长并上传前后 JSON/PNG。Linux/Xvfb 两档只记 `not_run_functional_only`，不能替代 Windows 96/144 DPI 证据。 |

## 红绿与缺陷复现记录

原始输出保存在 `/tmp/opencode/issue-11/`。关键切片包括：

1. `red-1-three-states.log`：旧实现只入库 1 条相关公告；随后三态、查询、通知过滤和重启去通过。
2. `red-2-correction.log` / `red-3-retry.log`：主 Interface 原无纠正/显式重试；随后开关、账本、退避、预算和停止行为通过。
3. `red-4-migration.log`：原无迁移 Interface；随后真实旧库确认、备份、身份和账本保留通过。
4. `red-5-disabled-and-export.log`：CSV 原缺 AI 状态与理由；补齐导出字段后通过，AI 关闭行为同时留回归。
5. `red-6-gui.log` / `red-7-gui-migration.log`：历史页原无三态和纠正/重试，启动也无旧待复核迁移；真实 Tk 操作随后通过。
6. `red-8-cli-and-status.log`：CLI 原不显示三态，旧库状态诊断还存在字段读取错误；修复并经实际 CLI 操作验证。
7. `red-9-migration-rollback.log`：补齐通知筛选与发布后回滚；SQLite 快照恢复不采用文件字节全等的错误断言，而由公共 Interface 验证数据语义。
8. `red-11-workflow.log`：便携 workflow 原缺本分支；加入后 actionlint 无诊断。

## 本轮实际测试

隔离 Python 3.12，全部桌面测试以真实临时 SQLite/文件系统和确定性 Adapter 执行，并将 `ResourceWarning` 升为错误：

```bash
PYTHONWARNINGS='error::ResourceWarning' xvfb-run -a \
  /tmp/opencode/bidmonitor-desktop-venv/bin/python \
  -m unittest discover -s apps/desktop/tests -v
```

最终结果：**Ran 215 tests，OK**。包含本票 9 项主 Interface/CLI 测试、2 项真实 Tk 测试及全部既有桌面回归。没有真实 AI、实时公告网站、邮件、短信、语音、PushPlus 或私人凭据访问。

共享真实 Tk 冒烟在 100/150 两个 `--functional-only` 运行中均为 `status=passed`，各 **24 个操作检查点、24 张 PNG**；证据位于 `/tmp/opencode/issue-11/functional-100/` 与 `functional-150/`。两档都明确写入 `windows_acceptance=not_run_functional_only`。已查看 150 功能截图，中文三态、理由、筛选和操作按钮可读可达；这仍不是 Windows DPI 验收。

另已完成：桌面源码/测试 `compileall`、两个 desktop workflow 的 actionlint、`git diff --check`，均退出码 0。

## 独立审查

主 reviewer 因 `zai/glm-5.4` 不可用而未执行。`reviewer-fallback` 首次因无 shell 和 worktree 权限无法读取；按既有项目方式在 `.git/issue11-review/` 提供完整 tracked/untracked diff、当前文件、Issue 正文和测试证据后，同一会话又返回 `insufficient balance (1008)`。因此**独立 Spec 审查未完成，没有独立 finding，也没有独立通过结论**；本票不把实现者自检冒充独立审查，不继续重复派发整批审查。审查快照不进入提交。

## 未运行与证据边界

- 本票只提交、不推送，因此最终 HEAD 的 GitHub Actions **未运行**；没有可报告的云端 run、job 或 artifact。
- 中文 Windows 100% / 150% 的真实 Tk、96/144 DPI 和截图验收 **未运行**。Xvfb 两档功能结果不能写成 Windows 通过。
- Windows 便携包构建、打包后 GUI、Windows 凭据集成与根目录工作台套件 **本票未运行**；没有修改工作台代码，不能以桌面结果替代这些检查。
- 真实或付费 AI、第三方通知和真实送达回执 **未执行**；本票不据此新增任何渠道支持声明，#12 不在范围内。
