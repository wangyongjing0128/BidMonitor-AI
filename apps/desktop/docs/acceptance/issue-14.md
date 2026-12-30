# Issue #14 验证记录

验证日期：2026-12-29；2026-12-30 追加首次云端失败及修复。分支 `issue/14-per-user-installer`，基线 `aa224b6cd152e44923dad539a034204d0883ae83`（已集成 #2–#9/#13）。本子分支只提交本地实现，并按主代理明确要求合并 integration 修复；不推送、不关闭 Issue，也不创建正式 Release。

**当前结论：run 52669796081 已在云端提交 `1663fe9` 达到 `full_issue_14_acceptance=passed`：26 个真实进程、真实 1.7.9-dev → 1.8.0-dev 升级、一次性非管理员用户及清理全部通过。当前工作树另合并 integration `6dd9add`（含 #11/#12），该合并结果只有本地回归，尚未云端复验，不转移历史 run 的提交归属。**

## 2026-12-30 首次云端失败与修复

| 范围 | 用户提供的真实 Run | 结果与本轮处置 |
| --- | --- | --- |
| Installer，云端提交 `081753b` | [52648500521](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52648500521) | **准备失败，未编译安装器。** runner 已有 Inno Setup 6.7.1，Chocolatey 固定旧版安装因 “A newer version ... already installed” 失败。workflow 现在先从 PATH、`ProgramFiles(x86)`、`ProgramFiles` 解析已有 `ISCC.exe`，记录 `VersionInfo.FileVersion`、来源、路径和公开 `/?` 结果；只有完全缺失才安装固定 6.4.3。已有更新版本不再触发 Chocolatey 降级/失败。编译继续使用解析出的 `$env:ISCC_PATH`，原生黑盒没有跳过。 |
| Windows UI | [52648500471](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52648500471) | **8 个失败。** 6 个属于 #8 旧路径/删除边界；已普通合并本地 integration HEAD `21bc2929525d0f4ee569cb7ae5d018e6664ed659` 的规范化与删除预检修复。 |
| Portable | [52648500441](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52648500441) | **8 个失败，与 UI 同类。** 同一合并和下列 #14 定向修复覆盖；不把本地通过写成该 run 已恢复。 |
| Workbench | 用户报告成功，未提供 run id | 记录为既有工作台云端成功；本修复不修改工作台。 |

另外两个失败是 #14 的 `test_failed_legacy_migration_rolls_back_target...` 未观察到“已回滚”，以及 `test_receipt_publish_failure_withdraws...` 未观察到“回执发布失败”。诊断与 #8 的 Windows 8.3 规范化缺陷一致：夹具把未规范化的临时路径与生产端 `.resolve()` 后路径直接比较，故障注入可能根本没有命中，**不是通过放宽错误文本解决**。

修复后临时根目录和故障比较双方均执行 `expanduser().resolve()`；两个测试分别要求数据库替换/回执原子替换故障**恰好命中一次**。随后仍强制检查：有效备份保留、目标普通配置/数据库不存在或已撤回、旧目录不变、故障解除后重试迁移成功、重启后公告可查询。生产回滚/撤回实现未因这两个夹具失败而删除或弱化；新 HEAD 的 Windows 复跑仍是必要证据。

本次合并后的本地完整桌面套件为 **202 tests，OK（14.762s）**；actionlint 1.7.7、compileall 和 `git diff --check` 再次通过。它没有执行 PowerShell、真实 ISCC 或 Windows 原生安装，因此上述云端失败只能在新的精确 HEAD 上解除。

## 2026-12-30 第二轮结果与 ISCC 帮助探针修复

云端提交为 `f528497`。以下均为用户提供的真实 run 结果：

| 范围 | Run | 实际结果 |
| --- | --- | --- |
| Portable | [52651703583](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52651703583) | **Workflow 成功。** 主代理继续收集/判断其主验收证据。 |
| Windows UI | [52651703589](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52651703589) | **Workflow 成功。** 不据此省略主代理对实际界面证据的检查。 |
| Workbench | [52651703656](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52651703656) | **成功。** 本修复没有修改工作台。 |
| Installer | [52651703601](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52651703601) | **仍在准备阶段失败，未编译安装器。** 已选中 `C:\ProgramData\Chocolatey\bin\ISCC.exe` 并成功读取 FileVersion，但 `ISCC /?` 返回非零，旧步骤仅凭退出码 throw。 |

修复不把任何非零退出都视为成功，也不改用未经验证的版本字符串：`/?` 仍真实执行并记录 `help_exit_code`，但其输出必须同时匹配 Inno Setup 产品标识、命令行 usage/options 和 ISCC 标识。零退出而内容错误会失败；非零且内容符合真实 ISCC 帮助契约才通过探针。原始输出不再打印或进入 JSON，只保存 `help_content_validated=true` 和“raw output omitted”的摘要，避免带出 runner 环境。

这只放宽了**帮助探针的退出码判断**。`installer_package.py build` 的真实 ISCC 编译、产物哈希/清单核验以及 `check_installer.py` 的原生安装/升级/卸载黑盒仍为无条件、不可 `continue-on-error` 的必要步骤；探针内容误判也无法代替这些真实门禁。

本轮相关公开命令/workflow 测试为 **8 tests，OK（1.014s）**，actionlint 1.7.7 对全部 workflow 无诊断。没有在本地执行 PowerShell 或真实 ISCC，第二轮 installer 失败仍需在新精确 HEAD 上复验。

## 2026-12-30 第三轮 ISCC 原生错误偏好修复

第三轮云端提交 `dc3b4d1` 的 installer run [52653460869](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52653460869) **仍在准备阶段失败，未编译安装器**。日志只有 `Process exit 1`，没有上一轮自定义的帮助内容 throw，说明 pwsh 的 `$PSNativeCommandUseErrorActionPreference` 可在 `ISCC /?` 非零时直接终止，导致尚不能捕获输出和 `$LASTEXITCODE`。

本轮同时修复两个相互独立的问题：

1. 候选顺序改为先 `${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe`、`${env:ProgramFiles}\Inno Setup 6\ISCC.exe`，最后才考虑 PATH 中的 Chocolatey shim。存在标准安装时，FileVersion 来自真实 Inno 编译器而不是 shim。
2. 帮助探测前保存 `$PSNativeCommandUseErrorActionPreference`，在 `try` 中显式设为 `$false`，然后执行 `/?` 并捕获 `$LASTEXITCODE`；`finally` 恢复原偏好。输出仍须通过产品、usage/options 和 ISCC 内容验证，原始输出继续省略。

真实编译与原生黑盒没有条件跳过或 `continue-on-error`。新增 workflow 回归固定候选优先级及“偏好设置 → 执行 → 捕获 → 恢复”的顺序。本轮 workflow 专项 **4 tests，OK（0.041s）**；连同公开安装包命令和黑盒防模拟共 **9 tests，OK（1.389s）**。actionlint 1.7.7 全部 workflow 无诊断。本地没有 pwsh/真实 ISCC，第三轮失败仍需新精确 HEAD 复验。

## 2026-12-30 第四轮后完全移除非规格帮助探针

第四轮云端提交 `85b9217` 的 installer run [52654696817](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52654696817) **仍在准备阶段失败且未进入自定义 throw，未编译安装器**。继续修复 `/?` 的 pwsh 行为超出了本票实际交付需要，因此本轮完全删除该探针，而不是再增加一层规避。

当前准备步骤只保留规格需要的职责：

- 标准 Program Files Inno 6 路径优先于 Chocolatey PATH shim；
- 对候选执行真实文件存在检查并解析绝对路径；
- 只有缺失时才安装固定 6.4.3；
- 读取并记录所选文件的 FileVersion、来源和路径。

workflow 中不再存在 `ISCC /?`、帮助输出/退出码、帮助内容匹配或 `$PSNativeCommandUseErrorActionPreference` 处理，也不再生成任何 help 证据字段。编译器是否真正可用完全由后续 `installer_package.py build` 的真实 ISCC 编译证明；该步骤失败必须使 run 失败，随后原生安装/升级/卸载黑盒仍不可跳过或忽略失败。

更新后的 workflow 回归明确禁止所有帮助探针痕迹，并继续断言两个真实门禁无条件执行。本轮相关测试 **9 tests，OK（1.086s）**，其中 workflow 专项 4 项；actionlint 1.7.7 对全部 workflow 无诊断。第四轮失败仍需在新精确 HEAD 上复验，本地没有运行真实 ISCC 或安装器。

## 2026-12-30 真实原生黑盒与卸载/重装竞态修复

云端提交 `e302f87` 的 installer run [52655718676](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52655718676) 已完成真实 ISCC 编译并运行原生安装器/应用。安装器 SHA-256 为 **`fd43603b45fc87e12d8f959e5add0ee846a15e8d7fe8798dcee17da69e45639f`**。下载证据原目录为 `/tmp/opencode/issue-14-native-52655718676`；不含秘密的原始失败 JSON 已保存为 `evidence/issue-14-native-52655718676.json`。

### 实际通过与真实失败范围

- **通过**：fresh install、安装数据路径/程序目录不变、同版本覆盖 upgrade、升级备份及验证、失败安装后的真实应用恢复、默认卸载保留。
- **真实失败**：`uninstaller-wrong-delete-confirmation` 在 `Popen` 阶段抛出 WinError 2，真实卸载程序文件不存在；因此错误短语拒绝和其后的明确删除均没有形成通过证据。
- 默认卸载父进程退出 0 且仅持续约 0.594s，随后重装退出 0；这不证明 Inno 的复制卸载子进程已完全结束。
- 04 重装日志明确写入 `Creating new uninstall log: ...\unins001.dat` 和 `Dest filename: ...\unins001.exe`，而旧编排仍固定使用 `unins000.exe`。这证明产品安装脚本确实生成了新卸载器，根因是原生测试编排的异步等待和固定旧路径，不需要修改产品 Inno 脚本。

### 原生修复

1. 默认卸载父进程返回后，有界等待 HKCU 卸载注册消失，以及主程序、安装标记、旧 `uninsNNN.exe/.dat/.tmp` 和 `_iu*.tmp` 连续两次稳定消失；然后才允许重装。配置、数据库、日志和备份的保留断言在真实稳定后执行。
2. 重装退出后立即读取当前 HKCU `UninstallString`，解析其中实际的 `uninsNNN.exe`，拒绝安装目录外或异常命名；连续两次核对同一路径、大小和 mtime，确保新卸载器存在且稳定。后续错误确认和明确删除都复用这个新路径，不再复用 `unins000.exe`。
3. 错误确认场景不跳过：仍要求真实非零退出、数据保留，并再次核验同一注册卸载器稳定存在。明确删除后也等待真实卸载稳定，再检查选定目录消失和其他上下文哨兵。
4. 新增记录轨迹编排回归，覆盖逐步消失、重装后 `unins001` 重绑定及完整调用顺序。这些本地测试不冒充原生 Windows 验收，只有新 HEAD 的真实 run 能解除上述失败。

本轮完整桌面套件 **207 tests，OK（15.436s）**；actionlint 1.7.7 全部 workflow 无诊断。真实证据中的 `execution_token.is_admin=true`、`standard_user_acceptance=not_run_admin_runner`，升级仍为 `same_version_overinstall`；两个边界均未宣称实测通过。

## 2026-12-30 silent 错误确认阻塞与进程树清理修复

原生 run [52658019820](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52658019820) 的证据提交为 `e2757a5bcade687307ba20df70799be73454582d`，安装器 SHA-256 为 **`82fa3f8dc897ef7a1c2f505fc74a7528648bb4357f5bb9b3d57b035888320080`**。原始失败 JSON 已保存为 `evidence/issue-14-native-52658019820.json`（仅 UTF-8/LF 规范化）。

真实通过范围为 fresh、data、upgrade、failed recovery、default retain 和 reinstall；重装后注册的 `unins000.exe` 连续稳定存在，证明上一轮重绑定有效。随后 wrong `/DELETEDATA=错误短语` 没有立即非零返回，而是 timeout；父进程最终记录退出码 1，但 `unins000.dat` 仍被占用，临时目录清理以 WinError 32 覆盖原始超时。旧 run 的进程残留不被描述为已远程清理。

### 产品卸载脚本修复

`InitializeUninstall` 的错误短语分支原先无条件调用自定义 `MsgBox`。`/VERYSILENT`/`/SUPPRESSMSGBOXES` 不能可靠抑制这种代码自定义对话框，因此无人值守黑盒会等待人工操作。现在：

- `UninstallSilent=True` 时不显示 MsgBox，直接 `InitializeUninstall=False` 并非零退出；
- 交互模式仍显示明确中文错误；
- 错误短语不删除数据，后续只有完整正确短语才进入删除流程；完整场景保留，没有改为 skip。

### 黑盒 timeout 清理修复

旧代码只 `process.kill()` 父进程。新代码在 Windows 使用 `taskkill /PID <实际PID> /T /F` 请求终止真实父子进程树，记录清理方法和退出码但省略不必要原生命令输出；随后等待主进程收尾，并对现存 `unins*.exe/.dat/.tmp` 与 `_iu*.tmp` 做有界、连续两次独占打开/立即关闭检查，证明相关句柄已释放。文件不存在视为已经清理；仍占用或无法完成清理会使验收失败，不留下“超时但成功”的记录。

正常 wrong 非零退出后、正确短语删除前，也增加同一句柄释放检查，防止复制卸载子进程跨入下一场景。新增产品分支和进程编排回归；本地全套 **209 tests，OK（15.080s）**，actionlint 1.7.7 全部 workflow 无诊断。它们不替代新 HEAD 的真实原生复验。标准用户 token 与跨版本升级仍未实测。

## 2026-12-30 最新原生成功及两个剩余边界的真实补全

最新原生 run [52661139415](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52661139415) **成功**，共 17 个真实进程；fresh/data/upgrade/recovery/default retain/reinstall/wrong confirmation/explicit delete 全部完成。安装器 SHA-256 为 **`0e8022f4e36df76a3a9abd5915a7c28e296429bcffd08770e53bd4086e97ab57`**。原始成功 JSON 已保存为 `evidence/issue-14-native-52661139415.json`（仅 UTF-8/LF 规范化）。

该证据仍为 `full_issue_14_acceptance=pending_main_acceptance_cross_version_boundary`，且 `standard_user=not_run_admin_runner`。本票没有关闭或把这两个边界改写为通过，而是继续实现以下真实场景。

### 一次性标准用户

`standard_user_acceptance.ps1` 在 CI 中创建唯一本地用户，不加入 Administrators，并使用内存生成的随机密码构造 PSCredential；密码不写入命令行、日志、JSON 或 artifact。通过 `Start-Process -Credential -LoadUserProfile` 启动受控子脚本，实际执行真实当前安装器和安装后的 `BidMonitorDesktop.exe --data-paths/--build-info`。

子进程显式隔离 USERPROFILE/HOME/LOCALAPPDATA/APPDATA/TEMP/TMP，移除显式桌面 home/mode 覆盖；必须证明当前 token `IsInRole(Administrator)=False`、HKCU 卸载注册位于该用户、真实数据目录等于该用户 profile 下的 `AppData\Local\BidMonitor\Desktop`。父进程使用有界 `WaitForExit`，超时或失败会终止其拥有的进程树。最后只停止该测试用户的进程，删除本地用户、其 Win32_UserProfile 和独立工作目录；不读取 runner 私人配置或文档。证据只保存非秘密路径、版本、退出码和清理状态。

如果本地用户创建或 profile 被 Windows 安全策略阻止，`standard-user.json` 必须如实记录 `blocked/failed`、错误类型和清理状态，workflow 失败，不能伪造标准用户通过。

### 真实 1.7.9-dev → 当前版本

`BuildVersion` 增加受控 `base_version` 输入，默认仍严格使用 `version.py VERSION=1.8.0`；冻结应用从同一 BUILD-INFO 读回。公开 `--base-version 1.7.9` 同时驱动 onedir ZIP 与 Inno 安装器，产生真实 `1.7.9-dev` 旧构建，而不是篡改产物名称或沿用同版本覆盖。新增只读 `--build-info` 让原生旧/新 exe 分别报告实际版本身份。

workflow 必须分别成功构建当前安装器和 `previous-delivery` 中的真实 1.7.9-dev 安装器。黑盒随后安装旧版，由旧 exe 核验版本、执行受控采集并写入历史；再运行当前安装器，要求恰好一个自动备份、当前应用验证备份、历史保留且当前 exe 报告 `1.8.0-dev`，最后使用真实注册卸载器清理。旧构建仅作验收输入，不作为正式交付 artifact。

`overall_acceptance_status()` 现在要求既有八类场景、错误确认、跨版本升级和标准用户全部 `status=passed` 才返回 `passed`。缺少任何一项、标准用户被策略阻止或跨版本任一步失败都会保留未通过状态。

本轮桌面全套 **216 tests，OK（17.602s）**，actionlint 1.7.7 全部 workflow 无诊断，compileall/diff 通过。新增 PowerShell/标准用户/跨版本原生场景**尚未运行**，不能把本地结果写成它们已通过。

## 2026-12-30 跨版本通过与标准用户隔离/清理诊断修复

Run [52664374157](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52664374157) 有 26 个主记录进程。**真实跨版本升级已通过**：旧 exe 报告 `1.7.9-dev`，当前 exe 报告 `1.8.0-dev`，自动备份创建并验证、历史保留、注册卸载器及清理全部成功。原始证据保存为 `evidence/issue-14-native-52664374157.json`。

标准用户部分仍真实失败：`user_created=true`、`user_deleted=true`，但 `owned_data_removed=false`、child exit 1、cleanup 为 CimException。旧父层只记录“child exited 1”，且清理异常中断了后续日志复制/目录删除，无法知道子进程实际失败在 profile、安装器读取、目录写入还是注册读回。独立失败记录另存为 `evidence/issue-14-standard-user-52664374157.json`。

### 隔离与诊断修正

- 一次性工作目录从 `D:\a\...\dist\evidence` 移到唯一 `%ProgramData%\BidMonitorCI-<GUID>`，不再给测试用户任何 runner 工作区/私人目录授权。目录关闭继承，仅显式授予 SYSTEM、Administrators 和该一次性用户完整控制；安装器复制到该目录后才运行。
- 子进程按 `profile_resolve`、`profile_initialize`、`installer_read`、`program_write`、`native_install`、`install_stability`、`data_paths`、`build_info`、`identity_non_admin`、`hkcu_readback` 推进。profile/LOCALAPPDATA 和 `/DIR` 都先做真实写入探针，安装器先做真实读取探针。
- 失败证据只写 `failure_stage`、`.NET child_error_type` 和 sanitized 父阶段/类型；原始异常文本、密码和 runner 环境输出均省略。父层不再只有“child exit 1”。

### Profile 与拥有数据清理修正

- Win32_UserProfile 只枚举一次，不再删除后重复 CIM 查询；CIM provider 异常记录为 sanitized cleanup warning，并继续使用已枚举的 LocalPath/唯一预期测试 profile 做受限文件清理。
- 只允许删除叶目录名等于本次唯一用户名的 profile 路径；工作目录、profile、用户删除和进程停止分别执行，单个 provider 错误不再中断其他清理。
- `owned_data_removed` 仅由真实目录消失计算；任何实际清理错误、`blocked/failed`、非管理员 token、HKCU/路径/版本不匹配都阻止通过。

本轮桌面全套 **217 tests，OK（15.414s）**；actionlint 1.7.7 全部 workflow 无诊断。新的标准用户场景尚未在新 HEAD 运行，因此不能宣称标准用户或整票已通过。跨版本场景的真实通过结论则来自上述 run，不受本地测试替代。

## 2026-12-30 标准用户真实安装器启动方式修复

Run [52666250744](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52666250744) 的证据提交为 `077ad02840152d7f1f7319f4f6dd99878ff37262`，当前安装器 SHA-256 为 **`d0e032af25a3dd66585e39b02def2e4a344635a1bf5f4e25d971de49f29b4b8c`**。跨版本升级继续通过。原始证据保存为 `evidence/issue-14-native-52666250744.json` 和 `evidence/issue-14-standard-user-52666250744.json`。

本轮隔离/profile 清理已实际成功：`owned_data_removed=true`、`cleanup_errors=[]`，仅保留一个已记录类型的 profile provider warning。标准用户子进程仍在 `native_install` 以 exit 1 失败，artifact 没有 `standard-user-install.log`，旧 `& $Installer` 编排只留下 RuntimeException，没有实际 installerExit 或进程启动异常类型。

修复后子进程使用 `Start-Process -FilePath $Installer -WorkingDirectory <用户拥有根> -ArgumentList <安全参数> -Wait -PassThru`，直接取得真实进程对象与 `$installerProcess.ExitCode`。保留 `/VERYSILENT`、`/SUPPRESSMSGBOXES`、`/NORESTART`、`/SP-` 以及隔离 `/DIR` 和 `/LOG`，不改变产品安装范围。

`child-error.json` 及父证据现在分别记录：

- 实际 `installer_exit_code`（进程启动后）；
- 启动失败的 sanitized `launch_error_type`（例如 Win32 错误类型）；
- `native_install` 或独立 `install_log_verify` 阶段；
- 原始错误文本、密码和私人环境继续省略。

安装日志明确指向用户可写根的 `install.log`；进程返回 0 但日志不存在或为空仍会失败。若临时用户执行策略不允许 Start-Process，启动异常类型和阶段将如实形成 `blocked/failed`，不会变成通过。目标是下一次原生运行实际完成安装及 HKCU/路径读回，而不是只改善错误报告。

本轮桌面全套 **218 tests，OK（15.353s）**，actionlint 1.7.7 全部 workflow 无诊断。新的启动方式尚未在新 HEAD 原生运行，标准用户与整票仍待验证。

## 2026-12-30 标准用户 data-paths UTF-8 与精确路径修复

Run [52668002252](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52668002252) 的证据提交为 `b48a2dfbb43f37922d95ac6b10d83abfa015c80e`，安装器 SHA-256 为 **`a0fdc6ddab0bb24dede5153233e4460eae2dedcc2b09f1d02d4284e37b4dd73a`**。原始主证据和标准用户证据分别保存为 `evidence/issue-14-native-52668002252.json`、`evidence/issue-14-standard-user-52668002252.json`。

真实进展：Start-Process 启动有效，native installer exit=0，`standard-user-install.log` 完整生成；用户及拥有数据清理成功。安装日志明确记录 `User privileges: None`、`Administrative install mode: No`、`Install mode root key: HKEY_CURRENT_USER`，并在该一次性用户 profile 下创建 Temp、开始菜单和卸载注册。因此标准用户实际安装已经发生，失败不是安装权限回退。

当前唯一失败阶段为 `data_paths`。旧子 pwsh 没有显式按冻结 exe 的 UTF-8 stdout 解码，并用 `$pathText.Contains("数据目录：...")` 同时依赖中文标签与模糊子串。现有证据无法区分 exe 非零、中文输出解码或路径差异。

修正后：

- 一次性子进程设置 `[Console]::OutputEncoding`/`OutputEncoding` 为 UTF-8，并只在该测试进程设置 PYTHONUTF8/PYTHONIOENCODING；
- 保存 `data_paths_exit_code`、期望/实际测试路径和只包含一次性测试目录的 sanitized `data_paths_output`；
- 必须恰好解析出一条 `数据目录：` 记录，去除标签后使用 `GetFullPath` 规范化；
- 使用 `String.Equals(..., OrdinalIgnoreCase)` 做 Windows 精确路径相等，禁止 `Contains` 绕过；
- 非管理员 token、当前用户 HKCU、版本、用户删除和拥有数据清理仍全部为必要条件。

本轮桌面全套 **219 tests，OK（18.290s）**，actionlint 1.7.7 全部 workflow 无诊断。新的编码/路径读回尚未在新 HEAD 原生运行，不能提前把标准用户或整票标为通过。

## 2026-12-30 最终原生完整通过与 #11/#12 集成

原生 run [52669796081](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52669796081) 的云端提交为 `1663fe930e38525991f97ee7e3d31b7a8fe71c78`，**`status=passed` 且 `full_issue_14_acceptance=passed`**。安装器 SHA-256 为 **`71c4df4773870c24e12e1047fbf69af8001f8e0a8cc0f8b573bbfa7145c6e8e0`**；项目内实际安装器重新计算 SHA-256 与旁置 `.sha256` 完全一致。

26 个主记录进程和全部十类场景均通过：fresh/data、同版本覆盖升级、失败恢复、默认保留、重装、错误确认、明确删除、真实跨版本升级和一次性标准用户。跨版本证据为真实 `1.7.9-dev → 1.8.0-dev`，自动备份、历史保留、版本读回及清理均成功。标准用户证据明确 `is_administrator=false`、安装/data-paths/build-info 退出码均为 0，实际数据目录精确等于该用户 `%LOCALAPPDATA%\BidMonitor\Desktop`，HKCU 注册存在，用户删除且 `owned_data_removed=true`。密码未记录。

原始成功证据已入库为 `evidence/issue-14-native-52669796081.json` 与 `evidence/issue-14-standard-user-52669796081.json`（仅 UTF-8/LF 规范化）。

随后按主代理要求普通合并本地 integration HEAD `6dd9add`，包含 #11 AI 三态和 #12 渠道证据及 #10 账本。Module 同时保留 `operation_lock` 与 `notification_adapter`；GUI 保留安装器下载/运行接线和 AI/通知入口；CLI 同时保留升级准备、`--build-info`、AI 三态、通知迁移/渠道状态及各自确认互斥规则；notifier 的真实提交/送达语义不变；README 两组文档均保留。portable workflow 同时保留所有票据分支。

合并后的项目内隔离环境实际执行桌面全套 **271 tests，OK（21.022s）**。官方 actionlint 1.7.7 linux_amd64 发行包先按 release checksums 核验 SHA-256，再检查全部 workflow，**无诊断**。所有本轮工具、临时文件和日志均位于项目 `.artifacts/issue14-local/`。当前合并结果尚未云端运行，最终原生通过仍明确归属于上述 `1663fe9` run。

## 验收项逐项证据

| # | 验收项 | 实现与当前证据边界 |
| --- | --- | --- |
| 1 | 当前用户安装，不要求管理员；Inno 只有满足全部验收才采用 | **实现及静态/公开命令测试完成；真实 Windows 待主代理运行。** `installer.iss` 使用固定有效 AppId、`PrivilegesRequired=lowest`，没有管理员覆盖选项，默认程序目录为 `%LOCALAPPDATA%\Programs\BidMonitor\Desktop`，卸载信息写入 HKCU。Inno 官方 `PrivilegesRequired` 文档明确：`lowest` 即使对 Administrators 组成员也不请求 UAC 提升，并始终进入非管理员安装模式。黑盒另记录真实 `IsUserAnAdmin()`；若 hosted runner 是管理员，则只声明该官方契约和 HKCU 实测，`standard_user_acceptance=not_run_admin_runner`，不冒充标准用户 token 实测。`installer_package.py build` 必须调用 ISCC；单元测试只用明确标注的编译器命令夹具检查参数，不把它当成安装验收。最终只有真实安装、升级、失败恢复和卸载全部通过才能确认采用 Inno。 |
| 2 | 普通配置、数据库和日志使用安装数据目录，不写程序目录 | **主 Interface 已有及新增测试通过；真实安装黑盒待运行。** 安装标记使默认数据根为 `%LOCALAPPDATA%\BidMonitor\Desktop`，显式 `BIDMONITOR_DESKTOP_HOME` 继续优先。`check_installer.py` 要求打包 exe 的 `--data-paths` 返回隔离 LOCALAPPDATA 下的目录，真实登记来源、采集、历史与日志完成后逐文件比较程序树哈希。 |
| 3 | 升级前自动创建并验证普通配置和数据库备份，失败可恢复 | **主 Interface 与 CLI 红绿测试通过；真实安装器路径待运行。** Inno `PrepareToInstall` 在替换任何程序文件前运行旧安装版 `--prepare-upgrade --target-installed --upgrade-receipt <临时 INI>`。真实 GUI 整个运行期与升级准备共用 Windows Local mutex；旧实例未退出时有界等待，随后明确失败，不会只检查新 CLI 自己的状态。安装器必须取得原子回执中报告的确切备份文件，非零退出、缺回执、路径不存在或 `verified` 不为 1 都中止；不再猜测 LOCALAPPDATA/便携目录。`DesktopApplication.prepare_upgrade()` 复用 #8 的 SQLite 一致性快照、无秘密普通配置、SHA-256 和 SQLite 完整性验证。Windows 凭据缺失不会阻塞升级安全备份：只容错 `CredentialStoreError`，原始配置仍经固定秘密剥离和已知秘密扫描，不回退明文；JSON/文件系统错误继续失败。旧安装或便携旧数据先备份再受控迁移到安装数据目录；迁移回执原子发布并绑定目标文件及实际备份 SHA-256。迁移或回执失败回滚本次目标文件、保留旧目录和有效备份，可在故障解除后重试；篡改/陈旧回执不会被接受。普通旧/新数据冲突仍拒绝自动合并。恢复使用真实应用既有 `--restore-backup <ZIP> --yes`。 |
| 4 | 手动更新从检查、确认、下载到运行安装器连贯，不静默 | **主 Interface 与 GUI 接线完成；未请求真实 Releases。** 只有主动检查后才读取发布方 Fork 的 Release。存在唯一合规安装器资产时，GUI 依次提供“下载并校验安装器”和“确认运行安装器”；下载目录由用户选择，两次确认相互独立。资产必须属于固定 Fork/标签、文件名版本与 Release 一致，并携带 GitHub `digest=sha256:...` 和大小。下载使用临时文件，核验后才发布；启动前再次校验，生产 Adapter 只执行安装器路径，不添加 `/SILENT`、提升权限或自动安装参数。没有合规资产时保留原“打开下载页面”手动入口。 |
| 5 | 卸载默认保留，独立明确确认才删除选定桌面目录 | **脚本边界和既有 Module 删除测试通过；真实卸载待运行。** 静默/默认卸载不传删除参数时保留数据；交互卸载先默认“否”说明保留，再进行第二次明确确认。自动黑盒必须提供独立精确参数 `/DELETEDATA=彻底删除桌面数据`；错误短语中止且不能删除。实际删除不由 Pascal 自行递归执行，而是运行真实应用 `--delete-all-data`，沿用 #8 的目录限定、部分失败报告和其他上下文保护。 |
| 6 | 安装器、关于、便携产物和 Release 同源，开发版与 RC 可区分 | **同源及 RC 公开打包测试通过；没有创建 Release。** 唯一来源仍为 `version.py` 的 `VERSION`、`RELEASE_CHANNEL`、`RELEASE_CANDIDATE`；`BuildVersion` 派生 `1.8.0-dev`、`1.8.0-rc.N` 或 `1.8.0`。关于/窗口、安装器文件名/注册显示版本、便携 ZIP/BUILD-INFO/manifest 都消费该身份。RC 回归验证 `1.8.0-rc.2` 与开发版不同，便携核验不再误当 development/stable。正式 Release 仍须由后续获准流程发布，本票没有 Release 产物。 |
| 7 | Windows 黑盒覆盖全新安装、升级、失败恢复、卸载保留、明确删除和 SHA-256 | **真实黑盒入口已实现；本环境只验证非 Windows 会拒绝，完整场景未运行。** `check_installer.py` 只直接启动真实安装器、卸载器和打包 exe，没有 Python 应用/安装器替代分支，并在固定 AppId 已存在时拒绝运行以保护本机既有安装。场景包括全新安装、受控真实应用采集、自动覆盖升级备份及独立验证、锁定程序文件造成备份后的真实安装失败、真实应用恢复一个有效但错误的迁移后状态、默认卸载保留、错误删除短语拒绝、精确确认删除及其他上下文哨兵不变。失败注入使用官方 `/NOCLOSEAPPLICATIONS` 防止 Restart Manager 干扰。构建和黑盒均重新核验 SHA-256。历史同版本覆盖场景继续保留并记录 `scope=same_version_overinstall`；当前实现另行安装真实受控 1.7.9-dev 后升级到当前版本，不再以同版本覆盖代替跨版本验收。失败后的真实数据哈希先单独保存，随后明确构造一个有效但错误的可恢复状态，由真实应用恢复。既有原生场景、真实跨版本和一次性标准用户全部成功时才写 `full_issue_14_acceptance=passed`；新增场景在当前 HEAD 尚未运行。 |

## 最小部署清单

安装包内仅包含：

- 真实 PyInstaller `onedir` 的 `BidMonitorDesktop.exe` 与 `_internal/**` 运行依赖；
- 应用 `LICENSE.txt`、`BUILD-INFO.json` 和安装模式标记；
- Inno 自身生成的安装/卸载必要数据。

构建前对实际 onedir 逐项执行既有根目录白名单、名称/后缀和符号链接检查，manifest 记录每个输入文件的大小与 SHA-256。明确排除源码版本库、测试、测试/验收文档、开发缓存、用户配置、数据库、日志、凭据和秘密配置。公开 CA 等运行依赖可以保留。Actions 只上传安装器 `.exe`、对应 `.sha256`、`.manifest.json` 以及不含用户数据库的 JSON/安装日志证据，不上传源码仓库、onedir 测试目录或黑盒临时用户数据。

真实安装器体积、文件数及最终 SHA-256 **尚未产生**；在真实 workflow 完成前不填写估值或伪造哈希。

## 本地 TDD 与确定性测试

已实际出现的红绿切片包括：

1. RC 构造最初不支持 `channel/candidate`；加入同源通道后，开发版与 RC.1 身份测试通过。
2. `prepare_upgrade()` 最初不存在；正常安装数据现在可创建、独立验证备份且业务数据哈希/历史不变。
3. 旧目录首次迁移后重启曾进入 `conflict`；新增受控迁移回执后重启进入安装数据目录，旧树逐文件哈希不变。普通无回执的旧/新并存仍保持冲突。
4. 注入数据库替换失败后，目标普通配置/数据库和回执不残留，备份仍有效，解除故障后同一 Interface 可重试成功。
5. `--prepare-upgrade` 最初由 argparse 拒绝；现在公开命令返回可机器读取且经过验证的结果，并禁止与其他动作组合。
6. 安装器下载/启动最初不存在；现在无确认不下载、无第二次确认不启动，下载和启动均绑定 Release 与 SHA-256，篡改后拒绝启动。
7. 安装器 build 命令最初不存在；公开 build/verify、最小内容拒绝、哈希篡改拒绝和必要 Inno 指令测试现已通过。AppId 初值非有效 GUID，增加回归后修正为固定有效值。
8. 便携 RC 核验最初按开发/稳定二元身份处理；现在公开 build 可生成并核验 `1.8.0-rc.2`，与开发里程碑明确不同。
9. 可选 `SignTool`/`SignedUninstaller` 最初位于 `[Setup]` 外；新增段落断言后移入正确位置。默认不签名、不生成自签名证书，也不读取任何证书秘密。
10. 安装黑盒最初因脚本语法和非 Windows `winreg` 导入失败；修正后公开命令在非 Windows 如实返回 `not_run_non_windows`、进程列表为空。

提交前完整复跑命令：

```bash
PYTHONWARNINGS='error::ResourceWarning' xvfb-run -a \
  python -m unittest discover -s apps/desktop/tests -v
```

首轮提交 `f42fb47` 的审查修复结果为 **200 tests，OK（18.433s）**；后续云端修复结果以上一节 202 项为准。所有网络来源为本机受控 HTTP，更新/AI/通知/凭据均为确定性 Adapter；不访问真实 Release、付费服务、真实用户数据或 Windows 凭据。

既有真实 Tk 功能入口也已在最终代码的 Linux/Xvfb 100%/150% 两档复跑：均返回 `status=passed`、`windows_acceptance=not_run_functional_only`，各 21 个操作、20 张截图、4 次主动更新检查及 1 次经确认的 Release 页面打开。仓库内证据为 `evidence/issue-14-gui-smoke-100.json` 和 `evidence/issue-14-gui-smoke-150.json`。生命周期两档功能入口也均通过且退出后剩余线程为空。它们只证明既有 GUI 接线未回归，**不是 Windows、真实安装器、新增安装器下载按钮或 Windows 缩放验收**。

根目录既有回归首次在桌面 venv 因缺少 `fastapi/json5/httpx` 出现 141 项中的 16 个导入错误，未计为通过；换用具备工作台依赖的 `/tmp/opencode/bidmonitor-issue-4-venv` 后完整执行 **215 tests，OK（233.817s）**。只有 StarletteDeprecationWarning，不修改工作台代码。

另外，四个 workflow 均通过 YAML 解析；actionlint 1.7.7 对全部 workflow 无诊断，命令/退出状态见 `evidence/issue-14-actionlint.txt`；Python `compileall` 和 `git diff --check` 通过。上述本地结果不替代下节云端要求。

## 独立审查与修复闭环

主 reviewer 因 `zai/glm-5.4` 不可用未执行。fallback 初次因外部目录权限且无 shell 未读取改动；提供完整 staged 补丁后，同一 fallback 完成一轮 Spec 审查。没有重复发起整批复审，也没有让未执行或仅读元数据的会话充当通过结论。

| 审查发现 | 本轮处理 |
| --- | --- |
| B-1：无扩展名 shebang 编译器夹具在 Windows 必然 WinError 193 | **已修复。** Windows 使用 `.cmd` 启动独立 Python 夹具，POSIX 保留 shebang；公开命令测试仍只验证编排，真实 ISCC 由 workflow 执行。 |
| H-1：备份目录硬编码，便携/显式路径会误拦 | **已修复。** 精确 INI 回执绑定实际备份；新增 `--target-installed` 真实公共 CLI 测试，便携旧树备份并迁入安装目录，旧库保留。 |
| H-2：管理员 runner 上的硬编码“不需管理员”字段无证明力 | **已修复证据语义。** 记录实际 token、官方 `lowest` 契约和 HKCU；管理员 runner 明确标标准用户未实测，不再硬编码实测结论。 |
| H-3：PrepareToInstall 早于 CloseApplications，进程内 busy 不足 | **已修复。** 新增 Windows Local mutex；真实 GUI 全运行期持有，升级准备有界等待同一锁。官方事件顺序文档已核对。 |
| M-1：缺凭据永远无法升级 | **已修复。** 只对凭据不可读容错，制作不含秘密/引用的有效备份；新增普通配置、归档秘密扫描和重启验证。 |
| M-2/M-3：回执非原子、形状有效即可退役旧目录 | **已修复。** 原子回执、目标撤回/重试测试；绑定目标 config/DB、限定备份目录并实际重算备份 SHA-256，篡改后重新进入冲突保护。 |
| M-4：生产下载/启动 Adapter 无测试 | **已修复。** 伪传输覆盖真实流式下载、非字节拒绝、Fork URL 纵深校验；启动改用 `os.startfile(路径)` 并精确 mock 断言，无额外参数或遗留 Popen 句柄。 |
| M-5：Restart Manager 可能反噬锁文件场景 | **已修复。** 仅失败注入运行加官方 `/NOCLOSEAPPLICATIONS`，新备份和真实非零退出仍必须同时成立。 |
| M-6：本地证据未入库 | **已修复。** 最终两档 GUI JSON 与 actionlint 记录进入 acceptance/evidence；不含秘密或私人配置。 |
| M-7：同版本覆盖及合成恢复弱于跨版本升级 | **明确保留边界，不改写成通过。** 记录真实失败后哈希、合成状态和真实恢复各自证据；整票状态等待主代理对跨版本边界的判断/补充。 |
| L-1/L-3/L-4/L-5/L-6 | 空 RC define 已移除；os.startfile 消除 Popen 句柄；Adapter URL 复核；Optional 类型修正；workflow 改为结构化 `release` 触发器断言。 |
| L-2：预发布 AppVersion 的真实编译 | 官方文档确认 AppVersion 用于 Add/Remove Programs 显示且可含常量；`VersionInfoTextVersion` 指令存在。**真实 ISCC 编译仍未运行**，不得提前宣称无警告。 |


## Windows 云端复播入口（当前未运行）

获准推送后，主代理需要针对**精确提交**运行并查看 `.github/workflows/desktop-windows-installer.yml`，不能用本地编译器夹具或 Linux 结果替代：

```powershell
python apps/desktop/packaging/installer_package.py verify `
  --installer <真实安装器.exe> --checksum <安装器.exe.sha256> --manifest <安装器.exe.manifest.json>
python apps/desktop/packaging/check_installer.py `
  --installer <真实安装器.exe> --evidence-dir dist\issue-14\evidence
```

同时重跑既有 portable 与 Windows UI workflow，确认 #3/#6/#13 等既有功能和 100%/150% 操作未回归。只有 installer 黑盒的六个原生场景、全部必要进程、SHA-256 和证据上传成功，才可把这些原生场景标为真实 Windows 通过；第 1 项的标准用户 token 与第 7 项的跨版本边界必须按实际 run 单独判断，不能只读 Actions 绿色。Actions 排队、运行中、失败和未运行必须分别报告。

## 签名与发布边界

当前不购买或要求商业代码签名证书，不使用要求用户信任的自签名证书替代。`installer_package.py build --sign-tool <Inno 已配置的工具名>` 保留未来 Inno `SignTool` 与签名卸载器能力；默认构建不读取证书或秘密。未签名时用户应根据发布方 SHA-256 核验下载，并理解 SmartScreen 可能出现未知发布者警告。

本票没有 `release` 触发器、Release 创建/上传命令或正式版本声明，只有保留 14 天的开发 Actions artifacts。未修改团队工作台部署，也未执行真实外部公告站、AI、通知、凭据或付费签名操作。
