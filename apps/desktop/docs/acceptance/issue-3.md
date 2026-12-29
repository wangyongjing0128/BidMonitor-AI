# Issue #3 验证记录

验证日期：2026-12-29（UTC+08:00）。本记录只覆盖 Windows `onedir` 开发里程碑便携包及其云端验收入口，不代表安装器、统一版本、托盘、自启动或正式 Release 已完成。基线为 `7672a24`，票据分支为 `issue/3-windows-portable`。

## 验收项对照

| # | 验收项 | 当前状态与证据 |
| --- | --- | --- |
| 1 | 独立 Windows 工作流在 desktop 分支和 PR 上运行桌面测试与真实便携包构建，不修改工作台工作流 | **实现及静态检查通过；第二轮测试和真实构建已成功，packaged 验收失败后待重跑。** 新增 `.github/workflows/desktop-windows-portable.yml`，覆盖 `desktop`、`integration/desktop-1.8.0`、本票据分支及 PR；发现合并 #4/#5 后的 57 项桌面测试（3 个非 Windows 脚本夹具在 Windows 明示 skipped），再运行真实 PyInstaller 构建。desktop/集成分支/票据分支及 PR 不使用 paths 过滤，避免悄然不运行；`test_portable_workflow.py` 与 `actionlint` 通过。`.github/workflows/workbench.yml` 未修改，工作树哈希仍为基线 `1b82e171df8e58ee0e3cd238920932d39b7deb98`。 |
| 2 | onedir 便携 ZIP、SHA-256、开发里程碑标识 | **第二轮真实 PyInstaller onedir 构建步骤已成功；packaged 验收失败，不能作为通过产物交付。** `build_portable.py` 只调用 `PyInstaller --onedir`，不是 one-file；`portable_package.py` 创建 ZIP、`.zip.sha256` 和逐项 `.zip.manifest.json`，并在打包后再次校验。包名和 `BUILD-INFO.json` 含 `1.8.0-development-milestone`、完整提交 SHA、run id/attempt，`formal_release=false`。本地仅用伪 PyInstaller 验证编排，不能替代真实构建。 |
| 3 | 发布包排除版本库、用户数据、凭据、测试文档和开发缓存 | **公开命令的反向测试通过；真实包审计待云端。** 测试逐种混入 `.git`、任意/已知命名 JSON/YAML 配置、数据库、日志、`.env`、密钥、测试、文档、意外根文件和 `__pycache__`，均要求打包失败且不产生 ZIP。真实 ZIP 的文件集合、逐项 SHA-256、体积和排除策略由 manifest 记录，待云端复核。`verify` 对最终 ZIP 再应用同一规则；同步重写哈希和 manifest 也不能绕过。根目录仅允许 exe、`_internal`、`BUILD-INFO.json`、LICENSE；任意 `_internal` JSON/YAML 配置和私钥均拒绝，唯一 PEM 例外是运行所需的 `_internal/certifi/cacert.pem` 公共 CA。 |
| 4 | 构建后应用在隔离目录启动、停止、重启保留，不读 runner 私人配置 | **受控脚本测试通过；第二轮真实 exe 验收在 `--add-source` 中文输出处失败，完整 GUI/重启流程未通过。** `check_portable.py` 先核验 ZIP，再解压并只调用其中的 exe；GUI 通过 Win32 可见主窗口与 `WM_CLOSE` 做首次启动/正常关闭和历史后的重启。CLI 添加来源、单次采集和新进程历史查询均显式使用同一个隔离 `--config`。子进程仅继承启动必需的环境白名单，HOME、USERPROFILE、APPDATA、LOCALAPPDATA、TEMP、TMP 与 `BIDMONITOR_DESKTOP_HOME` 全部重定向到临时目录；秘密、代理和其他 `BIDMONITOR_*` 不转发。证据记录绝对 `resolved_home` 和 `resolved_config`，并使用与 workflow 相同的相对 `--evidence-dir` 做回归。独立非 Windows CLI 夹具另检测 runner HOME 和秘密环境泄漏；真实 Windows 路径依据白名单及绝对隔离路径，不把该策略字符串冒充为内容读取监测。 |
| 5 | 至少一次受控真实公开来源由构建后应用执行并记录；实时失败不冒充通过 | **实时验收未运行，不能标记通过。** 常规黑盒使用本机确定性 HTTP 页面，不访问实时网站。只有显式 `workflow_dispatch` 勾选 `live_public_source` 才用同一 ZIP 的 exe 请求公开 HTTPS 来源；实时步骤同样要求 Windows GUI 启动/关闭/重启，实际新增至少一条并在重启后两次历史查询可见，记录 URL、时间、进程退出码、exe SHA-256 和结果。来源失败、零新增、历史不可见或超时均使该次 workflow 失败。本地确定性失败测试已证明 `live-public-source.json` 写 `status=failed` 且命令非零；URL userinfo 在启动和记录前拒绝。 |
| 6 | 只有全部必要步骤成功才通过，排队、未运行和失败可区分 | **工作流语义及静态检查通过；两轮 Actions 失败均已记录，stdio 修复后待重跑。** 测试、构建、受控验收和显式实时验收均无 `continue-on-error`。实时步骤失败会使请求该步骤的 run 失败，失败证据仍上传。常规 run 不宣称实时来源已运行；本文及 JSON 明确区分 `not_run`、`not_requested`、`not_passed`、`passed`。controlled 的 `full_issue_3_acceptance` 固定为 `not_passed_live_pending`，不能在实时来源未运行时把整票写成通过。live 未请求 GUI 时保持 `not_passed_windows_gui_pending`；只有 live 正结果、GUI 两阶段及重启后历史复核全部成功才写 `passed`。job summary 另明示常规 run 的实时来源为 `not_requested`。GitHub 的 queued/running/failure/success 不由脚本改写。 |
| 7 | 不创建正式 Release | **代码审计通过。** 工作流只上传开发里程碑 Actions artifacts，不含 Release 触发器、`gh release`、create/upload Release action 或发布标签。产物元数据明确 `release_channel=development`、`formal_release=false`。 |

## 最小部署清单

ZIP 只有一个 `BidMonitorDesktop/` 根目录：

| 包含项 | 用途 |
| --- | --- |
| `BidMonitorDesktop.exe` | 同一应用入口；无参数启动 GUI，有参数调用既有 CLI/`DesktopApplication` 链路 |
| `_internal/**` | PyInstaller 收集的 Python、Tk、动态库及运行依赖 |
| `BUILD-INFO.json` | 开发里程碑、完整提交、run/attempt、构建时间和平台标识 |
| `LICENSE.txt` | 原应用声明的 MIT 许可证及既有 `© 2025 BidMonitor 开源项目` 归属 |

明确排除 `.git`、`.github`、私人 JSON/YAML、数据库、日志、凭据、`.env`、测试、验收证据、与运行无关的文档、PyInstaller 工作目录、规格文件和 Python 开发缓存；其他意外根文件同样拒绝。公开 CA 证书等运行依赖不因扩展名被误当秘密排除。无密钥运行配置由隔离测试动态生成，不随包附带用户模板。

每个真实产物的 **ZIP 字节数、解压后总字节数、文件数和逐文件 SHA-256** 均在对应 `.zip.manifest.json` 中。第二轮已发生真实 Windows 构建，但 packaged 验收失败导致通过包上传 skipped；当前没有验收通过的产物，故不预填体积。

## 可重复构建与验证

在仓库根目录、带 Tkinter 的 64 位 Windows Python 3.12 环境执行：

```powershell
python -m pip install -r requirements.txt "pyinstaller==6.16.0"
python -m unittest discover -s apps/desktop/tests -v
$commit = (git rev-parse HEAD).Trim()
$epoch = (git log -1 --format=%ct $commit).Trim()
python apps/desktop/packaging/build_portable.py `
  --output-dir dist/issue-3/delivery --work-dir build/issue-3 `
  --commit $commit --run-id local --run-attempt 1 --source-date-epoch $epoch
$archive = (Get-ChildItem dist/issue-3/delivery/*.zip).Single().FullName
python apps/desktop/packaging/check_portable.py `
  --archive $archive --checksum "$archive.sha256" --manifest "$archive.manifest.json" `
  --evidence-dir dist/issue-3/evidence/controlled `
  --mode controlled --require-windows-gui
```

`--source-date-epoch` 固定 ZIP 条目时间和构建时间；不同 run id 会如实产生不同开发标识，因此这里承诺的是可复播的构建/验证过程，不宣称跨 run 字节级相同。控制台子系统是本开发里程碑为捕获同一 exe 的 CLI 结果而保留，不是正式 Release 外观承诺。

实时验收是单独显式操作，默认不执行：

```powershell
python apps/desktop/packaging/check_portable.py `
  --archive $archive --checksum "$archive.sha256" --manifest "$archive.manifest.json" `
  --evidence-dir dist/issue-3/evidence/live --mode live `
  --source-url "https://www.dsf.gov.mo/zh-hans/about/tenderInfo" --keyword "开标"
```

实时结果受当时网站可访问性和页面内容影响；失败不得改写成通过。不要用本机地址、带 userinfo/秘密参数的 URL 或源码入口替代真实公开来源与打包 exe。

## 本轮实际本地检查

在隔离 Python 3.12 环境、指定票据 worktree 执行：

```text
python -m unittest discover -s apps/desktop/tests -v
Ran 57 tests ... OK

actionlint .github/workflows/desktop-windows-portable.yml
退出码 0

git diff --check
退出码 0
```

新增测试遵循 seam：业务入口测试调用真实 `DesktopApplication`/CLI；打包、清单和黑盒验收通过公开脚本命令。伪 PyInstaller 只验证 `--onedir` 参数及输出编排，独立 CLI 可执行夹具只验证隔离、进程控制、结果解析和失败语义。没有在本机运行资源密集 PyInstaller 构建，也没有把 Linux 脚本夹具记录为 Windows 或真实公开来源验收。



## 合并 Issue #5 后的兼容性

本地 `integration/desktop-1.8.0` 的 `44b51d3ada1a4f4dd43058cda40e246a051d4d01` 已通过普通 merge 合入本分支，没有 reset/rebase/push。`application.py`、`browser.py`、`gui.py`、`monitor_core.py`、存储及 #5 测试均保留；`desktop-windows-ui.yml` 与 integration 的 #5 版本完全一致，继续执行全部桌面测试、100%/150% DPI 矩阵、真实 Tk 操作和 JSON/PNG 上传。

#5 将单次采集公开输出中的“已登记采集器”改为“本次初始化采集器”。便携黑盒独立夹具先升级为该新文案并复现解析失败，随后只调整 `check_portable.py` 的结果解析，不回退 #5 行为。portable workflow 仍通过 `python -m unittest discover -s apps/desktop/tests -v` 运行合并后的全部桌面测试。


## 首轮真实云端失败记录（2026-12-29）

首轮云端提交为 `4bbe04111ae5056b942f3663eded1e054759c1e8`。其文件树与本地合并修正后的 `20e2712` 相同，但提交谱系不同；后续已将 `4bbe041` 普通 merge 进本分支，保留真实云端历史。

| Workflow run | 真实结果与边界 |
| --- | --- |
| Portable [52451566125](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52451566125) | **失败。** 34 项测试中 18 失败、3 个非 Windows 脚本夹具按设计 skipped。1 项为 Windows 入口路径反斜杠断言，17 项为子进程中文错误被 stdio 转成字面 `\uXXXX`。PyInstaller 构建、ZIP、打包后受控/GUI 验收全部 skipped，未产生真实便携产物。 |
| Windows UI [52451565990](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52451565990) | **100% 与 150% 两档均失败。** 同样 18 失败、3 skipped；DPI 设置和真实 Tk GUI 均未运行。原上传步骤 `if: always()` 且要求 GUI JSON/PNG，因 GUI 未启动又增加 `No files were found` 错误。本轮不构成任何缩放通过证据。 |
| Workbench [52451566041](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52451566041) | **成功。** 只证明工作台自身检查通过，不替代桌面测试、构建或 GUI 验收。 |

针对性修复保持业务与 onedir 断言不变：

1. 构建编排测试用 `Path` 对象比较真实入口路径，不再把 `/` 当成跨平台路径语义；`--onedir` 存在及 `--onefile` 不存在仍逐项断言。
2. 本地以 `PYTHONUTF8=0`、`PYTHONIOENCODING=ascii:backslashreplace` 先复现同样 17 个中文断言失败。随后测试子进程显式使用 `encoding="utf-8"`、`PYTHONUTF8=1` 和 `PYTHONIOENCODING=utf-8`；相同 hostile 环境下 3/3 打包测试转绿，仍要求真实中文“排除”，未接受转义或删除断言。两个 desktop workflow 也设置上述 UTF-8 环境。
3. UI 测试步骤命名为 `desktop_tests`；GUI evidence 上传改成仅在 `always()` 且该测试 `conclusion == 'success'` 时运行。测试失败时上传 skipped，原测试退出码仍使 run 失败；测试成功后仍保持 `if-no-files-found: error`，没有 GUI JSON/PNG 不会被当作通过。

新增 workflow 约束测试覆盖 UTF-8 和上传门控。本地无法复现 Windows 路径分隔符失败本身，该项以首轮 Windows 日志为红灯；修复后的真实 Windows 测试、构建、GUI 和实时来源均依赖下一轮云端验证，不提前标为通过。


## 第二轮真实构建与 frozen stdio 失败（2026-12-29）

第二轮云端提交为 `009c5584b994585fbcf6afc0ff072badec3e8196`，已普通 merge 进本分支。Portable run [52459427612](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52459427612) 的 **35 项桌面测试和真实 PyInstaller onedir 构建步骤均成功**，证明首轮路径与 stdio 测试问题已在 Windows 收口。

随后 packaged controlled acceptance **失败**：解压后的真实 exe 执行 `--add-source` 时返回 1，stderr 为 `'charmap' codec can't encode characters ... character maps to <undefined>`。日志明确显示 `PYTHONUTF8=1`、`PYTHONIOENCODING=utf-8` 已传入，因此不能只继续调整环境变量。构建后 GUI、历史保留和实时来源不能据此记为通过；通过包上传 skipped，受控失败证据仍上传。

修复位于真实 `launcher.main()`：在任何 CLI/GUI 分派前，对支持的 `sys.stdout` 和 `sys.stderr` 显式调用 `reconfigure(encoding="utf-8", errors="strict")`。没有删除中文、没有把编码改为转义，也没有忽略 exe 非零退出。

新增公开行为测试以 ASCII-like 可配置 stream 执行真实 `main(["--history"])`：修复前首个事件是 `ascii` 写出且没有 configure；修复后 stdout、stderr 先完成 UTF-8/strict 配置，再由真实 CLI 输出中文历史并返回 0。#4 的路径错误中文启动提示和主循环异常不误标契约同时保留。

## 合并 Issue #4 的路径隔离契约

本地 integration `e9e8130ffdc3b4446e6add47436d2d3832507358` 已普通 merge。`application.py` 的显式目录/便携/安装/旧数据只读与迁移闸门，以及 `main.py` 的延迟默认 YAML、`--data-paths` 和 Module 日志路径均保留。packaged 验收继续以 `BIDMONITOR_DESKTOP_HOME` 和显式 `--config` 指向同一绝对隔离目录。

冲突仅在 `launcher.py` 与 `test_launcher.py`。最终无参数 `main()` 保留 #4 GUI 行为，`main([...])` 保留 #3 CLI；真实 `__main__`/PyInstaller 入口显式传 `sys.argv[1:]`，避免 unittest 自身参数被误当成桌面 CLI。合并后先验证 56 项，再加入 stdio 回归，最终共 57 项。

## 独立 Spec 审查与修复

`reviewer-fallback` 对基线 `7672a24` 到审查快照 `88cd87b` 的完整 1626 行 diff 做了一次独立 Spec 审查。主 reviewer 因服务余额不足未执行；fallback 最初受 sibling worktree 权限阻断，随后通过 `.git/opencode-review/` 中的精确只读 diff 完成审查。没有发起第二次整票或整批复审。

审查后追加针对性红绿测试与修复：受控证据不再把实时未运行写成整票通过；实时步骤也强制打包 GUI；Windows 明示跳过 Python 伪 exe 夹具，真实 Windows 验收不替代；最终 ZIP 重跑白名单/排除规则，即使哈希和 manifest 被同步改写也拒绝文档混入；desktop/PR 移除 paths 过滤；GUI 输出改临时文件并在 GUI 重启后再次查询历史。相对 `--evidence-dir` 的高优先级推断在 Python 3.12 实测未复现（`tempfile` 返回绝对路径），仍保留同形回归并显式 resolve、记录绝对 home/config。实时证据上传在 live 步骤被跳过时不再制造额外错误。

这些是对审查意见的修复记录，不代表 reviewer 已对后续修复 HEAD 复审通过；真实云端验证仍为下节待办。

## 待主代理执行的云端验证

需要先获得主代理的推送许可并推送本分支；本子任务不推送、不创建 PR、不关闭 Issue、不合并。推送后：

1. 找到**精确推送提交**对应的 `Desktop Windows portable development build` run，以 `gh run watch <run-id> --exit-status` 跟踪；只有成功才可记录常规构建通过。
2. 下载 development package、SHA-256、manifest 和 controlled evidence，核对 run/head SHA、ZIP 哈希、文件清单、体积、GUI 两个 checkpoint、6 个应用进程及 GUI 重启后的再次历史查询。
3. 在同一提交显式 dispatch 一次实时验收：

   ```bash
   gh workflow run desktop-windows-portable.yml \
     --repo wangyongjing0128/BidMonitor-AI --ref issue/3-windows-portable \
     -F live_public_source=true \
     -F source_url=https://www.dsf.gov.mo/zh-hans/about/tenderInfo \
     -F source_keyword=开标
   ```

4. 实时 run 若 queued/running 就继续等待；若 failed，保留 `live-public-source.json` 和失败状态并排查，不能把常规 controlled run 的成功当作实时成功。实时成功后再把来源、UTC 时间、run URL、新增数、历史数和 artifact 链接补入本文。
5. 首轮 run 结果已如上记录为失败；**修复后 run、真实 ZIP SHA-256/体积和真实公开来源结果仍未运行**。不得据此关闭 #3。

## 范围边界

本票没有实现 #4 的数据目录策略重构、#5 的来源状态界面、#6 的统一版本/更新检查、#13 的托盘与自启动、#14 的安装器/升级/卸载或 #15 的正式文档与 Release。`desktop-windows-ui.yml` 的 #2 缩放证据继续独立有效，本票没有修改它。
