# Issue #4 验证记录

验证日期：2026-12-29。本记录只覆盖桌面数据目录优先级、旧数据只读兼容和诊断，不代表 Windows 便携包、安装器、备份恢复或迁移执行已经完成。

## 路径契约

优先级从高到低如下：

1. `BIDMONITOR_DESKTOP_HOME`（以及 Module 的显式 `home`）决定配置、数据库和默认日志的共同数据根。
2. 便携模式继续使用程序目录下的 `runtime/desktop/`；已有 `original_desktop/` 时继续识别和使用旧目录。
3. 安装模式由程序目录的 `.bidmonitor-installed` 标记或 `BIDMONITOR_DESKTOP_MODE=installed` 选择，默认数据根为当前 Windows 用户的 `%LOCALAPPDATA%\BidMonitor\Desktop`。
4. 安装模式发现程序目录中的 `original_desktop/` 或上一版 `runtime/desktop/` 时，旧配置和数据库只读可用；可写数据根及默认日志仍在 LOCALAPPDATA。保存、采集和清除历史受迁移闸门保护。旧库存在非空 WAL 时，为避免创建 SHM，查询在连接前明确停止并要求关闭旧程序及受控迁移；不使用会忽略 WAL 的 `immutable=1` 读取。
5. `BIDMONITOR_DESKTOP_MODE=portable` 可明确选择便携模式。缺少 LOCALAPPDATA 的安装模式明确失败，不回退写安装目录；显式 home 仍优先。非法模式在显式覆盖下也同样报错。
6. 旧目录与已有安装数据并存时选择 `conflict`：读取安装数据、显示双方目录并暂停写入，等待受控迁移，不自动合并或覆盖。

路径选择本身不创建目录，也不移动、复制、覆盖或删除旧数据。本票提供 `migration_required`、`database_read_only`、中文 `message` 诊断和写入保护，**没有实现迁移执行、备份或恢复**；这些能力由 #8/#14 的受控流程接续。若两个旧目录同时存在，保持原有 `original_desktop/` 优先，不做自动合并；旧目录与安装数据并存则明确报告 `conflict`。

## 验收项对照

| # | 验收项 | 状态与证据 |
| --- | --- | --- |
| 1 | 显式覆盖优先；便携与安装默认位置明确 | **通过。** `test_explicit_home_overrides_mode_and_legacy_and_survives_restart` 同时放置安装模式、LOCALAPPDATA 和旧目录，实际配置/SQLite/默认日志全部进入显式目录。便携与安装分别由对应测试验证程序目录 `runtime/desktop` 和 LOCALAPPDATA 桌面专属目录。 |
| 2 | 安装模式配置、数据库、日志不写安装目录 | **通过。** 安装测试在真实临时目录保存配置、采集写入 SQLite，并比较安装目录前后完整目录/文件哈希；仅有安装标记保持不变。相对 CLI 日志归入 Module home；指向安装目录的绝对日志在 handler 创建前拒绝。缺少 LOCALAPPDATA 时无回退写入。 |
| 3 | 旧目录继续识别，样本只读兼容及升级前状态 | **通过。** 覆盖 `original_desktop` 的 JSON + WAL SQLite、旧 CLI YAML，以及上一版 `runtime/desktop`。通过 Interface 读取旧关键词、来源和历史公告；保存、采集、清除均要求受控迁移。读取及拒绝写入前后逐文件 SHA-256 和文件集合不变；另用 DB + 非空 WAL、无 SHM 的崩溃样本复现了审查发现的 SHM 创建，修复后查询在连接前拒绝且目录逐字节不变。 |
| 4 | 用户能看到实际目录 | **通过。** `DesktopApplication.data_diagnostics()` 返回实际数据根、配置、数据库、默认日志、旧目录、迁移状态及中文消息；CLI `--data-paths` 输出中文诊断且不启动采集或创建数据。GUI 启动日志显示数据目录和旧数据状态。 |
| 5 | 不自动迁移；需要迁移时进入受控流程 | **通过（保护边界）。** 路径选择无文件写操作；安装目录旧数据仅只读，写操作统一被中文“受控迁移”错误拦截。默认 `Storage()` 也检查同一闸门，不能绕过 Module 写旧库。本票未实现迁移或备份本身；旧/新数据并存会明确进入冲突状态。 |
| 6 | 主 Interface 覆盖便携、安装、显式、旧目录和重启 | **通过。** 新测试从 `DesktopApplication` 驱动真实临时文件系统与 SQLite，不读取 Tk 私有控件、不用内部 SQL 断言业务结果。显式、便携、安装和旧目录均重建 Module 验证路径一致；显式/便携/安装还验证重启后历史保留。 |
| 7 | 不影响团队工作台和历史 Web | **通过（现有回归范围）。** 没有修改两个上下文的应用代码或其路径 Module；仓库既有工作台/历史相关测试随根目录套件执行，最终 215 项全部通过。桌面测试均使用临时目录并恢复环境补丁。 |

## 红绿记录

以下均在实现前由目标测试实际复现，再完成对应修复：

| 切片 | 红灯证据 | 绿灯结果 |
| --- | --- | --- |
| 显式目录与诊断 | `DesktopApplication` 没有 `data_diagnostics` | 显式路径、真实 SQLite、重启及旧目录不变通过 |
| 安装默认目录 | 安装标记仍被判为 `portable` | LOCALAPPDATA 配置/SQLite/默认日志通过 |
| 安装目录旧样本 | 可写 home 错指向 `original_desktop` | 只读查询和迁移闸门通过，旧树哈希不变 |
| 用户诊断 | CLI 不认识 `--data-paths` | 中文只读诊断通过，不启动定时任务 |
| CLI 相对日志 | 文件写入另一 `BIDMONITOR_DESKTOP_HOME`，未写入注入的 Module home | CLI 与 Module 使用同一 home |
| 旧 CLI YAML | 诊断拼出 LOCALAPPDATA 下的新 YAML，而非旧文件 | 旧 YAML 路径和迁移状态正确，文件不变 |
| 安装目录绝对日志 | 采集返回 0 并允许该日志路径 | 返回 1、中文错误，安装树不变 |
| 上一版默认目录 | 安装模式忽略已有 `runtime/desktop` | 作为旧目录只读识别并要求受控迁移 |
| CLI 显式实例兼容 | 注入显式 application 时，参数解析仍提前计算安装默认路径并因缺少 LOCALAPPDATA 失败 | 默认 YAML 延迟到真实 CLI 实例创建时求值；显式实例正常只读诊断 |

便携旧目录、缺少 LOCALAPPDATA 和显式覆盖缺少 LOCALAPPDATA 另补有回归保护。

## 独立审查收口

独立 reviewer 首次指出 1 项 Medium 与 4 项 Low；每项均先增加能失败的回归再修复：

| 审查项 | 红灯证据 | 收口 |
| --- | --- | --- |
| M-1 非空 WAL 旧库 | 查询实际新增 `bids.db-shm` | Module 将旧库只读策略传给 History；连接前中文拒绝，原 WAL/DB 不变 |
| L-1 诊断与动作组合 | `--data-paths --crawl-once` 实际采集并创建数据库 | 组合返回 1 和中文“只读诊断”错误，无数据写入 |
| L-2 非法模式与 GUI 启动 | 两种显式 home 都静默忽略非法模式；launcher 将路径错误作为 traceback 抛出 | 显式覆盖仍统一校验；launcher 返回 1，输出中文并尽力弹窗 |
| L-3 JSON-only 旧安装 | CLI 诊断指向不存在的 LOCALAPPDATA YAML | 旧 YAML 缺失时回退旧 JSON；已有 YAML 仍优先保持 CLI 兼容 |
| L-4 旧目录与安装数据并存 | 选择 `legacy`，已有安装库不可见且写入被锁 | `conflict` 明确诊断，读取安装库、暂停写入，双方树不变 |

| 复核 N-1 历史窗口未接 WAL 错误 | `show_history` 来源读取让 RuntimeError 逃出 | 中文“历史结果不可用”弹窗并关闭窗口；查询/导出也接住 RuntimeError |
| 复核 N-2 launcher 捕获过宽 | 主循环 RuntimeError 被误标为启动失败并新建 Tk 根窗口 | 路径选择在 Tk 前完成；GUI 构造和主循环异常不再被该启动处理器误标 |
| 复核 R-1 YAML-only 反向回退 | Module/GUI 指向不存在的 LOCALAPPDATA JSON | 纯 legacy 分支双向回退；Module 实际读到旧 YAML，JSON-only CLI 不回退 |

## 最终确定性测试

隔离环境：Python 3.12.3，`/tmp/opencode/bidmonitor-issue-4-venv`。标准桌面复播命令：

```bash
python -m unittest discover -s apps/desktop/tests -v
```

实际执行额外将 `ResourceWarning` 升为错误：

```text
Ran 31 tests in 0.651s
OK
```

组成：#2 既有应用/CLI 回归、7 项数据路径主 Interface 测试，以及 CLI 诊断、YAML/JSON、相对/绝对日志、显式实例、launcher 和审查回归保护。外部采集使用确定性 Adapter，不访问真实网站、AI 或通知服务。

另用两个全新 CLI 进程对同一显式目录执行 `--data-paths`，输出逐字一致，且诊断结束后数据目录仍不存在。这补充验证了跨进程路径一致性；常规重启测试则通过 Module 重建验证历史保留。

工作台/历史 Web 所在仓库回归：

```bash
python -m unittest discover -s tests -q
```

首次环境准备遗漏 `json5`，产生两个导入错误，未计为通过。补齐后完整重跑：

```text
Ran 215 tests
OK
```

真实 Tk 功能调试命令：

```bash
python -m apps.desktop.tests.windows_gui_smoke \
  --scale 100 --functional-only --timeout 40 \
  --evidence-dir /tmp/opencode/bidmonitor-issue-4-gui-final-head
```

结果为 `status=passed`、`windows_acceptance=not_run_functional_only`，GUI 来源保存、单次采集、停止、异常恢复和历史可见性通过。它只证明 Linux Xvfb 下的 GUI 接线，不替代 Windows 验收。

## 未运行与风险

- 按本票要求未推送，未运行 GitHub Actions；没有新的 Windows 100%/150%、PyInstaller 包或安装器黑盒结果。
- Windows LOCALAPPDATA 路径通过真实临时目录和冻结程序入口模拟验证，仍需 #3/#14 在真实 Windows 产物中复核标记、权限和重启。
- 安装目录旧数据目前只读；受控迁移和备份恢复尚未实现，不能宣称旧安装已经可自动升级写库。
- 同时存在多个旧数据目录时不自动合并，保持 `original_desktop/` 优先；旧目录与安装数据并存进入 `conflict`。分散数据需要后续受控迁移明确处理。
- 非空 WAL 的旧库不会在本票中被直接读取，以免忽略 WAL 或写安装目录；正常关闭旧程序后可只读打开，崩溃留下的 WAL 需受控迁移。
