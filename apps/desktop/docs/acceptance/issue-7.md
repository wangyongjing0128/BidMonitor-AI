# Issue #7 验证记录

验证日期：2026-12-29。基线为 `e9e8130`（已包含 #2、#4、#5），分支为 `issue/7-credential-manager`。本记录只覆盖桌面秘密配置、旧明文迁移、恢复与遮蔽；不宣称 Windows 云端步骤已经运行，也不把 Linux/Xvfb 或内存 Adapter 当作 Windows 凭据集成证据。

## Interface 与 Adapter 契约

- 业务主 seam 仍是 `DesktopApplication`。`save_config()` 统一接收 GUI/CLI 的有效配置，在 Module 内分离秘密；`load_config()` 和运行快照通过同一 Module 取回有效值。GUI 新增“保存 AI 配置”入口，实际调用 `application.save_config()`，没有直接写 JSON 或绕过 Module。
- 生产凭据 Adapter 为 `WindowsCredentialStore`，使用当前 Windows 用户的 `CredWriteW`、`CredReadW`、`CredDeleteW` 和 `CRED_TYPE_GENERIC`。目标命名空间由规范化后的完整配置文件路径哈希生成，不包含秘密或路径明文；同 home 的 GUI JSON 与 CLI YAML 也使用不同目标名，Windows 当前用户边界由 OS 提供。
- 主 Interface 测试注入进程内隔离 Adapter。生产配置仅保存 `_credential_refs` 的规范路径，不保存秘密值；调用者取得的配置副本不包含该内部簿记字段。
- 已覆盖 `ai.api_key`、各邮箱配置/联系人邮箱授权码、旧顶层邮箱及平铺联系人授权码、联系人/全局 PushPlus Token、企业微信 Webhook、短信与语音 AccessKey/SecretId/SecretKey。应用 ID、签名名称、模板、来源、主题、筛选标准和明确启用状态继续作为普通配置保留。
- 非 Windows 上保存新秘密会明确报告该平台原因，不会降级写明文。空值或移除配置只删除本实例拥有的对应凭据项，不枚举其他凭据。CLI 通过 `--migrate-credentials --yes` 显式同意；GUI 启动询问并保留“秘密凭据迁移”菜单，拒绝后可直接重试。

## 验收项对照

| # | 验收项 | 状态与证据 |
| --- | --- | --- |
| 1 | 新 AI Key、邮箱授权码和通知密钥进入当前用户凭据管理器，不进入普通配置 | **Interface 与 GUI 接线通过；真实 Windows 云端未运行。** `test_new_secrets_use_the_adapter_and_never_enter_ordinary_configuration` 覆盖全部字段、普通 JSON 无秘密、Module 重建读取。生产默认实现是上述 Windows Adapter。真实 Tk 冒烟通过输入框和保存按钮验证 GUI 经 Module 保存；使用隔离 Adapter，不作为 Windows 证据。 |
| 2 | 旧明文迁移前备份并取得同意，迁移后验证读取和清理 | **通过。** 未同意时配置字节、Adapter 和备份集合均不变。同意后先写无秘密普通配置备份，再执行凭据事务；通过后经公共 `load_config()` 逐项验证，并确认旧普通配置不再含秘密。JSON、CLI YAML、便携旧目录及安装数据目录均有覆盖。 |
| 3 | 失败可恢复、明确提示，绝不静默回退明文写入 | **通过（确定性故障路径）。** 覆盖首次保存失败不生成配置、中途写入失败回滚、写/删已生效后抛错回滚、配置替换已生效后抛错恢复、旧配置清理后读取失败恢复、备份失败阻止全部迁移、故障解除后重试成功。回滚本身失败时明确报告“自动恢复未完成”，不误报已恢复。异常不包含 Adapter 异常携带的秘密。 |
| 4 | 非秘密、来源和明确启用状态迁移后不变 | **通过。** 测试逐项比较来源、内置来源选择、主题、AI 筛选标准、联系人开关、AI 开关及各通知开关；CLI YAML 的嵌套关键词和 crawler 设置也保留。#5 来源状态测试随全套件通过。 |
| 5 | 日志、异常文本和诊断导出遮蔽秘密及可推导认证材料 | **通过（确定性输出）。** `export_diagnostics()` 对配置、路径和自由文本递归遮蔽。日志处理覆盖原值、URL 编码、Base64、Bearer/Basic、SMTP AUTH、AccessKeyId 和 Signature；邮件、AI、短信、语音、PushPlus 异常/响应回显均有无网络回归。GUI 直接日志、队列和根 handler 使用同一遮蔽路径，界面不再展示 Token 首尾片段。 |
| 6 | 主 Interface 使用隔离 Adapter 覆盖新秘密、迁移、失败和恢复，不访问真实用户凭据 | **通过。** `test_credentials.py` 的 25 项测试只使用临时目录和实例私有内存 Adapter。4 项真实 Tk 测试覆盖同意、拒绝、拒绝后菜单重试及保存失败回滚，均注入同一隔离实现。 |
| 7 | Windows Adapter 独立集成验证；便携/安装普通备份不含秘密 | **备份部分通过；Windows 集成已接线但未运行。** `windows_credential_integration.py` 用 UUID 创建唯一命名空间，只写入、读取、删除本步骤拥有的 `ai.api_key`，最后验证不存在并清理；证据不记录秘密或目标名。工作流仅在 100% 矩阵执行一次并上传独立 artifact；另有 `if: always()` 的 `--cleanup-only` 幂等删除步骤，复用本 run 预分配的 UUID 命名空间。便携/安装备份由主 Interface 测试验证，#8 仍需覆盖完整便携/安装备份产品流程。 |

## 红绿记录

| 切片 | 首次红灯 | 收口 |
| --- | --- | --- |
| 新秘密 | `DesktopApplication` 不接受隔离 `credential_store` | 全部秘密经 Adapter，普通文件无值，重启读取通过 |
| 中途保存失败 | 原异常带出假秘密，先前写入未回滚 | 原配置/原凭据恢复，异常安全，重试成功 |
| 旧明文迁移 | 没有迁移 Interface | 同意、无秘密备份、读取验证、清理和状态保留通过 |
| 清理后读取失败 | 异常泄露秘密且配置已清理 | 事务恢复原文件和凭据，故障解除后重试成功 |
| GUI 保存 | 找不到“保存 AI 配置”按钮 | 真实 Tk 输入/点击、Module 读取和普通文件检查通过 |
| GUI/根日志 | 文件含假 Key 和派生签名 | 直接日志与 handler 均遮蔽 |
| 邮件/AI/PushPlus | 异常或响应原样回显秘密 | 本地 Adapter 输出、回调及返回原因均遮蔽 |
| 短信/语音 | 响应日志包含 AccessKeyId 和 Signature | 嵌套/转义响应中的认证材料也遮蔽 |
| 备份失败 | 仅抛出英文 OS 错误 | 明确中文备份失败，未开始迁移 |
| 自由文本备份 | 旧 note 中复制的秘密和签名进入备份 | 备份与当前普通配置中的秘密/派生材料均遮蔽，其余非秘密 note 内容保留 |
| 回滚失败真实性 | 上层误报“已恢复” | 独立恢复异常，明确“自动恢复未完成” |
| 审查 H1：当前尝试项 | Adapter 生效后抛错，该项未进入回滚 | 调用前登记 attempted；写、删已生效后抛错均恢复并读回验证 |
| 审查 H2：配置命名空间 | 同 home 的 JSON/YAML 会共享目标 | 以完整 config_file 派生命名空间，纯函数与 Application 接线均有测试 |
| 审查 M1：秘密别名/URL | 未知别名与嵌入式认证材料可漏入普通配置 | 后缀、驼峰、中文别名进入 Adapter；URL userinfo/明确认证参数写前拒绝，公开来源 code/key/page 不受误伤；当前配置与备份均按结构化值验证无旧秘密 |
| 审查 M2：根因提示 | 通用异常吞掉平台/缺项原因 | 保留经遮蔽的安全原因和具体非秘密引用 ID |
| 审查 M3：CI 残留 | 只有进程内 finally 清理 | 唯一命名空间进入 GITHUB_ENV，独立 always 清理，集成步骤 2 分钟超时 |
| 审查 L1：配置替换窗口 | replace 生效后抛错未恢复文件 | 写前记录尝试，失败后恢复原字节并校验 |
| 审查 L2：GUI 假成功 | 部分操作忽略保存失败 | 所有保存调用检查结果；UI/内存回滚，自启动尝试撤销系统修改 |
| 审查 L3：迁移重试 | CLI 无同意入口，GUI 拒绝后需重启 | CLI 显式 --yes 与 GUI 菜单重试均有回归 |
| 审查 L4：证据命令 | 测试日志未含 warning 设置 | 最终日志写入完整命令、环境和实际结果 |
| 复核 N1：公开来源 URL 误拦截 | code/key/page 被当成秘密，迁移与保存互锁 | 仅拦截 userinfo/明确认证参数及 AI 裸 key；公开来源保存和迁移均通过 |
| 复核 N2：裸子串误判 | 秘密等于键名或数字会永久阻止迁移 | 仅检查结构化字符串值；键名和数字不参与秘密残留判断 |
| 复核 N3：配置搬迁 | 绝对路径命名空间在数据迁移后不可达 | 记录为 #8 前置约束，要求受控重绑定，不宣称复制配置即可恢复凭据 |
| 复核 N4：返回副本/YAML 键 | 返回未遮蔽原文，YAML 数字键被字符串化 | 返回实际持久化有效副本；保留原键类型并测试重载一致 |
| 复核 N5：验收记录 | note 行与当前清理行为矛盾 | 文档与测试均明确秘密所在自由文本需同时清理 |
| 复核 N6：紧凑 AccessKey 别名 | 只遮蔽不入库会静默丢值 | accesskeyid/accesskeysecret 与其他强认证别名统一入库，保存后可读回 |
| 复核残留：长秘密键名 | 旧秘密作为 dict 键仍可能进入普通备份 | 长度 ≥8 的秘密同时检查和遮蔽键名；短值键名/数字误判保护继续通过 |

## 本轮实际执行

### 桌面确定性及真实 Tk 测试

在 Python 3.12.3 隔离环境、目标 worktree 上运行；`ResourceWarning` 提升为错误，Xvfb 使两个真实 Tk 同意/拒绝用例实际执行：

```bash
python -m unittest discover -s apps/desktop/tests -v
```

最终结果：**Ran 84 tests，OK**（3.052s）。其中包含 #2/#4/#5 既有回归、25 项凭据主 Interface 测试、4 项真实 Tk 测试、2 项命名空间/Adapter 接线测试及 5 项通知/AI 遮蔽测试。最终日志包含实际命令和 `PYTHONWARNINGS=error::ResourceWarning`。常规测试不访问实时网站、付费 AI、邮件、短信、语音或真实用户凭据。

真实 Tk 完整功能调试：

```bash
python -m apps.desktop.tests.windows_gui_smoke \
  --scale 100 --functional-only --timeout 60 --evidence-dir <隔离证据目录>
```

最终 `status=passed`、`windows_acceptance=not_run_functional_only`，10 个操作检查点和 10 张截图。覆盖 GUI 新 Key 保存、日志遮蔽、来源保存与 #5 状态、停止、异常恢复和历史可见性。证据目录为 `/tmp/opencode/issue7-gui-final-v4`；这是 Linux/Xvfb 功能证据，**不是 Windows 100% 缩放或 Windows 凭据验收**。

### 仓库既有回归

首次在桌面虚拟环境执行根目录套件时缺少 `fastapi`，产生 16 个导入错误，未计为通过。换用已安装工作台依赖的隔离 Python 3.12 环境后完整重跑：

```bash
python -m unittest discover -s tests -q
```

结果：**Ran 215 tests，OK**（184.059s）。未修改团队工作台或历史 Web 应用代码。

## 独立 Spec 审查与修复状态

主 reviewer 因余额不足未执行。fallback 初次受工具目录限制，未给出通过结论；提供指定 HEAD 的完整只读快照、diff 和实际日志后，fallback 完成了实质 Spec 审查。其 H1/H2、M1/M2/M3、L1/L2/L3/L4 已按上表补回归并修复。同一 fallback 已完成多轮定点收口，发现项 H1/H2、M1–M3、L1–L4、N1–N6 及长秘密键名残留均已补回归并修复。这里的记录不替代真实 Windows 运行；最终复核结论随本票回报给出。

## 明确未运行与后续边界

- 早期本地 HEAD 未运行云端检查；云端提交 `2b60d73` 的实际结果见下节。本次路径/触发修复的新 HEAD 尚未推送，不能把 `2b60d73` 的结果转移成新 HEAD 通过。
- 推送后应核对 `Desktop Windows UI smoke` 中 100% 矩阵的 `Verify the isolated current-user Windows Credential Manager Adapter` 和 `desktop-windows-credentials-*` artifact；模拟 Adapter 不得替代该证据。
- 未调用真实 AI、邮件、短信、语音或 PushPlus；所有相关测试只使用 mock 和无网络 Adapter。
- 本票只提供凭据迁移所需的无秘密普通配置备份。#8 的便携/安装完整备份、恢复和产物内容仍需独立验收。
- **#8 前置约束**：凭据目标绑定规范化配置文件绝对路径。便携/安装切换、数据目录迁移和备份恢复必须提供受控的凭据重绑定/重写步骤，或明确要求用户重新输入秘密；不能复制 `_credential_refs` 后宣称秘密已恢复。本次修复不改变命名空间规则，不引入另一套已发布命名空间。
- #4 的安装目录旧数据/冲突写闸门保持不变；这些状态不会因本票而自动执行秘密迁移，仍需先进入受控数据迁移流程。
- 正常异常路径（包括操作生效后抛错）均恢复并验证。若整个进程/机器被强制终止，文件系统与 Windows 凭据库之间不存在分布式原子事务，可能留下当前用户命名空间内的孤立项；本票不枚举私人凭据，也不谎称覆盖硬断电。CI 的常规失败/超时由独立 always 清理收口。

## 本地 integration 合并补充

- 本地合并提交 `64a3ebb364acba2f632f094d905f25e81d375944` 以 `71b9310`（#7）和 `6a389d0`（integration/#3）为双亲，未 reset、rebase 或推送。`application.py`、GUI、现有凭据测试无内容冲突；launcher、UI workflow 自动合并后逐项复核。
- #3 的真实 PyInstaller onedir、便携 ZIP/SHA-256/清单、黑盒验收 workflow 和 UTF-8 冻结入口均保留。#4 数据路径、#5 来源状态及 #7 的真实 Windows Credential 写入/读取/删除和 always 清理保持。
- `test_entry_import_graph_includes_credential_modules` 通过 `modulefinder` 从真实 `portable_entry.py` 递归确认 `credentials` 与 `redaction` 均在导入图中，无需 hiddenimports。`test_ui_workflow_retains_real_isolated_windows_credential_verification` 防止后续合并丢失凭据步骤。
- 合并后桌面套件实际为 **98 tests，OK**（11.216s，`ResourceWarning=error`）。actionlint 使用官方 v1.7.12，linux_amd64 资产 SHA-256 与 release checksums 一致；对全部 `.github/workflows/*.yml` 执行无错误。
- 本次仍未推送，因此没有合并 HEAD 的 GitHub Actions、真实 Windows 打包或真实 Windows 凭据结果；既有 #3 云端记录属于其原提交，不能自动转移为本次合并结果。


## 云端提交 2b60d73 与 Windows 8.3 路径修复

- UI run [52487335039](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52487335039) 的 `headSha=2b60d73eb1eea21218e91f3b734c72021537a94e`。100% job `162376535136` 与 150% job `162376535407` 均只有 `test_legacy_plaintext_requires_consent_backs_up_without_secrets_and_verifies_migration` 一项失败。
- 失败断言位于备份路径列表比较：同一文件由 `backup_file` 表示为 `C:/Users/runneradmin/...`，而 `Path.glob()` 经 Windows 8.3 别名表示为 `C:/Users/RUNNER~1/...`。文件名、目录后缀和实际内容一致；不是迁移、备份创建或清理失败。修复使用 `backup_file.samefile(backups[0])` 检查真实文件身份，同时保留 `len(backups) == 1`、备份无秘密、配置内容、来源、启用状态、读取验证及重复迁移断言。
- 两档的确定性测试步骤均在其余测试后失败，因此后续真实 Windows Credential 和 GUI 步骤被跳过；100% 的 `Always delete the unique CI credential item` 成功。此 run **不能**作为真实 CredWrite/CredRead/CredDelete 或 Windows GUI 通过证据。
- Workbench run [52487335171](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52487335171) 对同一云端提交为 **success**。
- Portable workflow 当时 push 分支只有 `desktop`、`integration/desktop-1.8.0` 和 `issue/3-windows-portable`，所以 `issue/7-credential-manager` 的 `2b60d73` push 不会触发真实打包。现显式加入 `issue/7-credential-manager`，并由 `test_independent_windows_workflow_has_required_triggers_and_no_release` 验证；本票新 HEAD 一旦推送，将按既有步骤执行真实 PyInstaller onedir 和打包验收。未推送前仍不宣称云端打包已运行。

- 修复后本地完整桌面套件为 **98 tests，OK**（14.946s，`ResourceWarning=error`）；actionlint 1.7.12 对全部 workflow 无错误。相关 25 项凭据测试及 4 项 portable workflow 测试也分别独立通过。

## 云端提交 306d5e72：真实 Credential 通过与 portable 环境修复

- UI run [52489988382](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52489988382) 的 100% job `162385431345` 和 150% job `162385431773` 均为 **success**；两档确定性测试、真实 Tk GUI、DPI 和截图步骤均完成。
- 100% 的真实 Windows Credential Adapter 步骤成功，独立清理也成功。Artifact `desktop-windows-credentials-52489988382-1`（ID `18130969145`）已下载核对：`write=True`、`read_back=True`、`delete=True`、`missing_after_delete=True`；独立 cleanup JSON 为 `status=passed`、`delete=True`。两份证据均不记录秘密或目标名。
- Workbench run [52489988433](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52489988433) 对同一提交为 **success**。
- Portable run [52489988341](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52489988341) 在构建前失败，唯一错误是 `test_entry_import_graph_includes_credential_modules` 使用 `modulefinder.run_script()` 后在安装 PyInstaller 的环境中递归第三方内部，最终于 `spec.loader=None.is_package` 抛出 `AttributeError`。真实构建和 controlled 验收均尚未执行，因此该 run 不是打包失败证据，也不是打包通过证据。
- 原测试已替换为仅使用 `ast` 和仓库文件路径的受限遍历。它只读取实际存在的 `apps.desktop` 模块，区分导入符号与子模块，并直接断言 `portable_entry → launcher → application → credentials/redaction` 的三条依赖边；不会导入或递归 PyInstaller/其他第三方。两个模块的断言均保留。
- 该 portable run 的 controlled evidence 上传在 controlled 步骤未执行时仍运行，产生 `No files` 二次 annotation。现测试步骤使用 `id=desktop_tests`，controlled 步骤使用 `id=controlled_acceptance`；上传仅在测试成功且 controlled 实际尝试后执行。测试或构建失败仍由原步骤使 run 失败，controlled 执行后的失败证据仍由 `always()` 保留上传。

- 修复后本地完整桌面套件为 **99 tests，OK**（5.901s，`ResourceWarning=error`）；同一导入图测试在安装 PyInstaller 6.16.0 的独立环境中与构建命令测试共同通过。actionlint 1.7.12 对全部 workflow 无错误。新修复 HEAD 尚未推送，不能提前宣称新的 portable 云端 run 已通过。
