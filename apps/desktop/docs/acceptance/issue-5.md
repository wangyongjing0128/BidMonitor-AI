# Issue #5 验证记录

验证日期：2026-12-29。基准为 `7672a24`（Issue #2 已合入提交）。本记录只覆盖来源配置、来源状态和可选浏览器采集；不代表 Windows 安装器、正式打包、真实 Chrome 或后续 AI/通知/凭据/更新票据已经完成。

## 公共 Interface 与状态语义

`DesktopApplication` 新增四个小型公共入口：

- `validate_run(snapshot)`：启动前返回 `NO_VALID_SOURCES` 或 `BROWSER_UNAVAILABLE` 及可操作中文文案；有效配置返回 `None`。GUI 单次/持续启动、CLI 单次/定时启动与 `run_once()` 共用同一判断。
- `source_status()`：返回已登记、有效登记、曾有实际验证的来源数量，以及每个当前来源的最近状态、最近尝试、最近验证和错误文案。无效旧条目保留身份与具体修正原因；登记数量不表示实际可用、持续可用或完整覆盖。
- `browser_status()`：通过内部可替换 Adapter 检测系统 Chrome 和可选 Selenium 依赖；检测成功不等于浏览器启动成功，也不等于任何来源已验证。
- `open_chrome_download(consent=False)`：仅显式 `consent=True` 才调用页面打开 Adapter。

来源结果按生产 Adapter 携带的稳定 `source_id`/URL 归属后写入临时/用户 SQLite 的 `source_states` 表；只有旧的无 ID Adapter 才使用名称兼容路径，同名来源不会按显示名称错位。只有未停止、非部分采集且完整执行完的来源才刷新 `last_verified_at`；实时失败和部分采集更新最近状态与错误，但通过 SQL `COALESCE` 保留历史最近验证时间。当前失败状态与“过去曾验证”同时可见，不把历史验证时间改写成本次失败时间。

状态读取复用 `History` 的只读 WAL/immutable 策略。旧 YAML 的 `crawler.enabled_sites` 先经现有 `snapshot()` 规范化，旧配置和数据库读取不新增 sidecar 或改变哈希。

## 验收项对照

| # | 验收项 | 实现与证据 |
| --- | --- | --- |
| 1 | 无有效来源在启动前返回可操作错误，GUI/CLI 一致 | `test_empty_sources_return_actionable_error_before_adapter_or_storage` 和 `test_public_preflight_rejects_empty_sources_without_starting_a_run` 证明 Adapter、SQLite 均未启动；`test_scheduler_does_not_start_with_empty_sources` 证明定时器不启动。GUI/CLI 均展示 Module 的同一 `source_error`。真实 Tk 冒烟包含“空来源启动前配置错误可见”，采集调用为 0。 |
| 2 | 已登记与已验证严格区分 | `test_source_status_distinguishes_registered_and_verified_sources` 在采集前断言登记 1、验证 0，成功后验证 1；汇总固定提示“登记不代表实际可用或完整覆盖”。内置专用 Adapter 另有稳定 `builtin:chinabidding` 回归测试。 |
| 3 | 失败、部分采集和最近验证时间可见；实时失败不记成功 | 固定时钟测试覆盖成功→失败，第二次失败保留第一次验证时间并更新最近尝试/错误；双来源测试覆盖成功+部分采集，部分来源不取得新验证时间。专用内置 Adapter 的浏览器 `partial_load` 另有真实 `BaseCrawler.crawl()` 回归，不再被覆盖为 `ok`。GUI 完整列出全部失败/部分/无效条目，不因三条展示上限隐藏第 4 条问题；CLI 输出同一公共状态。 |
| 4 | 没有 Chrome 时普通采集可完成 | `test_normal_collection_completes_without_system_chrome` 注入 `NO_CHROME`，普通模式仍新增公告、无来源配置错误且来源验证成功。普通路径不调用浏览器启动。 |
| 5 | 检测系统 Chrome，下载页需同意，不捆绑 Chromium | 生产 Adapter 只查找系统 Google Chrome 路径/可执行文件，WebDriver 显式设置其 `binary_location`；无系统 Chrome 时浏览器模式在 Adapter/存储前返回 `BROWSER_UNAVAILABLE`。授权测试证明默认和拒绝均不打开页面，只有明确同意调用一次。未新增 Chromium/Playwright/Puppeteer 依赖或浏览器产物。真实 Chrome 启动未运行，见下方边界。 |
| 6 | 主 Interface 覆盖空来源、失败、部分、验证和浏览器不可用 | `apps/desktop/tests/test_application.py` 使用确定性采集、浏览器、通知和时钟 Adapter，以及临时目录/真实临时 SQLite；不访问实时网站或真实 Chrome。 |
| 7 | 页面在 Windows 100%/150% 可配置和阅读错误 | 现有真实 Tk 冒烟已扩展为空来源错误、登记/未验证、最近验证、部分采集、实时失败及历史可见检查；工作流继续以真实 `GetDpiForWindow` 和截图验证 100%/150%。**本票没有推送，因此这两档云端检查均未运行，不能标为通过。** |

## 本轮实际执行

在隔离 Python 3.12 环境、指定 worktree 中运行：

```bash
python -m unittest discover -s apps/desktop/tests -v
```

结果为 24 项测试通过。覆盖 #2 原有采集/历史/停止/恢复、旧 JSON/YAML/SQLite 只读兼容，以及 #5 新增状态与浏览器分支。

另以 Linux/Xvfb 执行真实 Tk 功能调试：

```bash
python -m apps.desktop.tests.windows_gui_smoke \
  --scale 100 --functional-only --timeout 45 --evidence-dir <隔离证据目录>
```

最终结果为 `status=passed`、`windows_acceptance=not_run_functional_only`、`actual_dpi=null`；9 个操作检查点、9 张非纯色 PNG、历史 2 条。新增可见检查为空来源、登记但未验证、最近验证、部分采集和实时失败不刷新验证时间。首次调试因测试误把“异常恢复成功后的合法新验证时间”与首次时间比较而失败；修正为与最近一次成功比较后通过，该失败不作为验收证据。


## 独立审查与修正

主 reviewer 因服务余额不足未执行；fallback 初次只能读取基准，未作通过判定。提供精确 HEAD 的完整只读归档、diff、Issue 正文和测试证据后，同一 fallback 会话完成了 Spec 审查，未将 Windows AC7 标为通过。

审查指出并已在后续修正中处理：

1. **High**：专用内置 Adapter 在浏览器部分加载后把 `partial_load` 覆盖为 `ok`。新增 `test_builtin_browser_partial_load_never_becomes_verified`，通过真实 `BaseCrawler.crawl()` 与确定性浏览器对象复现；现在保留 partial 状态、错误和不完整提示，不写验证时间。
2. **Medium**：GUI 固定三条明细可能隐藏后续失败。现在所有失败、部分及无效登记始终完整列出，仅正常/未运行条目可折叠。
3. **Medium**：未知内置键和非法自定义 URL 被静默丢弃。新增 `test_invalid_registered_sources_keep_identity_and_actionable_reasons`，保留已登记身份、有效数和逐条原因，并并入启动前错误。
4. 同时修正同名来源归属、来源加载失败后的 GUI 状态刷新、CLI“已登记采集器”措辞，以及 PATH 中含糊 `chrome` 可执行文件的误认风险。

这是同一票的一次独立审查及其修复，不声称另有独立复审通过。状态时间字段继续保留精确 UTC ISO 值；既有 chromedriver 下载实现未在本票扩展，真实驱动/Chrome 行为仍属未运行边界。

## 明确未运行 / 不宣称

- Windows 100% 和 150% GitHub Actions：**未运行**。本票按约束只提交、不推送，没有本提交的云端 run/job/artifact。
- 真实系统 Chrome 启动、驱动下载和动态网站采集：**未运行**。常规测试只使用确定性 Adapter；不能据此宣称某动态来源已验证。
- Windows 便携包/安装包构建及产物内容：**未运行**，属于其他交付票据范围。
- 实时公开来源复采：本票未执行；保留 #2 已有记录，不扩展为持续可用或全国覆盖承诺。
