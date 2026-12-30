# Issue #8 验证记录

验证日期：2026-12-29。分支为 `issue/8-backup-restore`，基线为 `27b7cc47947abbe29c6fa01e70000dab9b31dd55`。已逐一确认 #2/#3/#4/#5/#6/#7 的提示提交均为该基线祖先。本记录只覆盖桌面版本机备份、恢复、彻底删除、诊断导出及其 GUI/CLI 接线，不宣称当前工作树已经运行 Windows 云端、真实 Windows 凭据或真实 PyInstaller 打包验收。

## Interface 与备份契约

- 唯一业务主 seam 是 `DesktopApplication`：`create_backup()`、`verify_backup()`、`restore_backup()`、`delete_all_data()` 和既有 `export_diagnostics()`。GUI 与 CLI 只负责路径选择、确认和结果展示，不自行拼接 ZIP、SQLite 或目录删除操作。
- 内部实现位于 `data_protection.py`。备份 ZIP 只有 `manifest.json`、`config.json`、`bids.db` 三项；清单不记录用户目录、凭据命名空间或目标名，只记录格式版本、创建时间、应用版本、两个载荷的大小/SHA-256、`contains_credentials=false` 和 `requires_reauthorization=true`。
- 数据库通过 SQLite Backup API 生成一致性快照，不使用可能遗漏 WAL 的普通文件复制。普通配置必须实际存在且为非空对象；缺失、`{}` 或剥离秘密后为空的配置均拒绝发布。配置在归档前移除所有秘密字段及 `_credential_refs`，并对复制到自由文本中的已知秘密和认证形式执行同一遮蔽规则。
- 创建后从暂存 ZIP 重新读取全部成员，验证固定成员集合、无重复/加密项、清单结构、大小、SHA-256、普通配置无秘密、真实 SQLite `integrity_check` 和公告表。即使篡改者同步重算清单哈希，秘密字段、凭据引用、未遮蔽认证材料或损坏数据库仍会被拒绝。只有验证通过才发布目标文件；已存在目标不直接覆盖。
- GUI/CLI 对同目录已有配置使用一致选择：现有 JSON 优先，否则现有 YAML；显式 `--config`/`config_file` 不变。默认入口测试不使用注入 application，覆盖 GUI JSON 经默认 CLI 备份、恢复和重启读取。
- 恢复确认与删除确认分离。恢复未传 `confirmed=True` 时只返回 `confirmation_required`；彻底删除必须向独立 Interface 传入完整短语 `彻底删除桌面数据`。
- 恢复不会复制、重绑定或删除 Windows 凭据。为检查自由文本中的已知秘密，验证/恢复会尝试经 `load_config()` 读取当前实例引用；凭据缺失或读取失败时不阻塞无秘密备份恢复，也不回退读取/写入明文。恢复后的普通文件没有旧 `_credential_refs`，因此重启不会错误复用目标机器旧秘密；用户重新输入并保存后，秘密才重新进入当前实例的凭据 Adapter。

## 验收项逐项对照

| # | Issue #8 验收项 | 状态与证据 |
| --- | --- | --- |
| 1 | 从桌面 Module 创建并验证包含普通配置和数据库的本机备份 | **通过。** `test_create_and_verify_backup_contains_consistent_data_but_no_credentials` 使用真实临时目录/SQLite、确定性采集 Adapter 和一条公告，创建后独立验证并确认公告数、主题和普通 AI 筛选标准。SQLite Backup API 包含 WAL 中已提交结果。 |
| 2 | 备份及清单不包含 Windows 凭据或认证材料 | **通过（隔离 Adapter 与归档内容检查）。** 同一测试逐项检查三个解压载荷不含隔离 AI 秘密及其 Base64 形式；普通配置没有 `api_key` 或 `_credential_refs`。`test_verifier_rejects_auth_fields_even_when_tampered_hashes_are_recomputed` 证明重算哈希也不能让认证字段通过。测试不读取真实用户或 Windows 凭据。 |
| 3 | 恢复明确确认、保护现有数据，失败不留下不可恢复的部分覆盖 | **通过（确定性文件系统故障路径）。** `test_restore_requires_confirmation_and_restart_sees_only_backup_data` 验证未确认时配置/数据库/凭据字节与值不变；`test_restore_failure_after_config_replace_rolls_back_database_config_and_credentials` 在普通配置已替换后令首次数据库替换失败，随后通过公共读取和历史 Interface 验证配置、当前公告及秘密均回滚，并在故障解除后重试成功。`test_rollback_failure_retains_recoverable_originals_and_never_claims_success` 让数据库替换生效后抛错、回滚再次失败，确认保留原配置/数据库保护副本且可手工恢复，不误报成功；`test_failure_before_any_replace_says_untouched_not_rolled_back` 区分尚未替换与已回滚。 |
| 4 | 恢复后重启看到公告和普通设置，按说明重新授权秘密 | **通过。** 上述恢复测试关闭并重建 `DesktopApplication`，重启后只看到备份公告及原关键词、主题、AI 筛选标准；新秘密库为空。`test_yaml_restore_restarts_without_old_refs_and_allows_explicit_reauthorization` 额外覆盖 CLI YAML、无旧引用，以及用户明确重新输入秘密后的 Adapter 写入和无明文重启读取。 |
| 5 | 彻底删除独立明确确认，只作用选定桌面数据目录 | **通过。** `test_delete_all_data_requires_separate_phrase_and_touches_only_selected_home` 覆盖空值、错误短语、正确短语、日志和嵌套文件删除、目录外备份保留、另一桌面上下文逐文件 SHA-256 不变，以及两个隔离秘密库均不被操作。活动配置/数据库/日志越界、用户主目录、程序目录/其上级、共享 `runtime`、工作台/历史 Web 及安装共享上级均有拒绝测试。`test_partial_delete_failure_is_honest_and_does_not_touch_other_context` 验证递归删除部分执行后明确报告，不误称完整恢复。GUI 测试还在 Module 删除前断言指向数据目录的常驻 FileHandler 已全部关闭。 |
| 6 | 诊断导出遵循秘密遮蔽，默认不自动清历史 | **通过。** 既有 `test_diagnostic_export_and_log_text_mask_secrets_and_derived_authentication_material` 继续通过；新增 GUI/CLI 测试实际导出并检查秘密遮蔽，导出前后历史均为 1 条。备份、验证、更新检查也不调用历史清理。 |
| 7 | 主 Interface 覆盖有效备份、损坏、恢复失败、删除确认和重启 | **通过。** `test_backup_restore.py` 从 `DesktopApplication` 覆盖全部五类；损坏用例同时验证归档和确认恢复均被拒绝且现有数据不变。测试不依赖私有 SQL 业务入口或真实私人数据。 |

## GUI、CLI 与兼容边界

- GUI「数据管理 → 创建并验证备份 / 验证并恢复备份 / 导出诊断 / 彻底删除数据」均有真实 Tk 菜单测试。恢复弹窗说明替换范围、失败回滚、重启和重新授权；成功后停止应用/托盘、关闭本目录文件日志并销毁旧窗口，防止恢复前内存值再次保存。删除使用显示完整选定路径的独立短语输入，不匹配时不关闭窗口或日志；正确确认后先释放 Windows 会占用的日志句柄，再调用 Module，成功后才销毁窗口。
- CLI `--backup`、`--verify-backup`、`--restore-backup [--yes]`、`--delete-all-data <完整短语>` 和 `--export-diagnostics` 都由真实临时应用执行。每个动作单独执行，不能和采集、历史、迁移或其他数据保护动作组合；`--yes` 不能替代删除短语。
- 安装旧目录仍只读：可以创建秘密-free 完整备份，但恢复和彻底删除继续受 `migration_required` 闸门保护。非空 WAL 的备份和历史/来源查询一样在连接前停止，不在旧目录创建 SHM，也不发布不完整 ZIP。
- 便携包入口的静态导入图新增 `application → data_protection` 断言；既有 #2 单次采集/重启、#3 包内容规则、#4 路径优先级、#5 来源状态、#6 更新四态和 #7 凭据迁移/回滚测试均随完整桌面套件运行。
- 本机恢复事务覆盖可捕获的文件系统/SQLite错误，不宣称两个文件与 Windows 凭据库之间存在可抵抗硬断电的分布式原子事务。删除先在同文件系统隔离目录，再递归删除；递归删除失败会如实报告剩余数据位置或部分删除，不宣称失败的彻底删除已经完整回滚。

## TDD 红绿记录

| 切片 | 首次失败 | 修复结果 |
| --- | --- | --- |
| 创建与验证 | `DesktopApplication.create_backup` 不存在 | 真实 SQLite 快照、无秘密配置、清单和独立验证通过 |
| 恢复与重启 | `restore_backup` 不存在 | 未确认不变；确认后保护、替换、校验和重启读取通过 |
| 中途恢复失败 | 首次夹具关键词不匹配，当前公告本为 0；修正夹具后保持业务断言 | 数据库替换故障后配置、公告和秘密均回滚，可直接重试 |
| 删除 | `delete_all_data` 不存在 | 独立短语、目录限定和其他上下文不变通过 |
| 严格秘密验证 | 含未知秘密字段且重算哈希的归档曾被接受 | 校验不再把“静默清洗后的配置”当作原件，秘密字段/引用直接拒绝 |
| 备份路径碰撞 | 备份保存到数据库所在目录时固定暂存名碰撞 `bids.db` | 改用同目录独占临时文件，源数据库和公告保持可读 |
| CLI | 新参数首次由 argparse 拒绝 | 创建、验证、诊断、恢复确认和删除确认均通过 Module |
| GUI | 真实 Tk 找不到“数据管理”菜单 | 四个菜单项、确认、遮蔽、历史和目录范围均通过 |

## 实际执行的确定性测试

基线首次直接运行时，环境已有的 `DISPLAY=localhost:10.0` 不可连接，4 个既有 Tk 用例报错；这不是业务失败，也未计为通过。改用 Xvfb 后，基线 **114 tests，OK**。

当前工作树最终完整命令：

```bash
PYTHONWARNINGS='error::ResourceWarning' xvfb-run -a \
  python -m unittest discover -s apps/desktop/tests -v
```

实际结果：两次完整运行均为 **125 tests，OK**，分别耗时 15.573s 和 9.705s。修复独立审查发现后曾通过 135 项；定点残留收口后的最终结果为 **137 tests，OK（10.952s）**，包括 21 项备份/恢复/删除/CLI 主 Interface 测试、2 项真实 Tk 数据管理测试及全部既有桌面回归。此前预审查结果为 125 项通过。所有秘密均为进程内隔离 Adapter 值；无实时网站、付费 AI、通知、真实用户配置或 Windows 凭据访问。Xvfb 结果只证明 Linux 功能，不是 Windows 100%/150% 或打包黑盒证据。

仓库根目录既有回归使用已安装工作台依赖的隔离 Python 3.12 环境执行：

```bash
python -m unittest discover -s tests -q
```

第一次后台执行受我设置的 120 秒上限终止（SIGTERM），未计为通过；以 10 分钟上限完整重跑后实际为 **215 tests，OK（176.705s）**。输出仅有 FastAPI TestClient 的 StarletteDeprecationWarning。本票未修改工作台或历史 Web。

独立审查：主 reviewer 因模型不可用未执行；fallback 首次只能确认环境阻塞，提供精确快照后完成实质 Spec 审查并提出 B-1/B-2/B-3。修复后同一 fallback 仅作定点复核，确认原实现阻塞项全部 closed、代码层面无剩余阻塞。其附带的 R-1/R-2/R-3 随后由主实现补测试并修复；没有重复发起整批审查，也没有让未复跑测试的 reviewer 代替最终测试证据。

## 独立审查发现与闭环

| 发现 | 修复与可执行证据 |
| --- | --- |
| B-1：GUI JSON 与 CLI YAML 分叉，可能空备份/恢复不到另一入口 | `paths.prefer_existing_config_file()` 统一现有文件选择；默认 CLI 真实入口测试验证 JSON 备份/恢复/重启。缺失与空配置测试确保不发布空归档。 |
| B-2：Windows 常驻日志 FileHandler 阻碍彻底删除 | GUI 仅关闭路径匹配的 FileHandler后才调用删除，成功后再停止应用/托盘；真实 Tk 测试在 Module 入口断言句柄已关闭。当前仍未运行 Windows 云端，不宣称 Windows 实测通过。 |
| B-3：失败与越界只有实现声明 | 新增回滚失败保护副本、替换前失败、部分删除、活动文件越界、共享/用户/程序目录、额外/重复/加密成员及运行中恢复/删除测试。 |
| N-1：恢复后旧 GUI 内存可能回写 | 恢复成功即关闭旧窗口并停止应用，要求重新启动。 |
| N-2：尚未替换却声称已回滚 | 分离替换前“现有数据未改动”与替换后的回滚消息，并保留安全故障类型。 |
| N-3：新进程秘密集合为空 | 验证/恢复前通过同一 `load_config()` 装入已知秘密；新实例自由文本秘密测试通过。凭据不可用或旧配置语法错误不妨碍严格结构校验后的无秘密恢复。 |
| N-4：显式共享上级目录可能扩大删除范围 | 拒绝程序祖先、共享 runtime、工作台/历史 Web 和安装共享上级；测试哨兵不变。 |
| R-1：凭据缺失会阻塞恢复 | 容错当前凭据/配置读取失败，但不回退明文、不导入秘密；`test_missing_current_credentials_do_not_block_secret_free_restore` 验证恢复成功且秘密库为空。 |
| R-2：错误删除短语/Module 拒绝导致日志与托盘降级 | 短语先在 GUI 校验；Module 拒绝或失败时重开唯一数据日志，应用/托盘仅成功后停止。真实 Tk 测试覆盖错误短语、确认后拒绝和最终删除。 |
| R-3：双文件并存优先级及凭据命名空间变化 | `test_both_json_and_yaml_use_documented_json_priority_and_yaml_fallback` 明确 JSON 优先及 JSON 删除后的 YAML 回退；README 说明旧 YAML 可显式 `--config`，切换格式可能需重新授权。 |

未扩大处理的非阻塞建议：短秘密的数据库字节扫描保持保守（可能误拒而不泄密）；备份目标已存在时选择新文件名；大库操作仍为同步本机流程；秘密语义的字段名始终按 #7 规则剥离；SQLite 备份包含所有表，但独立验证只强制公告表及完整性。恢复后来源状态随数据库恢复，重启测试另核验 `verified_count=1`。

## 本地 integration/#13 合并与交互审计

#8 提交 `7a891f1abe2d713bcebbd1bdb5905066228be3c9` 后，以普通 merge 合入本地 `integration/desktop-1.8.0` 的 `43adfaa935cb20ef1f52c17f471209493303f31a`，没有 reset、rebase 或推送。冲突解决同时保留 #8/#13 portable 触发分支、数据保护 CLI 和只读 `--tray-dependencies`，并禁止两类动作互相组合。

自动合并后的实际红绿与修复：

| 交互缺陷 | 红灯与修复 |
| --- | --- |
| #13 删除 GUI `monitor_thread`，#8 忙碌检查仍引用它 | 合并后两个真实 Tk 数据保护用例均失败；改为 Module `lifecycle_status()["busy"]`，恢复/删除入口重新通过。 |
| 持续监控两轮之间 `_running=false`，原恢复/删除只检查运行中的 Adapter | `test_continuous_monitoring_wait_blocks_restore_and_delete` 对 restore/delete 均先失败；Module 现在同时检查 `_running`、`_single_pending` 和 `_monitoring`，配置/数据库保持不变。 |
| #8 直接销毁窗口会绕过 #13 的 `_closing`、周期回调取消和线程安全队列 | 恢复/删除成功统一进入 `_quit_app()`；真实 Tk 测试在销毁前断言 `_closing=true` 且数据目录 FileHandler 已关闭。正常退出、恢复后重启和彻底删除共用同一日志释放路径。 |
| 损坏 YAML 的关闭偏好异常可能把认证材料送入生命周期诊断 | 注入含秘密的 YAML 异常先复现泄漏；`lifecycle_status()` 现在经同一 `redact_sensitive()` 遮蔽，损坏配置仍不能阻止关闭。 |

合并后完整桌面套件为 **164 tests，OK（13.419s）**，`ResourceWarning=error`。其中包含全部 #8 数据保护、#13 生命周期/自启动、更新、凭据、路径和便携包回归。

相关真实 Tk 功能黑盒：

| 入口 | 实际结果与边界 |
| --- | --- |
| `windows_lifecycle_smoke --scale 100 --functional-only` | `status=passed`；10 个操作、5 张截图，`tk_scaling=1.3320222877745`，返回时剩余线程 `[]`；证据 `/tmp/opencode/issue8-merge-lifecycle-100/`。 |
| 同入口 `--scale 150` | `status=passed`；10 个操作、5 张截图，`tk_scaling=1.9980334316617503`，返回时剩余线程 `[]`；证据 `/tmp/opencode/issue8-merge-lifecycle-150/`。 |
| `windows_gui_smoke --scale 100 --functional-only` | `status=passed`；18 个操作、16 张截图，覆盖更新、凭据、来源、异常恢复和历史；证据 `/tmp/opencode/issue8-merge-core-gui-100/`。 |

三者均为 Linux/Xvfb 功能证据，`windows_acceptance=not_run_functional_only`，不代表 Windows 托盘、HKCU、DPI 或打包 exe 已验收。#13 文档中历史 Windows 150% 驳回也不能由这些本地结果解除。actionlint 1.7.12 已对合并后的全部 workflow 再次执行且无诊断。

## 本地 integration/#9 再合并

在 #13 合并 HEAD `dad2764d3151926608e28657d3c0ad4a11420397` 上，再以普通 merge 合入主工作区实际 integration HEAD `c51fb710ada2e9b91d803f12b13cd76b575efc0a`。没有 reset、rebase 或推送。冲突仅涉及 portable 触发分支及断言，最终同时保留 #8、#9、#13；AI 配置、秘密 Adapter、自启动、更新和生命周期代码自动合并后逐项复核。

新增 `test_ai_acknowledged_criteria_survive_backup_restore_without_api_key` 作为 #9×#8 主 Interface 回归：

- 先在 AI 关闭时以真实 SQLite 生成公告，再以显式确认保存启用的 AI 端点、模型、完整自定义标准和隔离 API Key；全程无真实 AI 请求。
- ZIP 的配置载荷保留完整标准和 `transparency_acknowledgement`，但不含 `api_key`/`_credential_refs`；所有归档载荷均不含隔离秘密。
- 在恢复前故意改成另一套标准和主题，恢复并新建 Module 后，原标准、主题、公告和确认摘要均恢复，新秘密库为空。
- 确认摘要绑定端点、模型和标准而不绑定 API Key，因此重新输入秘密不需要伪造另一套确认；保存后秘密只进入新的隔离 Adapter，普通文件不含新旧秘密，两个 AI Adapter 的请求记录均为空。

合并后最终桌面全套为 **182 tests，OK（13.145s）**，`ResourceWarning=error`，覆盖全部 #8 数据保护、#9 AI 透明性、#13 生命周期、自启动、更新、凭据、路径及便携回归。

相关 Tk 功能：

| 入口 | 实际结果 |
| --- | --- |
| `windows_gui_smoke --scale 100 --functional-only` | `status=passed`；21 个操作、20 张截图、4 次确定性更新检查；覆盖 AI 标准编辑、首次确认、模型列表/测试费用确认、更新、凭据、来源和历史。证据 `/tmp/opencode/issue8-merge9-core-gui-100/`。 |
| `windows_lifecycle_smoke --scale 100 --functional-only` | `status=passed`；10 个操作、5 张截图，剩余线程 `[]`。证据 `/tmp/opencode/issue8-merge9-lifecycle-100/`。 |
| 同入口 `--scale 150` | `status=passed`；10 个操作、5 张截图，剩余线程 `[]`。证据 `/tmp/opencode/issue8-merge9-lifecycle-150/`。 |

这些结果均为 Linux/Xvfb，`windows_acceptance=not_run_functional_only`。真实 AI/付费请求、Windows GUI/DPI/HKCU/托盘和当前合并提交的便携包黑盒均未运行。actionlint 1.7.12 已对最终全部 workflow 再次通过。

## Windows 云端 323f973 失败反馈与路径修复

以下为本票真实云端反馈，不能由本地绿色结果覆盖或改写：

| Run | 实际结果与范围 |
| --- | --- |
| UI [52533102666](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52533102666) | **失败。** `323f97329d0874cdb42a194fac20132df8fe843b`；100% job `162531368560` 和 150% job `162531368383` 各有 6 个失败。两档均在桌面测试步骤停止，真实凭据、DPI、GUI 和生命周期步骤随后跳过。 |
| Portable [52533102671](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52533102671) | **失败。** 同一提交；job `162531367928` 的桌面测试有同样 6 个失败。PyInstaller 构建和打包 exe 验收未执行，因此既不能把该 run 写成打包缺陷，也不能写成打包通过。 |
| Workbench [52533102778](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52533102778) | **成功。** job `162531368428` 全部步骤成功；只证明工作台自身，不抵消桌面失败。 |

云端提交和本地合并前 HEAD `017a687` 的 tree 均为 `ad381711302ccd5d7a769e5dea5e37b6502ad3f1`，所以失败对象与本地修复源文件一致。六个失败及修复逐项如下：

| 云端失败 | 根因与修复 |
| --- | --- |
| `test_both_json_and_yaml_use_documented_json_priority_and_yaml_fallback` 的 JSON 路径比较 | 预期值来自 8.3 别名，实际配置路径已展开。改用 `samefile()` 验证真实文件身份；CLI 输出仍核对完整 `resolve()` 路径；JSON 内容、YAML 回退及配置读取断言不削弱。 |
| `test_default_cli_and_gui_share_existing_config_for_backup_and_restore` 的默认文件比较 | 初启和重启预期均改为规范化绝对路径；备份配置、恢复公告、关键词和 AI 普通设置的原断言全部保留。 |
| `test_delete_refuses_project_ancestors_and_shared_runtime_parent` 两个子用例未抛错 | `project_root()` 返回路径未与已 resolve 的 home 使用同一规范形式，导致祖先集合比较被 8.3 别名绕过。现在项目根、安装根及派生上下文先统一规范化，再计算 forbidden/ancestor 集合。 |
| `test_delete_refuses_active_files_outside_home_and_shared_program_or_user_roots` 进入删除后才报部分恢复 | 活动配置、数据库、日志和 home 均在任何移动/删除前 resolve 并完成成员校验；共享目录、用户/程序目录也在同一前置阶段失败。测试额外断言拒绝时 `os.replace` 与 `shutil.rmtree` 均未调用。 |
| GUI 删除确认 prompt 的路径包含断言 | 预期 home 改为 `resolve()`，仍逐字核对提示中包含完整选定目录，不改成模糊匹配。 |
| 部分删除文案 | 递归删除失败时明确写成“剩余目录已移回，已删除项目无法恢复；**这不是完整恢复**”，不把回收剩余内容描述成原子回滚。 |

新增 `test_delete_guards_normalize_windows_aliases_before_any_move` 用可控 `Path.resolve()` 别名映射模拟 Windows 8.3，覆盖项目上级与共享 runtime 两种布局。修复前两种均在进入删除后产生与云端相同的部分恢复错误；修复后均前置拒绝，且未调用移动或递归删除，其他上下文哨兵内容不变。

本反馈修复后的本地完整桌面结果为 **183 tests，OK（12.733s）**，`ResourceWarning=error`；actionlint 1.7.12 对全部 workflow 无诊断。该本地结果不是新提交的 Windows 复验，只有新云端 run 成功才能关闭上述失败边界。

## 明确未运行 / 不宣称

- 当前工作树没有推送，因此当前 HEAD 的 GitHub Actions 均**未运行**；没有本票提交对应的 Windows UI、Windows Credential Manager 或 portable run/job/artifact。
- 未执行真实 Windows PyInstaller 构建或打包 exe 的备份/恢复黑盒操作。静态导入图和打包命令测试通过不等于该云端验收。后续获准推送时沿用现有 `desktop-windows-ui.yml` 与 `desktop-windows-portable.yml`，不得把本地 Xvfb 日志改名为 Windows 证据。
- 未读取或写入真实 Windows 凭据管理器。本票使用隔离 Adapter；#7 既有真实 Cred* 证据只属于其原提交，不能转移为当前工作树通过。
- 团队工作台根目录套件已在本地完成 215 项回归，但没有当前提交的云端 Workbench 结果。桌面删除范围另由独立目录和逐文件哈希证明其他上下文不受影响。
- 未执行真实公告网站、AI、邮件、短信、语音或 PushPlus 操作；确定性 Adapter 的结果不冒充外部服务证据。
