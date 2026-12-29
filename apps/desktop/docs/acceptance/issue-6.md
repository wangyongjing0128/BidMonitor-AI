# Issue #6 验证记录

验证日期：2026-12-29。工作分支为 `issue/6-version-update`，初始基准为 `6a389d0db87842d073bae40404579c8b88e08b4e`，其中已包含 #2/#3/#4/#5。后续云端提交 `3d4fb6590545e1ed7faf2ffc3d54b128adcb0119` 已完成 Windows 100%/150% UI 验收，但 portable 因验收脚本字段覆盖失败；本文另记录该真实失败及修复回归。**当前修复 HEAD 尚未推送或云端复验；真实 Releases 与 #14 安装器仍未执行。**

## 实现与测试边界

- 唯一版本来源是 `bidmonitor_desktop/version.py` 的 `VERSION = "1.8.0"` 与 `BuildVersion`。当前通道为 development，展示版本派生为 `1.8.0-dev`；开发构建另外携带完整 40 位提交。
- `DesktopApplication.version_info()` 向窗口标题、关于和更新窗口提供同一身份。源码运行只读执行 `git rev-parse HEAD`；冻结应用读取 exe 旁置的 `BUILD-INFO.json`。Git 查询不访问网络。
- `DesktopApplication.check_for_updates()` 是唯一业务检查入口。生产 `GitHubReleasesAdapter` 只在调用该入口时请求 `https://api.github.com/repos/wangyongjing0128/BidMonitor-AI/releases/latest`，没有 upstream 更新地址，也不读取 GitHub 凭据。
- 版本比较按 SemVer 的核心数值段和预发布规则处理，可选 `v` 前缀不造成字符串比较错误；开发版 `1.8.0-dev` 可以看到正式 `1.8.0`，相同或更旧版本返回无新版。
- `update_available`、`no_update`、`network_error`、`invalid_response` 是四种不同结果。网络/HTTP 失败与非法 JSON、非法版本、非文本说明、非 Fork 页面都不会被写成无新版；每次新检查先使旧下载授权失效。
- `open_update_download(consent=False, release_url=None)` 默认不执行任何操作。只有当前结果确实为新版、显式 `consent=True` 且 `release_url` 与用户确认的地址完全相同，才由 Adapter 请求系统浏览器打开该 Fork 的 Release 页面。确认窗口为模态，新的检查会关闭旧确认窗口，避免“看见 A、实际打开 B”。它**不下载文件、不运行安装器、不修改本机数据**。
- GUI 只有用户点击“检查更新”菜单才创建后台检查。新版窗口展示当前版本、开发标识、完整提交、新版本和可滚动更新说明；“打开下载页面”之后另有“确认打开/取消”窗口。取消、未确认、无新版和失败均不打开页面。
- 主测试 seam 是 `DesktopApplication`；采集、通知和更新 Adapter 均为确定性实现。生产更新 Adapter 也通过伪传输/伪浏览器在主 Interface 下测试，常规测试没有真实 Releases 请求。
- 便携打包脚本直接消费同一 `BuildVersion`。ZIP 文件名、`BUILD-INFO.json` 和 manifest 同步记录版本与提交，verify 命令交叉核对这些字段。打包黑盒流程还把包内身份转换为期望窗口标题，在真实 Windows GUI 启动时核对。
- 未改团队工作台，未新增安装、升级备份、卸载或自动下载能力；这些仍属于 #14 或后续发布票据。

## 验收项逐项证据

| # | 验收项 | 本提交证据与真实状态 |
| --- | --- | --- |
| 1 | 窗口、关于、更新检查和便携产物同源；开发标识和完整提交 | **实现并经本地测试及真实打包初启验证。** 主 Interface、冻结读取、ZIP/构建信息/manifest 均有回归。云端提交 `3d4fb659` 的便携包核验通过，初启真实标题逐字等于包内身份 `招标信息监控系统 · 1.8.0-dev · 开发构建 · 3d4fb6590545e1ed7faf2ffc3d54b128adcb0119`。后续重启失败是脚本把公告标题写入期望窗口字段，不是版本身份漂移；修复见下文。 |
| 2 | 仅用户主动操作联网，目标仅为发布方 Fork Releases | **实现并经确定性测试。** 构造应用、读取版本、启动及打开关于后 Adapter 调用均为 0；四次结果只在四次菜单操作后产生。生产 Adapter 伪传输断言唯一 API URL 是 Fork 的 `/releases/latest`，打开地址也与标签及 Fork 精确匹配。 |
| 3 | 新版、无新版、网络失败、非法响应不同且真实 | **实现并经本地测试。** 主 Interface 分别断言四个状态及不同中文文案；网络失败包含实际 Adapter 原因，非法版本/JSON/字段/URL 均显示“无法确认是否有新版本”，不会写成无新版。真实 Tk 功能冒烟逐项阅读四种窗口。 |
| 4 | 新版展示版本和说明，下载/后续安装需确认且不静默 | **实现到 Release 下载入口为止。** 主 Interface 和 GUI 均验证版本与中文说明；默认、拒绝和取消不打开页面，只有二次确认后记录一次 Fork Release 打开请求。没有下载或安装实现，GUI 明示“不自动下载、安装或修改本机数据”。 |
| 5 | 启动不自动检查，upstream 不作为更新源 | **实现并经测试。** 启动/关于阶段更新调用为 0；生产代码的更新 URL 只包含 `wangyongjing0128/BidMonitor-AI`。非 Fork `html_url` 被列为非法响应，不能进入确认或打开边界。 |
| 6 | 主 Interface 通过更新 Adapter 覆盖比较和错误，常规 CI 不请求真实 Releases | **72 项桌面确定性测试通过。** 覆盖同版、旧版、开发到正式、数值段 `1.10.0 > 1.8.0`、预发布、网络/HTTP 协议错误、非法响应、固定 URL 和确认 URL 竞态；真实 HTTP 传输由伪对象替代。 |
| 7 | 更新弹窗在 Windows 100%/150% 可读且操作可达 | **云端提交 `3d4fb659` 两档通过。** UI run [52475475068](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52475475068) 的 100% job `162337036452` 实测 96 DPI，150% job `162337036890` 实测 144 DPI；各 17 个操作检查点、15 张 PNG，覆盖新版、确认/取消、无新版、请求失败和非法响应。Artifact 分别为 `18124728049`、`18124933841`。该结论属于 `3d4fb659`，不冒充当前修复 HEAD 的云端结果。 |

## TDD 复现与结果

基准在隔离 Python 3.12 环境先运行，57 项通过。关键红→绿记录：

1. 版本身份测试先因 `DesktopApplication.version_info` 不存在而失败；加入唯一版本模块和 Interface 后通过。
2. 真实 Tk 冒烟先证明窗口标题不等于统一开发身份；接入标题和关于后通过。
3. 便携清单测试先因缺少 `manifest["version"]` 失败；打包和核验接入 `BuildVersion` 后通过。
4. 新版测试先因不接受 `update_adapter` 失败；接入手动检查、说明和确认边界后通过。
5. 网络测试先让 `UpdateNetworkError` 逸出；增加独立网络结果后通过，且旧下载入口被清除。
6. 非法响应测试首次得到 4 个异常和 1 个 upstream 被误认新版的失败；统一非法响应及 Fork URL 校验后全部通过。
7. 旧占位更新框是模态“暂无新版本”，无法执行新 GUI 场景；替换为应用内结果窗口后完成全部四种状态。中途一次失败来自测试把已隐藏的下载按钮当成可见按钮，断言修正为 `winfo_ismapped()`，生产可见行为未放宽。
8. 云端失败后新增 `test_public_command_keeps_window_title_separate_from_notice_title`，通过 `check_portable.main()` 公共命令入口执行真实 ZIP 核验和脚本 CLI 流程，只替换 Win32 驱动为参数记录器。修复前精确复现：initial 为完整窗口标题，restart 却变成“无人机巡检服务采购公告”；分离 `expected_window_title` 与 `expected_notice_title` 后初启/重启均为完整身份。真实窗口的逐字相等断言保留，未接受任意标题。非 Windows 记录器的临时结果不上传、不算 Windows GUI 通过。

最终确定性命令：

```bash
python -m unittest discover -s apps/desktop/tests -v
```

结果：**72 项通过，0 失败/错误**。其中 4 个非 Windows 便携编排测试使用脚本夹具；新增的公共命令回归只记录 Win32 驱动收到的标题参数，临时结果不上传。它们均不冒充 Windows exe 验收。

真实 Tk 功能调试命令：

```bash
xvfb-run -a python -m apps.desktop.tests.windows_gui_smoke \
  --scale 100 --functional-only --timeout 45 --evidence-dir <隔离目录>
```

结果为 `status=passed`、`windows_acceptance=not_run_functional_only`、`actual_dpi=null`；17 个操作检查点、15 张非纯色 PNG、4 次主动更新检查、仅 1 次经确认的内存页面打开记录。人工查看新版和确认截图，版本、完整提交、说明及操作文字可读。**这不是 Windows 证据；Windows 100%/150% 结论只来自下述云端 run。**

## 独立审查与修复

主 `reviewer` 因服务余额不足未执行；同一票的 `reviewer-fallback` 随后实际读取并对照了全部改动文件，完成一次静态 Spec 审查。fallback 环境没有 shell，**未独立复跑测试**；本文的 72 项结果来自主实现会话。本票没有再发起第二次独立复审。

审查发现及闭环：

1. 损坏但可解析的 `BUILD-INFO.json`（数组或数字提交）曾导致 `AttributeError`。新增主 Interface 回归，类型校验后诚实降级为“提交未知”，不再 traceback。
2. `http.client.IncompleteRead` 和非字节响应曾逸出四态。现在 HTTP 协议异常归入请求失败，非字节内容归入非法响应；均有确定性回归。
3. 旧确认窗口与新检查结果曾可能共享最新 URL。现在确认绑定精确 `release_url`，旧 URL 即使带 `consent=True` 也返回 False；确认窗口设模态，新检查销毁旧确认窗口。
4. HTTP 错误不再笼统写成用户“网络失败”：用户看到“请求失败”及实际 `HTTP <status>`，仍不误报无新版。合法 GitHub 标签 URL 的等价百分号编码得到兼容，但 Fork、标签、query 和 fragment 校验仍 fail-closed。
5. 便携黑盒的期望标题改用同一 `BuildVersion`；删除说明区重复的垂直滚动条；无新版、网络失败和非法响应均断言没有可见下载按钮。
6. `issue/6-version-update` 已加入便携工作流 push 分支（由获准推送触发；本次修复没有推送）；工作流测试新增禁止 `--functional-only` 的守卫，上传注释与真实条件一致。

审查所列“未来 stable 包在旁置元数据损坏时的通道回退”属于尚未实现的正式发布路径；当前打包器只产生 development，未来切换正式通道必须修改同一源码通道常量，不能仅伪造包内字段。每次源码构造只读运行一次本地 `git rev-parse HEAD`，这是已知的提交发现方式，不联网，也不代表非 Git 目录能取得完整提交。

## 云端提交 3d4fb659 的真实证据

以下 run 的 `headSha` 均为 `3d4fb6590545e1ed7faf2ffc3d54b128adcb0119`，分支均为 `issue/6-version-update`：

| 范围 | Run / Job / Artifact | 真实结果 |
| --- | --- | --- |
| Windows UI 100% | Run [52475475068](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52475475068)；Job `162337036452`；Artifact `18124728049` | `success`；`actual_dpi=96`、`scale_100_passed`，17 个检查点、15 张 PNG，4 次更新均为确定性 Adapter。 |
| Windows UI 150% | 同一 Run；Job `162337036890`；Artifact `18124933841` | `success`；`actual_dpi=144`、`scale_150_passed`，17 个检查点、15 张 PNG。 |
| Windows portable | Run [52475475098](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52475475098)；Job `162337036719`；失败证据 Artifact `18126160338` | **失败。** 桌面测试、真实 PyInstaller onedir 构建和 ZIP 前置核验成功；初启窗口标题与完整提交一致。重启时 `expected_title` 被公告标题覆盖，报错明确为“期望 '无人机巡检服务采购公告'，实际完整窗口标题”。该失败不能记为 portable 通过。 |
| Workbench | Run [52475475042](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52475475042)；Job `162337036177` | `success`；只证明 Workbench 自身回归，不替代桌面便携验收。 |

字段覆盖已通过公共命令回归复现并修复：包内 `BUILD-INFO.json` 先生成 `expected_window_title`，公告匹配改用独立的 `expected_notice_title`。初启和重启继续调用同一个真实 Windows 窗口驱动，并以逐字相等核对标题；没有删除断言、跳过重启或接受任意标题。当前修复只经本地 72 项测试和 actionlint 验证，新的 portable 云端结果仍待推送后产生。

## 明确未运行 / 不宣称

- **当前修复 HEAD 的 GitHub Actions：未运行。** 上述 UI 成功和 portable 失败均属于云端提交 `3d4fb659`；本次没有推送，因此没有修复 HEAD 的 run/job/artifact。
- **修复后的真实 Windows portable 重启核验：未运行。** `3d4fb659` 已证明真实构建、包核验和初启标题正确，但 run `52475475098` 最终失败；只有新 HEAD 的 portable 复验成功才能关闭该失败边界。本地脚本夹具与 Win32 参数记录器不替代该验收。
- **真实 GitHub Releases：未请求。** 这是常规测试的明确边界，不将伪传输结果冒充线上 Release 状态。
- **安装器、实际文件下载、安装、升级备份/恢复和卸载：未实现、未运行。** #14 才处理安装器，本票只交付用户确认后的 Release 下载入口。
