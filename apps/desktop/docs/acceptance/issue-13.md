# Issue #13 验证记录

验证日期：2026-12-29。工作树基线为 `6a389d0`，包含 Issue #2/#3/#4/#5 的已集成实现。本票只覆盖托盘、关闭、持续监控生命周期、自启动与相应便携构建/验证入口；不包含 Issue #14 安装器，也不代表正式 1.8.0 已发布。

## 2026-12-29 云端成功但主验收驳回及布局修复

主代理下载并人工验收最终 artifact 后，驳回此前“两档通过”的判断。GitHub Actions run [52488004702](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52488004702)（云端 HEAD `e5cc7d9e154f5cbc0196519736e07e08725a4eec`）的 100%/150% jobs 和整个 workflow 都是 `success`，但这只代表脚本退出码成功，不代表产品验收通过。

真实 150% artifact `/tmp/opencode/issue-13-ui-150/issue-13/scale-150/02-close-choice-tray-remember.png` 中“取消”只剩横线，看不到文字；`lifecycle-smoke-150.json` 对两处关闭对话框均记录“取消” `height=9`。旧门禁只检查 `mapped`、完整边界和非零尺寸，因此把 9px 误收为通过。**该 run 的 UI 状态仍是成功，主验收结论则是不通过，两者不得混写。**

红绿反馈与修复：

1. 本地功能入口新增真实 Tk 字体缩放（100% 实测 `tk_scaling=1.3320222877745`，150% 为 `1.9980334316617503`）、按实际字体行高计算的最小控件高度，以及截图控件内部的文字像素纵向跨度检查。150% 修复前实际红灯为“取消” 34px、其他按钮 46px，低于当时字体行高要求的 36px；云端原始缺陷则更严重，为 9px。
2. `CloseDialog` 先 pack 底部操作区，完整保留“后台到托盘”“停止并退出”“取消”三个按钮的请求高度；说明和记忆复选框位于另一内容区。对话框根据真实 `winfo_reqheight()` 与屏幕可用高度适度增高，不删除或隐藏任何操作。
3. 修复后 100% 三按钮均 39px、复选框 23px，截图文字像素纵向跨度均 13px；150% 三按钮均 46px、复选框 30px，“取消”文字像素纵向跨度 18px。两种关闭选择截图中的四个操作均通过几何与像素检查；人工读取本地 150% 修复截图也能看到全部中文文字。自动像素检查不是 OCR，不声称识别文字内容。

本地证据目录为 `/tmp/opencode/bidmonitor-issue-13-close-green-100` 和 `...close-green-150`，均为 `status=passed`、`windows_acceptance=not_run_functional_only`。它们证明两档 Tk 功能和截图门禁，不替代修复后真实 Windows 验收。

## 公共 Interface 与实现边界

`DesktopApplication` 是关闭与监控生命周期的唯一业务 seam：

- `start_monitoring()` 持有持续监控线程、配置快照和停止令牌；两轮采集之间仍为 `monitoring`，不会被误判为空闲。`start_single_run()` 也在创建线程前同步登记单次活动，消除“立即检索”启动窗口的关闭竞态。
- `lifecycle_status()` 公开 `idle` / `running` / `monitoring` 和已记住的关闭选择。损坏的关闭偏好只导致本次活动中关闭重新询问，不会阻断窗口退出；旧 `minimize_to_tray` 显式值兼容映射为监控中的关闭选择；这类升级用户会直接复用旧偏好而不再询问，空闲关闭仍按新规格退出。
- `request_close()` 在空闲时始终退出；活动中无记忆时返回 `ask`，显式或记住的 `exit` 经 Module 停止，`tray` 只有在 Adapter 真实启动成功后才返回 `background`。
- `clear_close_preference()` 允许用户撤销记忆，不影响其他普通配置。
- `autostart_status()` 读取当前 Windows 用户的实际专用值；旧 JSON 的 `auto_start` 不再充当事实源。
- `set_autostart(enabled, user_initiated=False)` 拒绝非主动写入，成功后读回核验，失败时只恢复操作前的 `BidMonitor` 专用值，并返回实际状态供界面回滚。

GUI 只负责中文对话框、控件和窗口呈现。持续监控不再由 GUI 自行维护第二个循环事实源；单次和持续采集复用 Module 的结果呈现。后台采集、日志和托盘回调只写线程安全队列，Tk 调用统一由主线程执行，避免真正退出时工作线程卡在已销毁根窗口的 `after`。进入后台后周期核验真实托盘 `running`；后端中途消失会恢复窗口、撤销后台状态并提示，监控是否继续仍由 Module 判定。两轮之间原有“下次检索/剩余时间”文案保留为纯展示，不形成第二套生命周期。

## 验收项对照

| # | 验收项 | 实现与当前证据 |
| --- | --- | --- |
| 1 | 空闲关闭退出；活动中选择后台或停止退出，并可记住 | **主 Interface 已通过。** 覆盖空闲、活动询问、停止、后台、两种记忆跨 Module 实例复用，以及持续监控等待期关闭。GUI 提供「后台到托盘」「停止并退出」「取消」和「记住本次关闭选择」。run 52488004702 的 150% 关闭布局已被主验收驳回；修复后真实 Windows 两档仍未运行。 |
| 2 | 托盘显示窗口和真正退出；停止经过 Module | **代码与功能黑盒已覆盖。** 真实菜单绑定 `SystemTray.show()` / `quit()`；显示不停止监控，退出调用 Module 停止、停止托盘并销毁主循环。功能黑盒从非 Tk 专用线程进入同一公共菜单回调。没有自动化操作系统通知区域的鼠标点击，不能作此额外声明。 |
| 3 | 托盘依赖进入便携构建；不可用时明确提示且无虚假后台 | **构建/验收门禁已实现；本修复 HEAD 的真实产物未运行。** requirements 包含 pystray/Pillow，PyInstaller 显式加入 `pystray._win32` hidden import，避免捆绑无关 Linux/GTK 后端；解压后的 exe 必须执行 `--tray-dependencies` 并实际导入两者，失败在任何采集前终止。`SystemTray.start()` 等待后端可见握手，失败时窗口保持可见并显示中文错误。 |
| 4 | 自启动默认关，只有用户主动启用才修改当前 Windows 用户设置 | **主 Interface 已通过。** 非主动调用返回 `USER_ACTION_REQUIRED` 且写入为空；旧配置 `auto_start=true` 不会覆盖实际未启用状态，也不触发写入。历史 UI run 的系统步骤成功；本修复 HEAD 未重跑。 |
| 5 | 界面与实际状态同步；启用/禁用失败真实回滚并提示 | **主 Interface 与 GUI 接线已覆盖。** 启动读取实际值；操作后按读回值设置复选框。确定性 Adapter 验证启用和禁用中途失败均恢复原值；GUI 弹出中文错误并显示状态。真实 Windows 权限失败未注入。 |
| 6 | 主 Interface 与 Windows 黑盒覆盖关闭、记忆、托盘不可用、自启动、停止 | **主 Interface 已完成；Windows workflow 已实际执行，但 run 52488004702 的 150% 结果被主验收驳回；修复后未运行。** `windows_lifecycle_smoke.py` 在 Windows 使用真实 WM_CLOSE、真实 pystray 后端和 HKCU `Run\BidMonitor`；仅托盘不可用分支使用确定性失败 Adapter，并在证据中明确标注。 |
| 7 | 中文对话框和状态在 100%/150% 可理解、可操作 | **旧门禁曾放过 9px“取消”，修复后真实 Windows 两档未运行。** 新门禁按实际字体行高要求合理最小高度，并检查截图内文字像素纵向跨度；同时保留实际 `GetDpiForWindow`、完整几何和非纯色 PNG。Linux 功能调试不计为 Windows 缩放通过。 |

## 红绿与缺陷闭环

以下主测试均先出现与需求对应的失败，再实现：缺少空闲关闭 Interface、活动中停止仍返回询问、后台选择未执行、跨实例记忆缺失、持续监控等待期没有启动接口、自启动 Adapter 不存在、清除记忆不存在，以及打包收集/打包后诊断缺失。

功能黑盒还实际复现了两个重要问题：

1. 安装 pystray 后，其 Linux 后端在无显示服务的 import 阶段抛出非 `ImportError`；现分别捕获 pystray/Pillow 导入结果，不让桌面启动崩溃。
2. 托盘退出后 Module 曾持续处于 `monitoring`。线程堆栈定位到旧日志 Handler 从后台线程调用已销毁 Tk 根窗口的 `after`。现改为纯队列跨线程，并取消时钟/队列周期回调；最终功能黑盒回到 `idle` 且无剩余线程。
3. 审查期间复核 runner 保护时发现：预先存在 `BidMonitor` 导致测试拒绝后，旧 `finally` 仍可能删除该既有值。新增红灯证明后改为只有已确认本次从 absent 开始才允许清理；拒绝或读取失败路径直接跳过清理，既有值保持不变。
4. 独立审查继续指出损坏配置阻断关闭、单次启动竞态、`start(None)` 假成功、自启动第二次读取异常和对话框结束竞态；均先增加可执行红灯再修复。持续循环异常现在返回 `MONITOR_RUNTIME_ERROR`，单次异常仍显示既有“检索失败”。
5. 修正了两项测试 seam 问题：打包依赖失败用例原先误位于伪 exe 字符串内，现由 unittest 实际执行；功能/Windows 冒烟不再自行绑定 GUI 私有回调，生产 `MonitorGUI` 对真实或隔离 Adapter 都调用同一 `set_callbacks()` 接线。
6. 定点复核发现主动退出与后端消失可能竞态误报。Adapter 现以 `stopping` 区分主动停止，看护跳过该状态；正常显示/退出黑盒额外断言零错误弹窗。配置偏好读取失败原因也在系统设置中可见。

曾考虑要求 ZIP 存在 `_internal/pystray/` 目录，但 PyInstaller 合法地可能把纯 Python 模块收进 PYZ，因此没有保留该不可靠门禁；最终以构建参数和解压后 exe 的真实导入退出码/JSON 为准。

## 本轮实际执行

隔离 Python 3.12 环境：`/tmp/opencode/bidmonitor-issue-13-venv`。标准桌面测试并额外把 `ResourceWarning` 升为错误：

```bash
python -W error::ResourceWarning -m unittest discover -s apps/desktop/tests -q
```

实际结果：**Ran 81 tests，OK**。其中生命周期/测试保护 22 项；包含真实临时目录/SQLite、确定性采集/托盘/自启动 Adapter，不访问实时网站、AI、通知服务或任何私人凭据。

另有：

- Python `compileall`：通过。
- 三个 workflow YAML 解析：通过。
- `git diff --check`：通过。
- 官方 rhysd/actionlint v1.7.7 linux_amd64 发行包 SHA-256 核验通过；对 `desktop-windows-ui.yml` 和 `desktop-windows-portable.yml` 执行 actionlint：通过、无诊断。
- 既有 `windows_gui_smoke --functional-only`：`status=passed`、`windows_acceptance=not_run_functional_only`，保留 #2/#5 的来源、停止、异常恢复和历史 GUI 接线。
- 新生命周期功能黑盒：

```bash
python -m apps.desktop.tests.windows_lifecycle_smoke \
  --scale 100 --functional-only --timeout 25 \
  --evidence-dir /tmp/opencode/bidmonitor-issue-13-lifecycle-final
```

结果为 `status=passed`、`windows_acceptance=not_run_functional_only`；10 个检查点、5 张非纯色 PNG、退出后剩余线程为空。托盘和自启动在此模式使用功能 Adapter，**不是 Windows 实际设置或后端证据**。

布局修复后分别执行 `--scale 100` 与 `--scale 150`，证据目录为 `bidmonitor-issue-13-close-green-100/150`；两档均通过新增的字体高度和截图文字像素门禁。桌面套件最终在该轮 Xvfb 环境中重跑，仍为 81 项通过。

## Windows 黑盒与 runner 保护

工作流 `.github/workflows/desktop-windows-ui.yml` 对 100%/150% 矩阵调用新入口并上传 `artifacts/issue-13/...` JSON/PNG。Windows 默认路径具有以下保护：

- 启动前只查询 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` 中名为 `BidMonitor` 的值；若已存在则拒绝测试，避免改动 runner 既有项。
- 不枚举、不读取、不修改其他 Run 值；不读取其他凭据或数据。
- 通过真实界面启用/禁用，每次由 `AutoStart.read()` 读回；最终清理只删除本次新建的 `BidMonitor` 值，并再次确认不存在。
- 采集和通知使用无网络 Adapter；临时 home 位于证据目录下。
- 真实托盘可用分支使用生产 `SystemTray` 和后端可见握手。菜单通过专用非 Tk 线程调用与菜单相同的公共 `show()`/`quit()` 入口；不冒充通知区域鼠标自动化。
- 托盘启动不可用及后台期消失分支使用显式标注的确定性 Adapter；原生错误弹窗在这些分支被测试拦截以避免模态阻塞，同时真实主窗口状态标签、完整可视几何和截图仍必须证明提示、窗口未隐藏或已恢复。
- 关闭对话框逐一检查“后台到托盘”“停止并退出”“取消”和“记住本次关闭选择”：完整位于视口内，高度不得小于实际字体行高加操作留白；截图裁剪还必须具有达到字体比例下限的文字像素纵向跨度，9px 或空白按钮会直接失败。

`.github/workflows/desktop-windows-portable.yml` 已加入本票据分支的 push 触发。真实 onedir/ZIP 的常规与显式 live 验收都会在核心流程前运行打包后托盘依赖探针；探针失败即失败，不用宿主机安装结果代替。

## 独立审查记录与剩余边界

两名主 reviewer 均因余额不足未执行；项目 fallback 随后基于精确快照完成 Spec 与 Standards 审查。严重 runner 清理问题及中低优先级的配置关闭、后台看护、单次竞态、严格托盘返回、自启动异常、记忆竞态、测试 seam、旧设置兼容和倒计时问题均已进入修复与回归。本文档的测试数来自修复后实际重跑，不把 reviewer 的只读结论写成测试。

`SystemTray.start()` 的真实后端握手仍有有界同步等待（最多 8 秒），停止有最多 3 秒 join；本票未测得 Windows 卡顿/性能数据。该低风险边界不以功能测试冒充性能验收。

## 明确未运行 / 云端需求

本票初始实现遵守只提交、不推送；后续主代理在集成 HEAD `e5cc7d9e154f5cbc0196519736e07e08725a4eec` 上实际运行了 UI workflow 52488004702。该历史 run 的真实执行事实保留，但其 150% 关闭布局被主验收明确驳回，不能作为最终通过证据。

本次布局修复形成的新提交尚未推送，因而**修复后精确 HEAD 的 GitHub Actions 尚未运行**。需要重新取得 portable 与 UI 100%/150% 的 run/job/artifact，并由主验收实际读取关闭选择截图；只有三按钮及记忆复选框的文字、几何、操作均合格，且其他必要证据成功，才能解除本次驳回。Actions 绿色本身不再是充分条件。

## 范围

未修改安装器、升级/卸载、团队工作台或发布流程；未创建 Release，未合并或关闭 Issue。Issue #14 安装器仍完全独立。
