# Issue #3 验证记录

验证日期：2026-12-29（UTC+08:00）。**Issue #3 的七项验收全部通过。** 最终云端提交为 `1e6efb26bdbcddefcd202ec6eec5b5aa45ebe66a`；本记录覆盖真实 Windows PyInstaller `onedir` 便携 ZIP、哈希、构建后核心流程、受控本机来源、显式真实公开来源、GUI 重启和数据显示缩放证据。

产物是 **`1.8.0-development-milestone` 开发里程碑**，`release_channel=development`、`formal_release=false`。所有文件仅作为 GitHub Actions artifacts 留存；本工作流不创建、也不代表正式 Release。

## 最终云端证据索引

| 范围 | Run / Job | 可查询 Artifact ID | 真实结果 |
| --- | --- | --- | --- |
| 常规便携构建与受控验收 | Run [52461557931](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52461557931)；Job [162291439747](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52461557931/job/162291439747) | 开发包 [18120221417](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52461557931/artifacts/18120221417)；controlled 证据 [18119951381](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52461557931/artifacts/18119951381) | `success`；57 项测试、真实 onedir/ZIP、受控 exe/GUI 核心流程全部成功 |
| 显式实时公开来源验收 | Run [52461992648](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52461992648)；Job [162292867377](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52461992648/job/162292867377) | 开发包 [18118758850](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52461992648/artifacts/18118758850)；controlled [18119537499](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52461992648/artifacts/18119537499)；live [18119587444](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52461992648/artifacts/18119587444) | `workflow_dispatch`、`success`；真实公开来源、GUI、重启历史和整票状态均通过 |
| Windows UI 100% | Run [52461558018](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52461558018)；Job [162291440291](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52461558018/job/162291440291) | [18120575204](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52461558018/artifacts/18120575204) | `actual_dpi=96`；9 个操作检查点、9 张非纯色截图、历史 2 条 |
| Windows UI 150% | 同一 Run；Job [162291440729](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52461558018/job/162291440729) | [18120495309](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52461558018/artifacts/18120495309) | `actual_dpi=144`；9 个操作检查点、9 张非纯色截图、历史 2 条 |
| 工作台独立回归 | Run [52461557960](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52461557960)；Job [162291440366](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52461557960/job/162291440366) | 无 artifact | `success`；只作为工作台自身回归，不替代桌面证据 |

以上 run 的 `headSha` 均为最终云端提交。Artifacts 按工作流保留 14 天；即使后续过期，run/job/artifact ID 仍可追溯其原始归属。

## 验收项逐项结论

| # | 验收项 | 最终状态与证据 |
| --- | --- | --- |
| 1 | 独立 Windows 工作流在 desktop 分支和 PR 运行桌面测试与真实便携构建，不改工作台工作流 | **通过。** `desktop-windows-portable.yml` 覆盖 desktop、集成/票据分支和 PR；run 52461557931 的 Job 162291439747 完成 57 项桌面测试与真实 PyInstaller 构建。3 个 Python 脚本编排夹具在 Windows 明示 skipped，真实 exe 验收由后续打包步骤完成。`workbench.yml` 未改，Workbench run 52461557960 独立成功。 |
| 2 | onedir 便携 ZIP、对应 SHA-256、清楚的开发里程碑标识 | **通过。** 真实 `PyInstaller --onedir` 构建并生成 ZIP、`.zip.sha256` 和逐项 manifest；包内 `BUILD-INFO.json` 记录完整提交、run id/attempt、`1.8.0-development-milestone` 和 `formal_release=false`。最终体积与哈希见下节。 |
| 3 | 排除版本库、用户数据、凭据、测试文档和开发缓存 | **通过。** 真实包在构建和最终 ZIP 验证时均应用根目录白名单及排除规则。根目录只含 exe、`_internal`、`BUILD-INFO.json`、LICENSE；manifest 逐项记录 1656 个文件的路径、大小和 SHA-256。用户数据、数据库、日志、秘密、测试、验收证据和开发缓存不属于交付内容；公共 CA 仅作为运行依赖保留。 |
| 4 | 构建后应用在隔离目录启动、停止、重启保留，不读 runner 私人配置 | **通过。** 常规 controlled 证据 18119951381 和实时证据 18119587444 各有 6 个 `packaged-windows-exe` 进程，退出码全部为 0；GUI 初启与重启均观察到可见主窗口、`WM_CLOSE` 和退出码 0。CLI/GUI 使用同一绝对隔离 home/config，环境采用白名单，业务只执行已核验 ZIP 中解压的 exe。 |
| 5 | 至少一次真实公开来源由构建后应用执行并记录，实时失败不能冒充通过 | **通过。** 显式 dispatch run 52461992648 的 live artifact 18119587444 为 `status=passed`、`live_public_source=passed`、`full_issue_3_acceptance=passed`。澳门财政局列表页实际新增 16 条，GUI 重启前后历史均为 16 条；来源范围限制见下文。失败路径仍有非零退出和 `failed` 回归测试。 |
| 6 | 只有全部必要步骤成功才通过，状态可区分 | **通过。** 常规和实时 run 都是 `completed/success`，必要测试、构建、controlled 和显式 live 步骤无 `continue-on-error`。controlled 单独只声明受控范围；完整通过由实时证据中的 GUI、实时正结果和重启历史共同成立。历史失败 run 与最终成功 run 分别保留，不覆盖结论。 |
| 7 | 不创建正式 Release | **通过。** 工作流只上传开发里程碑 Actions artifacts；不含 Release 触发器、发布标签或 Release 创建/上传命令。`formal_release=false` 与开发标识同时进入产物元数据。 |

## 真实产物、体积与最小部署

主代理下载并核对的实时 run 开发包 manifest：

| 字段 | 核验值 |
| --- | --- |
| 便携 ZIP 体积 | **27,582,685 bytes** |
| `manifest.archive_sha256` | `35209d2cc038e7e50a196fe8328b272ffea5481aaf73c294ec5014eeb18f194a` |
| 文件数 | **1656** |
| 总未压缩体积 | **56,503,686 bytes** |
| 开发包 artifact | **18118758850**（run 52461992648） |

ZIP 只有一个 `BidMonitorDesktop/` 根目录：

| 包含项 | 用途 |
| --- | --- |
| `BidMonitorDesktop.exe` | 无参数 GUI、有参数 CLI 的同一应用入口；启动分派前将支持的 stdout/stderr 显式配置为 UTF-8/strict |
| `_internal/**` | Python、Tk、动态库、公开 CA 和其他运行依赖 |
| `BUILD-INFO.json` | 开发里程碑、提交、run/attempt、构建时间和平台 |
| `LICENSE.txt` | MIT 许可证及既有 `© 2025 BidMonitor 开源项目` 归属 |

明确排除 `.git`、`.github`、私人配置、数据库、日志、凭据、测试、验收证据、与运行无关的文档、PyInstaller 工作目录、规格文件及开发缓存。无密钥测试配置只存在于隔离验收目录，不进入 ZIP。

## 构建后核心流程与实时来源范围

### 常规 controlled

- Artifact：18119951381；时间：2026-12-29 06:06:49–06:06:56 UTC。
- 本机 HTTP 来源仅请求一次 `/notices`，提取 2 个链接，关键词命中并新增 1 条。
- 新进程历史为 1 条；真实 GUI 正常关闭并重启后，再次历史查询仍为 1 条。
- 6 个打包 exe 进程均退出 0；`windows_gui_acceptance=passed`。
- 常规 CI 不依赖实时网站，controlled 结果不冒充公开互联网证据。

### 显式 live

- 来源：澳门特别行政区政府财政局「采购资讯」，`https://www.dsf.gov.mo/zh-hans/about/tenderInfo`。
- Artifact：18119587444；时间：2026-12-29 06:10:40.869893–06:10:49.737755 UTC（14:10:40–14:10:49，UTC+08:00）。
- 实际提取 50 个列表链接，以「开标」为关键词新增 16 条；1 个来源完成并标记本次验证成功。
- 首次新进程历史 16 条；真实 GUI 重启后再次查询仍为 16 条。
- 6 个打包 exe 进程均退出 0，GUI 初启/重启均通过，`full_issue_3_acceptance=passed`。
- **范围限制：**只证明当时一个公开列表页、通用链接解析、关键词筛选、SQLite 入库及重启查询。标题为「开标/开启报价结果」，发布日期显示未知；未把详情正文或 PDF 内容纳入本次验证。本次验证不承诺来源持续可用、全部栏目覆盖或全国来源覆盖。

## Windows UI 与工作台边界

最终 UI run 52461558018 的两档均实际完成 #5 扩展后的核心界面检查：空来源错误、登记/验证状态、失败与部分采集、历史结果及关键操作可达。100% 实测 96 DPI，150% 实测 144 DPI，各 9 个操作检查点和 9 张截图；不是仅凭 workflow 配置推断。

`desktop-windows-ui.yml` 保留完整桌面测试、真实 DPI 检查、GUI 操作和 JSON/PNG 证据上传。测试失败时不会上传空 GUI 证据；测试成功后缺少证据仍会失败。Workbench run 52461557960 成功，但其结果只用于团队工作台回归。

## 可重复构建与验证

在仓库根目录、带 Tkinter 的 64 位 Windows Python 3.12 环境：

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

显式实时复播命令：

```powershell
python apps/desktop/packaging/check_portable.py `
  --archive $archive --checksum "$archive.sha256" --manifest "$archive.manifest.json" `
  --evidence-dir dist/issue-3/evidence/live --mode live `
  --source-url "https://www.dsf.gov.mo/zh-hans/about/tenderInfo" --keyword "开标" `
  --require-windows-gui
```

`--source-date-epoch` 固定 ZIP 条目时间和构建时间；run id/attempt 会如实变化，因此不宣称不同 run 字节级相同。实时结果受当时网站与页面内容约束，失败必须保留真实失败状态。

## 历史失败与修复闭环

| 历史 Run | 失败原因与修复 |
| --- | --- |
| Portable [52451566125](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52451566125) | 34 项中 18 失败：Windows 路径分隔符断言 1 项、中文 stdio 转义 17 项。改用 `Path` 语义比较，并为子进程和两个 desktop workflow 显式设置 UTF-8；保留 onedir 与中文断言。 |
| UI [52451565990](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52451565990) | 同样测试失败，空 GUI 上传又增加 No files 错误。上传改为在测试成功后才要求 GUI JSON/PNG；测试自身失败仍使 run 失败。 |
| Portable [52459427612](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52459427612) | 35 项测试和真实构建成功，frozen exe 中文输出遇 `charmap`。真实 launcher 在分派前显式 reconfigure stdout/stderr 为 UTF-8/strict；最终 run 52461557931 与 52461992648 已通过完整验证。 |

合并 #4/#5 时保留显式/便携/安装/旧数据只读路径、来源验证状态及公开 CLI 文案。launcher 同时保留 #4 GUI 启动契约与 #3 CLI 分派，真实包入口显式传递进程参数。

独立 Spec 审查曾覆盖 `7672a24..88cd87b`，指出的整票状态语义、最终 ZIP 审计、隔离证据和 GUI 可靠性问题均有针对性回归及修复。本地最终确定性检查为 57 项通过，两个 desktop workflow 的 actionlint 和差异检查通过；最终用户可观察结论来自上述真实 Actions run。

## 范围边界

本票交付的是开发里程碑便携 ZIP 与云端验收，不包含每用户安装器、升级/卸载、正式更新检查、正式 1.8.0 文档汇总或正式 Release。#4/#5 的合入行为及回归得到保留；其他产品能力仍按各自票据验收，不从本包推导其完成状态。
