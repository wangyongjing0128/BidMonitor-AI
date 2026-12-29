# Issue #9：透明的 AI 配置与筛选标准迁移

验证日期：2026-12-29。分支为 `issue/9-ai-transparency`，基准为 `27b7cc47947abbe29c6fa01e70000dab9b31dd55`；该基准包含 #2/#3/#4/#5/#6/#7。本票只处理 AI 透明性、显式端点、筛选标准与确认，不实现 #11 的三态入库，也不扩展通知渠道。

## 实现边界

- 业务主 seam 为 `DesktopApplication`。`ai_disclosure()` 提供完整外发与费用说明；`save_config(..., ai_consent=True)` 只在显式确认后保存启用；`validate_run()`/`run_once()` 对缺端点和未确认配置返回结构化错误。
- AI 默认关闭。`MonitorCore` 只在配置严格为 `enable: true` 时建立 AI 守卫；未启用时沿用关键词结果，确定性 AI Adapter 请求数为零。
- 启用确认绑定“端点 + 模型 + 完整筛选标准”的摘要，三者变化后需要重新确认；不把 API Key 哈希或写入普通配置。普通/来源保存通过 `preserve_ai=True` 保留 Module 中已存 AI 配置，只有“保存 AI 配置”提交 AI 修改，运行快照也读取实际保存值。
- 旧版隐式行业标准集中保存为 `LEGACY_AI_FILTER_CRITERIA`，读取时原样展开到可见、可编辑文本框。未确认前禁止运行；确认后保存的是同一文本，不替换成另一套标准。
- 正式筛选与模型测试只使用用户填写的完整 `/chat/completions` 或 `/messages` 端点，不尝试候选地址。模型列表会从该端点派生唯一的 `/models`，并在确认前展示完整 GET 地址、API Key 外发和潜在费用。没有内置服务商、主机或模型默认值。
- 主 Interface 测试注入无网络 AI Adapter，对方法、端点、headers、JSON 和 timeout 做全等断言。`/chat/completions` 与原生 `/messages` 都对实际 Adapter 请求做全等断言；完整标题不截断，正文只取前 800 字符，筛选标准完整发送，无额外独立字段。
- 模型列表和简短模型测试均经过 Module 且分别确认。测试对话框明确一次 `Reply with OK only.`、最多 64 输出 token、潜在费用和“不会自动启用正式筛选”；未确认不请求，确认测试也不保存或改变启用状态。
- GUI 所有保存仍调用 `application.save_config()`。筛选标准是普通配置；API Key 继续经 #7 的凭据 Adapter 分离，不进入普通 JSON、日志或证据。

## 验收对应

| 验收项 | 实现与确定性证据 |
| --- | --- |
| AI 默认关闭、关键词流程保持 | `test_disabled_ai_keeps_keyword_flow_and_creates_no_request` 验证公告入库且 AI 请求为零。 |
| 首次启用披露并明确确认 | Module 验证确认前不写文件；GUI 验证取消不启用、接受后才保存。披露包含用户端点、完整标题、正文前 800 字符、完整标准和费用责任。 |
| 缺显式端点返回配置错误 | 保存抛出 `AIConfigurationError`；已有旧文件运行返回 `AI_CONFIGURATION_ERROR`，不改配置、不建数据库、不请求。 |
| 标准可见、可编辑、可靠保存 | 真实 Tk 文本框编辑后点击“保存 AI 配置”，重新经 Module 读取一致；普通保存与关闭 AI 均保留标准。 |
| 旧行业标准显式迁移 | 主 Interface 验证原文展开、确认前 `AI_CONFIRMATION_REQUIRED`；#7 凭据迁移不会顺带确认 AI；确认后外发原文。 |
| 模型测试费用说明且不改启用 | Module 和 GUI 分别验证确认门禁、精确短请求、配置文件字节不变、正式筛选仍关闭。 |
| 精确外发字段与端点 | OpenAI 兼容与原生 messages 均由无网络 Adapter 全等断言实际请求；测试同时屏蔽 `requests.request`/`requests.post`，没有真实或付费 AI 请求。 |

## 已执行验证

1. TDD 逐项执行了 red→green：默认关闭、首次确认、精确外发、缺端点、GUI 标准保存、GUI 首次确认、模型测试及 workflow 证据接线均先出现预期失败，再完成实现。
2. `xvfb-run -a ... python -m unittest discover -s apps/desktop/tests -v`：**Ran 156 tests，OK**。Xvfb 只提供本机 Tk 功能显示，不是 Windows 验收。
3. `windows_gui_smoke --scale 100 --functional-only`：**status=passed**，21 个操作检查点、20 张非纯色 PNG；覆盖 AI 标准、模型费用确认、首次启用披露及普通保存。结果明确写入 `windows_acceptance=not_run_functional_only`、`actual_dpi=null`，不作为 Windows 100% 证据。标准证据直接截取文本控件，纯色会失败；已人工复核最终 PNG 中中文标准清晰可读。
4. `actionlint` 已检查 `desktop-windows-ui.yml` 和 `desktop-windows-portable.yml`，退出码 0、无诊断；原始命令与退出码见 `evidence/issue-9-actionlint.txt`。UI 工作流继续运行 100%/150% 矩阵并上传 `artifacts/issue-9/`；便携工作流已加入本分支触发器。

## 独立审查与修复

本票完成了一次独立 Spec 审查。审查实际读取完整 diff、当前文件全文、原始测试输出和功能 PNG，发现 Guard 确认字典层级、普通保存覆盖/阻断、模型列表披露、缺失 AI 配置误报等问题；已分别增加回归测试并修复，同时补齐原生 messages 契约、模型变更重确认、falsey Adapter 防真实回退和文本截图重绘门禁。按要求未重复发起整批复审；上述结论来自修复后的 156 项合并回归，而不是声称审查器已二次通过。

## 合并本地 integration / #13

- 已普通合并本地 `integration/desktop-1.8.0` 的 `43adfaa935cb20ef1f52c17f471209493303f31a`，未 reset、rebase 或推送。两个分支触发器、#9 AI 证据和 #13 生命周期证据在 workflow 中同时保留。
- Module 构造器同时保留 `autostart_adapter` 与 `ai_adapter`；GUI 普通保存同时保留关闭偏好和已存 AI 配置。`clear_close_preference()` 与记住关闭选择都使用 `preserve_ai=True`，新增旧 AI 未确认场景的关闭偏好回归。
- AI 模型 worker 改走 #13 的 `_post_to_ui()` 主线程队列，不再从后台线程调用 `root.after`。
- 合并后桌面全套 **156 项 OK**；#9 AI Tk 功能冒烟仍为 21 个检查点、20 张 PNG。#13 生命周期功能黑盒在 100%/150% 各 10 个检查点、5 张 PNG，均 `status=passed`，退出后剩余线程均为 `[]`。
- 这些 Tk 结果均为 `functional_only`，不解除 #13 文档记录的修复后真实 Windows 两档未运行状态。

## 未运行与证据边界

- 按本票要求只提交、不推送，因此本提交的 GitHub Actions **未运行**；没有可报告的云端 run、job 或 artifact。
- 中文 Windows 100% 和 150% 真实界面验收 **未运行**。现有脚本已加入对应操作与 PNG/JSON 采集，但 Linux/Xvfb 功能通过不能替代 Windows DPI、布局和截图证据。
- Windows 便携包构建、打包后 GUI 和真实 Windows 凭据集成 **未在本提交云端运行**；沿用基线能力不等于本提交已复验。
- 真实 AI/付费模型测试 **未执行，且常规验收不得执行**；本票只使用确定性无网络 Adapter。
- #11 的 AI 相关公告、已筛除公告、待复核公告三态持久化与纠正能力不在本票实现范围内；本票保留现有结构，未扩通知。
