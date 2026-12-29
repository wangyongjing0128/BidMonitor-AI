# Issue #2 验证记录

验证日期：2026-12-29（UTC+08:00）。本记录只覆盖 Issue #2，不代表 Windows 便携包、安装器或其他子票据已经完成。旧完成报告只作为待复核材料；以下结论来自本轮代码审查、重新执行的测试和受控采集。独立 reviewer 因沙箱权限只能读取基线，未对 HEAD 作通过判定；其指出的 GUI 来源校验分叉、启动竞态停止令牌和快照私有标记问题已补充回归测试并修正。

## 验收项对照

| # | 验收项 | 本轮状态与证据 |
| --- | --- | --- |
| 1 | GUI 与 CLI 的单来源单次采集共用 Module，并使用明确运行快照 | **有证据。** `test_cli` 让来源登记、单次采集、历史查询经过同一 `DesktopApplication`；`test_run_uses_an_explicit_snapshot_of_one_source` 验证启动后修改原配置不影响本轮，且 `_legacy_email` 私有标记不进入公共配置或 Adapter。GUI 通过 `save_sources()` 与 CLI 共用名称、URL 和重复校验。真实 Tk 功能冒烟由 GUI 保存一个来源并执行单次采集，随后通过 Interface 查到结果。Windows 真实缩放仍见第 7 项。 |
| 2 | 该链路不在 GUI/CLI 直接修改核心配置、调用私有初始化或分别拼接结果处理 | **代码审计通过。** GUI 的 `_capture_run_config` 调用 `application.snapshot()`，`_do_crawl` 只调用 `application.run_once()`；来源和历史窗口也使用 Module。CLI 同样调用 `register_source()`、`snapshot()`、`run_once()` 与 `query_history()`。该链路没有直接写 `core.config`、调用 `_init_crawlers()` 或在 GUI 拼接通知；通知由 Module 内部组合。 |
| 3 | 确定性 Adapter、临时 SQLite/目录覆盖结果、停止、重启保留 | **10 项测试全部通过。** 覆盖结果查询/CSV、配置快照、GUI 整组来源校验、运行前已置位的停止令牌、活动中停止和重复停止、存储初始化失败后的重试、Adapter 初始化失败后的同实例重试、Module 重建后历史保留。常规测试不访问实时网站、AI 或通知服务。 |
| 4 | 历史结果可从现有用户入口查看，测试不依赖私有 Tk 控件或内部 SQL | **有证据。** 保留「历史结果」菜单及查询/导出页面；公共 Interface 测试覆盖历史与 CSV。Tk 功能冒烟按可见菜单打开历史窗口，并确认两条公告标题实际出现在可见结果表。业务断言不执行内部 SQL。 |
| 5 | 至少一个旧配置和旧数据库样本只读兼容且不修改 | **有证据。** 覆盖旧 GUI JSON、旧 CLI YAML 和旧 SQLite 表；旧数据库额外使用真实旧版会采用的 WAL 模式。读取前后逐文件比较 SHA-256，并检查目录文件集合，确保不会新增 `-wal`/`-shm`。本轮先复现了 WAL 样本产生 sidecar 的缺陷，再以休眠/已检查点数据库的 immutable 只读打开方式修复。 |
| 6 | 至少一个公开来源受控真实采集，记录来源、时间、结果；常规测试不依赖实时网站 | **有证据，范围受限。** 澳门财政局采购资讯页于 2026-12-29 09:40:21–09:40:23（UTC+08:00）提取 50 个链接，以「开标」为关键词新增 16 条；新 CLI 进程随后查询到 16 条，两个退出码均为 0。完整记录见 `evidence/issue-2-controlled-public-source-20261229.json`。这些是开标/开启报价结果链接，发布日期显示未知；未验证详情正文，不承诺持续可用或完整覆盖。 |
| 7 | 核心新增界面为简体中文，并验证 Windows 100%/150% 缩放关键操作可达 | **100% 已通过，150% 未通过。** Runs [52430060930](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52430060930)、[52431493686](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52431493686)、[52433965324](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52433965324) 和 [52434940065](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52434940065) 的 100% job 均通过。第四轮 150% 已在 1920x1080 后取得 DisplayConfig `verified=true`，完整 GUI 实测 `actual_dpi=144`、`tk_scaling=1.998`；但网站源管理「保存并关闭」为 1x1 且不可见，来源未保存，功能验收真实失败。该布局缺陷已按本地真实 144 DPI 红→绿修复，仍需下一次 Windows 云端复验，不能写整体通过。 |

## 确定性测试

标准复播命令（仓库根目录、已安装根依赖）：

```bash
python -m unittest discover -s apps/desktop/tests -v
```

本轮在隔离 Python 3.12 环境针对指定 worktree 执行，结果为 `Ran 10 tests ... OK`。此外，真实 Tk 功能调试执行了：

```bash
python -m apps.desktop.tests.windows_gui_smoke \
  --scale 100 --functional-only --timeout 30 --evidence-dir <隔离证据目录>
```

功能调试结果为 `status=passed`、`windows_acceptance=not_run_functional_only`，覆盖 GUI 保存来源、首次采集、停止、异常状态、异常后重试和历史窗口可见结果。该 Linux 结果不能替代下节的 Windows 验收。

## Windows 100% / 150% 真实 GUI 验收（100% 已通过，150% 未通过）

### 云端 run 52430060930

- Run：https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52430060930 ，HEAD `ae0067e`。
- **100%：通过。** Job [162186994455](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52430060930/job/162186994455)，artifact `18107165520`；JSON 为 `status=passed`、`windows_acceptance=scale_100_passed`、`actual_dpi=96`，6 个操作检查点和 6 张非纯色 PNG 均齐备。
- **150%：失败。** Job [162186994895](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52430060930/job/162186994895)，artifact `18106192202`；JSON 为 `status=failed`、`windows_acceptance=not_passed`、`actual_dpi=96`，0 个操作检查点、1 张失败 PNG。错误明确指出 150% 要求 144，而实际窗口仍为 96；证明仅写 `LogPixels` 在该 hosted 会话未生效。
- 同提交的 Workbench run [52430060976](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52430060976) 已成功，但它不是桌面缩放证据。

### 云端 run 52431493686

- Run：https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52431493686 ，HEAD `dc3aaa2`。
- **100%：再次通过。** Job [162191859255](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52431493686/job/162191859255)，artifact `18106063778`；`actual_dpi=96`，6 个操作检查点和 6 张 PNG 齐备。
- **150%：再次失败。** Job [162191858828](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52431493686/job/162191858828)，artifact `18107022789`；`gui-smoke-150.json` 为 `status=failed`、`actual_dpi=96`，0 个操作检查点、1 张失败 PNG。
- `dpi-override-150.json` 显示参数 1、0、2、-1、-2 的 API `call_succeeded` 全为 true，新进程退出码均为 0，但每个 `actual_dpi` 都为 96，`verified=false`。因此不再使用 SPI override 路径。

### 云端 run 52433965324

- Run：https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52433965324 ，运行记录的 HEAD 为 `150a3b4`。
- **100%：第三次通过。** Job [162200223872](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52433965324/job/162200223872)，artifact `18108545971`；`actual_dpi=96`，6 个操作检查点和 6 张 PNG 齐备。
- **150%：范围不支持，真实失败。** Job [162200224167](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52433965324/job/162200224167)，artifact `18107632526`。唯一活动 source 的 `get_result=0`、`current=100`、`recommended=100`、`maximum=125`，目标相对索引为 2、最大允许为 1，因此未调用 SET，`verified=false`；GUI 最终仍以 `actual_dpi=96` 失败。不是权限错误。

### 云端 run 52434940065

- Run：https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52434940065 ，运行记录的 HEAD 为 `aed068c`。远端曾因 Git 网络故障通过 API 建立同树不同 SHA 的提交；本地未 reset/rebase，后续同步由主代理处理。
- **100%：通过。** Job [162203540897](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52434940065/job/162203540897)，artifact `18108024334`；6 个操作检查点和 6 张 PNG 齐备。
- **150%：DPI 已成功，功能失败。** Job [162203540425](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52434940065/job/162203540425)，artifact `18108677643`。`Set-DisplayResolution` 成功，CIM 与 `GetSystemMetrics` 均为 1920x1080；重新枚举后 source maximum=175，SET 返回 0，新进程 `actual_dpi=144`，DisplayConfig `verified=true`。
- 完整 GUI 主窗口为 720x920，`actual_dpi=144`、`tk_scaling=1.99803343166175`；但「保存并关闭」只有 1x1、`visible_in_scroll_viewport=false`，最终 `custom_sites` 为空并触发断言失败。本轮结论是 **DPI 自动化成功、核心操作不可达、验收未通过**。
- 修复采用底部按钮区先 pack、Notebook 后占用剩余滚动区域，保留现有页面结构。修复前本地 Xvfb 真实 144 DPI 重现同样的 1x1 与断言失败；修复后 144 DPI 下保存按钮为 165x46，6 检查点/6 PNG 全绿。加强后的 smoke 还检查全选、取消全选、编辑、删除、取消和自定义添加对话框按钮；本地 96/144 DPI 均通过，但不替代 Windows 复验。

可复用入口为 `apps/desktop/tests/windows_gui_smoke.py`。它使用临时数据目录、确定性采集 Adapter、无网络通知 Adapter、关闭的 AI 和 dummy 联系人；不读取真实凭据，不访问真实网络或通知服务。它按可见中文控件操作真实 Tk 页面，滚动关键按钮进入视口，采集 PNG 截图、截图 SHA-256、控件几何、实际 DPI、操作检查点和历史结果 JSON。业务结果只通过 `DesktopApplication` 查询。

在 **Windows 10/11 的真实交互桌面** 中分别设置系统显示缩放为 100% 和 150%，必要时注销并重新登录，然后从新进程各运行一次：

```powershell
py -3.12 -m apps.desktop.tests.windows_gui_smoke --scale 100 --evidence-dir artifacts\issue-2\scale-100
# 在系统设置中改为 150%，按 Windows 提示重新登录后：
py -3.12 -m apps.desktop.tests.windows_gui_smoke --scale 150 --evidence-dir artifacts\issue-2\scale-150
```

脚本使用 `GetDpiForWindow` 核验 100%=96 DPI、150%=144 DPI；不匹配会失败，不会伪造通过。`--functional-only` 只能用于非 Windows 功能调试，其 JSON 永远写入 `windows_acceptance=not_run_functional_only`。

**证据状态：100% 的 Windows PNG/JSON 通过证据已存在；150% 只有真实失败证据。** 独立工作流 `.github/workflows/desktop-windows-ui.yml` 以非 fail-fast 矩阵运行 100% 和 150%，调用上述入口，并在成功或失败时上传 `gui-smoke-100.json`、`gui-smoke-150.json` 及 PNG。它不是 #3 的 PyInstaller 打包工作流，也不修改 `workbench.yml`。

工作流在每用户 `HKCU\Control Panel\Desktop` 写入 `Win8DpiScaling`/`LogPixels` 作为 DPI 请求，但不注销、不把注册表值当作生效证据；smoke 仍以真实窗口 DPI 为最终判定。若 Windows 要求注销，hosted 150% 任务应真实失败并上传失败证据；run 52430060930 已实际呈现这一结果。

当前 workflow 在 hosted CI 专用 150% job 中先检查并调用一次 Windows Server 自带 `Set-DisplayResolution -Width 1920 -Height 1080 -Force`，参考 [actions/runner-images#2935](https://github.com/actions/runner-images/issues/2935#issuecomment-799501809)。`display-resolution-150.json` 记录命令是否可用、输出/异常，以及调用后的 CIM 与 `GetSystemMetrics` 最终分辨率；返回成功本身不算分辨率或 DPI 已生效。

随后重新执行 `QueryDisplayConfig(QDC_ONLY_ACTIVE_PATHS)`，获取活动路径的 adapter/source，GET type=-3 读取新的 min/current/max 并计算 recommended，再按 `DPI_VALS=[100,125,150,...]` 求目标 150% 的相对索引，最后以 SET type=-4 调用 `DisplayConfigSetDeviceInfo`。实现参考 Unlicense 的 [imniko/SetDPI 固定提交 fb11d54403d825a38c96314d081af66ca00522a9](https://github.com/imniko/SetDPI/tree/fb11d54403d825a38c96314d081af66ca00522a9)，仅以 Python `ctypes` 调用系统 user32，没有运行时下载或第三方可执行依赖，也不进入产品。

GET/SET 返回成功不等于缩放生效。每个已 SET 的 source 都会启动新的 Python/Tk 进程，以 `GetDpiForWindow` 实测；只有 144 才将 `displayconfig-dpi-150.json` 标为 `verified=true`，随后完整 smoke 再独立验证。不支持、权限失败、范围不足或新进程不是 144 都会记录真实返回码/错误并最终失败，不会跳过。“1920x1080 + 重新枚举 DisplayConfig”已由 run 52434940065 证明可在 hosted runner 实测 144，不再继续尝试其他 undocumented 偏方。若其他 runner 的分辨率或 source 范围不支持，仍保留真实失败；人工备选是交互式 Windows 环境或预先设置好 150% 的 Windows self-hosted x64 runner，必要时注销重登。当前剩余工作是布局修复后的 Windows 150% 完整复验；截图为纯色仍会失败，主代理负责后续推送和观察云端结果。150% 的 6 个检查点与 PNG 全部通过前，第 7 项不得整体标记通过。

## 受控真实公开来源采集

最新正结果采集使用 `/tmp/opencode/bidmonitor-issue-2-controlled-dsf` 下的独立配置和数据库，普通 HTTP、单列表页、无 Chrome、无 AI、无通知：

- 来源：澳门特别行政区政府财政局「采购资讯」。
- URL：https://www.dsf.gov.mo/zh-hans/about/tenderInfo
- 时间：2026-12-29 09:40:21–09:40:23（UTC+08:00）。
- 结果：提取 50 个链接，「开标」命中并新增 16 条，`failed_sites` 为空，采集退出码 0；新进程历史查询共 16 条，退出码 0。
- 边界：只证明当时的列表请求、通用链接解析、关键词筛选、入库和重启进程查询。标题是开标/开启报价结果，发布日期未提取；没有请求或验证 PDF/详情内容。

旧记录中香港财经事务及库务局「招标公告」页面于 08:50 请求成功、提取 57 个链接但新增 0 条。它只证明请求和空结果处理链路执行，**不作为已验证公告正结果证据**。此前中国政府采购网 403、中国采购与招标网 405 等尝试也均不作为成功采集证据。

实时来源结果不会被写进常规测试预期，常规 CI 不依赖上述网站。
