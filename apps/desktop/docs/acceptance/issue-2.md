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
| 7 | 核心新增界面为简体中文，并验证 Windows 100%/150% 缩放关键操作可达 | **通过。** 最终 GitHub Actions run [52436470682](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52436470682) 中，100% 实测 `actual_dpi=96`、150% 实测 `actual_dpi=144`；两者均为 `status=passed`，各有 6 个操作检查点、6 张 PNG 和 2 条历史结果。150% 使用 1920x1080，`tk_scaling=1.99803343166175`，DisplayConfig 证据为 `verified=true`。新增错误状态与冒烟文本使用简体中文。 |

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

## Windows 100% / 150% 真实 GUI 验收（已通过）

### 最终云端证据：run 52436470682

- Run：https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52436470682
- 云端 HEAD：`3dc9e7a5d725fde3cd03331502ca25476f0817e3`；整个 Desktop Windows UI smoke run 为 `success`。
- 同 HEAD 的 Workbench run [52436470752](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52436470752) 也为 `success`，但桌面缩放结论仅来自下列 Desktop UI artifacts。

| 缩放 | 可核对 Job / Artifact | 实际结果 |
| --- | --- | --- |
| 100% | Job [162208680882](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52436470682/job/162208680882)；Artifact [18110300151](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52436470682/artifacts/18110300151) | `status=passed`、`windows_acceptance=scale_100_passed`、`actual_dpi=96`；6 个操作检查点、6 张非纯色 PNG，历史共 2 条。主窗口 720x688，屏幕 1024x768。 |
| 150% | Job [162208680127](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52436470682/job/162208680127)；Artifact [18108822606](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52436470682/artifacts/18108822606) | `status=passed`、`windows_acceptance=scale_150_passed`、`actual_dpi=144`；6 个操作检查点、6 张非纯色 PNG，历史共 2 条。主窗口 720x920，最终屏幕 1920x1080，`tk_scaling=1.99803343166175`；`displayconfig-dpi-150.json` 为 `verified=true`。 |

两档均实际覆盖 GUI 保存来源、单次采集与 Interface 查询、活动中停止、异常状态、异常后重试和历史窗口可见结果。网站源管理的全选、取消全选、添加、编辑、删除、保存/取消，以及自定义添加对话框的确定/取消均保留可见几何检查。业务结果只通过 `DesktopApplication` 查询；采集和通知使用无真实外部效果的 Adapter。

### 可复用方式与证据边界

独立工作流 `.github/workflows/desktop-windows-ui.yml` 以非 fail-fast 矩阵运行 100%/150%，调用 `apps/desktop/tests/windows_gui_smoke.py` 并上传 JSON/PNG；它不是 #3 的 PyInstaller 打包工作流。脚本使用临时数据目录、无网络通知 Adapter、关闭的 AI 和 dummy 联系人，不读取真实凭据，不访问真实网络或通知服务。

100%=96 DPI、150%=144 DPI 均由新进程中的真实 Tk 窗口调用 `GetDpiForWindow` 验证；不匹配或截图为纯色都会失败。150% CI 使用 Windows Server `Set-DisplayResolution` 请求 1920x1080，再重新枚举 DisplayConfig source，按 GET=-3 返回的 recommended/min/max 计算相对索引并 SET=-4。命令或 SET 返回成功不直接视为通过，最终 DPI 和完整 GUI 操作才是验收依据。

人工复播仍可在交互式 Windows 中分别设置系统缩放后运行：

```powershell
py -3.12 -m apps.desktop.tests.windows_gui_smoke --scale 100 --evidence-dir artifacts\issue-2\scale-100
py -3.12 -m apps.desktop.tests.windows_gui_smoke --scale 150 --evidence-dir artifacts\issue-2\scale-150
```

`--functional-only` 仍只表示非 Windows 功能调试，不构成 Windows 验收。

### 故障与修复简表

| 迭代 | 真实问题 | 修复与后续证据 |
| --- | --- | --- |
| [52430060930](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52430060930) | 150% 仅写 `LogPixels` 后新窗口仍为 96 DPI。 | 增加新进程 DPI 探测，未把注册表写入当作生效。 |
| [52431493686](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52431493686) | SPI 参数 1、0、2、-1、-2 均返回成功，但新 Tk 进程全部仍为 96 DPI。 | 移除 SPI 路径，改用 DisplayConfig source DPI GET/SET。 |
| [52433965324](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52433965324) | 1024x768 下唯一 source 的 current/recommended=100、maximum=125，150% 超出范围。 | 先设置 1920x1080，再重新枚举 source；run 52434940065 由此实测 144 DPI。 |
| [52434940065](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52434940065) | DPI 已达 144，但「保存并关闭」被 Notebook 挤成 1x1，来源未保存。 | 底部按钮区先 pack、Notebook 后占剩余滚动区域；最终 run 52436470682 的两档完整 GUI 验收均通过。 |

## 受控真实公开来源采集

最新正结果采集使用 `/tmp/opencode/bidmonitor-issue-2-controlled-dsf` 下的独立配置和数据库，普通 HTTP、单列表页、无 Chrome、无 AI、无通知：

- 来源：澳门特别行政区政府财政局「采购资讯」。
- URL：https://www.dsf.gov.mo/zh-hans/about/tenderInfo
- 时间：2026-12-29 09:40:21–09:40:23（UTC+08:00）。
- 结果：提取 50 个链接，「开标」命中并新增 16 条，`failed_sites` 为空，采集退出码 0；新进程历史查询共 16 条，退出码 0。
- 边界：只证明当时的列表请求、通用链接解析、关键词筛选、入库和重启进程查询。标题是开标/开启报价结果，发布日期未提取；没有请求或验证 PDF/详情内容。

旧记录中香港财经事务及库务局「招标公告」页面于 08:50 请求成功、提取 57 个链接但新增 0 条。它只证明请求和空结果处理链路执行，**不作为已验证公告正结果证据**。此前中国政府采购网 403、中国采购与招标网 405 等尝试也均不作为成功采集证据。

实时来源结果不会被写进常规测试预期，常规 CI 不依赖上述网站。
