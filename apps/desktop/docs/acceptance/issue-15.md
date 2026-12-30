# Issue #15：1.8.0 RC 与正式发布验收记录

记录日期：2026-12-30（收尾状态复核至 #18 关闭后）。分支 `issue/15-release`，本票起始提交（也是本票净审查基准）`61463564bbd648846e1a16d4eb75d9bb811389c3`。前一实现者因 Kimi 订阅中断后，由接替实现者（OpenCode Go 的 Kimi K3.2 Flash，`opencode-go/kimi-k3.2-flash`）在不 reset、不 clean、不丢弃任何已有未提交/未跟踪发布文件的前提下逐一检查并继续。**本子代理自身只做本地提交和本地分支合并**：没有推送、打标签、创建 PR、创建 Release 或关闭任何 Issue；唯一本地合并是在主会话明确指示后把本地 `integration/desktop-1.8.0`（`108d725`）合并进本地 `issue/15-release`（合并提交 `0f3bb33` 及后续文档更新提交）。**授权现状**：用户已预先授权**主会话**执行分支/提交/推送/PR/标签/Release/关闭真正完成的 Issue，由主会话核对全部门槛后执行；下文带时间戳的历史记录中「须取得用户确认」属于当时纪律，主会话按预授权负责核对执行。

**当前不是正式 1.8.0 验收通过结论。** 截至最新 GitHub API 复核（#18 `closedAt=2026-12-30T17:44:10Z`），#17、#18 均已 **CLOSED**，#15 **没有任何开放的原生 blocked_by 阻塞 Issue**（#1 总规格与 #15 票据本身仍 OPEN）。AC1 剩余流程阻塞仅为：**本票合并后的最终目标提交尚未推送，并尚未在精确提交 SHA 上跑绿相关 GitHub Actions**（由主会话按用户预授权同步执行并核验）；AC4 **真实 Windows 10/11 x64 验收未运行**（既有真实云端结果全部是 Microsoft Windows Server 2025，不能冒充）。`upstream/main` 只读预检显示无待合并上游更新（打标签前仍须在最终候选提交复核）。文中保留所有带时间戳的历史 OPEN/失败/中间树记录，不改写历史、也不把中间态当当前状态。

## 验收项状态

| # | Issue #15 验收项 | 当前真实状态 |
| --- | --- | --- |
| 1 | 所有阻塞完成，目标提交相关 Actions 全部成功 | **原生阻塞已清零；精确提交 CI 仍阻塞。** #2–#14、#17（`closedAt=2026-12-30T16:38:41Z`）、#18（`closedAt=2026-12-30T17:44:10Z`）全部 CLOSED，#15 当前**无开放的原生 blocked_by**。`integration/desktop-1.8.0` 本地 `108d725`（tree `232d54c6...`）已合并入本票本地分支；远端对应提交 `7b6bbefe`（同 tree）的 UI/portable/installer/Workbench push 检查已全 `success`（Server 2025 开发通道，不含 #15 最终文件）。**剩余唯一 AC1 阻塞**：本票最终合并目标提交尚未推送、精确提交 SHA 上相关 Actions 尚未运行成功（由主会话按预授权同步执行并核验；不得以任何旧树成功替代精确目标提交未跑的事实；若用 tree 等价说明须显式给出 tree SHA 与两端 commit SHA）。 |
| 2 | 完整中文文档 | **完成。** `docs/release/USER-GUIDE.zh-CN.md` 覆盖安装、便携、来源限制、AI 外发、通知证据、凭据、备份恢复、升级、卸载和故障排查；README 已链接。 |
| 3 | RC 包含 ZIP、安装器、SHA-256、更新说明、MIT、SmartScreen | **发布流程和公开核验命令完成；真实 RC 未构建/发布。** `release.py finalize` 只在两个包分别通过后生成 12 文件目录（10 项资产 + 汇总清单 + `SHA256SUMS.txt`）；RC 标签触发的工作流负责真实 Windows 构建、受控与实时公开来源验收。 |
| 4 | Windows 10/11 x64 与 100%/150% 核心验收 | **阻塞。** 现有两档真实结果全部来自 Microsoft Windows Server 2025，不能冒充 Windows 10/11。需要在可用 Windows 10/11 x64 环境补验并保存实际 OS、DPI、JSON/PNG。 |
| 5 | 通知声明与证据一致，未验证/模拟禁用或标明 | **完成且保持保守。** 已验证渠道无；邮件、PushPlus、阿里云短信、阿里云语音未验证；腾讯云短信、企业微信禁用。本票未访问真实第三方账号。#18 的「恢复后旧渠道证据失效」修复已随集成合并进入本分支并通过合并后全套测试（其精确目标提交云端验收仍属 AC1 待跑项）。 |
| 6 | 发布前检查 upstream/main，小步合并并完整验证 | **已执行只读预检，当前无待合并上游更新；正式打标签前仍须在最终候选提交上复核。** 2026-12-30 通过 `git ls-remote upstream refs/heads/main` 与 GitHub API `repos/zhiqianzheng/BidMonitor-AI/commits/main` 双重核对：`upstream/main` 为 `23a8df9e49b09906ead35d4dfdf31853913b3108`（committer date `2026-12-07T13:43:43Z`），已是本分支祖先（merge-base 包含 `23a8df9`），相对本票起始提交 `6146356` 领先 118 个提交、相对当前合并后 HEAD 领先 139 个提交（合并后分支提交数会变，待合并上游更新始终为 0）。未执行 fetch/merge/push；打标签前的复核义务与结果一并记录，上游变化不得自动发布。 |
| 7 | 开发、RC、正式可区分，产物版本一致 | **实现和确定性黑盒通过。** 开发 `1.8.0-dev` 无发布标签；RC `v1.8.0-rc.N → 1.8.0-rc.N`（GitHub prerelease，`formal_release=false`）；正式 `v1.8.0 → 1.8.0`（GitHub latest，`formal_release=true`）。`--base-version` 默认在调用时从 `version.py VERSION` 派生；真实 RC/正式包仍需标签 run。 |
| 8 | 提交/推送/标签/PR/Release 授权边界，新缺陷另立票 | **遵守。** 本子代理只做了本地提交和主会话指示的本地合并，未推送、未打标签、未建 PR、未建 Release、未关闭 Issue。用户已预先授权**主会话**执行分支/提交/推送/PR/标签/Release/关闭真正完成的 Issue，由主会话负责核对门槛后执行。阻塞缺陷 #17/#18 已由主会话另票处理并关闭，本票未扩产品。 |

## 发布工程交付

### 公开行为

- `release_identity.py` 只接受当前 `VERSION=1.8.0` 对应的 `v1.8.0` 或 `v1.8.0-rc.N`（N 为正整数），拒绝开发标签、其他版本和 RC.0。
- `build_portable.py`、`portable_package.py` 与 `installer_package.py` 接受 `--release-tag`（安装器要求与 onedir 一致）。三者的 `--base-version` 默认都在调用时动态读取 `version.py VERSION`（不是 import 时固化的常量快照），也不硬编码 `1.8.0`。
- `build_portable.py` 在启动 PyInstaller 之前预检 `--commit`、基础版本格式和 `--release-tag` 合法性及与基础版本的一致性；非法输入直接返回退出码 1，不进入 PyInstaller 构建。
- `release_identity.identity_for_tag` 每次调用动态读取 `version.py VERSION`：只接受当前基础版本的 `v<VERSION>` 或 `v<VERSION>-rc.N`（N 为正整数），拒绝 RC.0、开发标签和其他版本标签。
- 便携 ZIP 的文件名、`BUILD-INFO.json`、逐项 manifest、标签、完整提交、通道、RC 序号和 `formal_release` 交叉核验。只有 stable 的 `formal_release=true`；开发及 RC 都不是正式版。
- `installer_package.py` 对真实 Inno 安装器执行相同契约；开发安装器不得绑定发布标签，RC/正式安装器必须与 onedir 标签完全一致。`portable_package.py` 与 `installer_package.py` 共享 `release_identity.validate_release_tag_for_build` 做标签与 `BuildVersion` 的一致性校验（`build_portable.py` 在 PyInstaller 前用 `identity_for_tag` 做预检），公开 `verify` 对 `release_tag`/`formal_release`/`release_channel` 篡改有专门拒绝测试。
- 无 `--release-tag` 的便携构建显式强制 `channel="development"`（`BuildVersion(..., channel="development", ...)`），即使有人误改 `version.py` 的 `RELEASE_CHANNEL` 也不会产出「无标签 RC」。
- `portable_package.verify_archive_paths` 与 `installer_package.verify_installer_paths` 提供直接接收路径参数的公开核验函数，`verify_archive`/`verify_installer` 只是 argparse 转发；`release.py` 调用这两个公开路径函数，不再伪造 `argparse.Namespace` 拼接内部参数对象。`verify_archive_paths` 与 `verify_installer_paths` 均在求和/正则匹配前严格校验 `manifest`/`BUILD-INFO.json` 为对象、`files` 每项键集合/非负整数 `size_bytes`/字符串且合法十六进制 `sha256`/无重复路径，再核对总体积，非法清单抛 `CommandError` 而非未捕获的 `TypeError`/`KeyError` traceback（便携与安装器两侧均有自洽重签哈希畸形清单回归测试）。`release.py` CLI 边界相应收窄异常捕获为 `CommandError`/`ReleaseCommandError`/`OSError`/`ValueError`（含 `ReleaseTagError` 与 `JSONDecodeError`）/`BadZipFile`，不掩盖意外编程错误的 traceback。
- `release.py finalize` 先验证两个包，再生成最小完整发布目录：ZIP、EXE、各自 `.sha256`/`.manifest.json`、中文手册、更新说明、SmartScreen 说明、MIT、汇总 `RELEASE-MANIFEST.json`（含 **10 项资产**哈希/大小）和 `SHA256SUMS.txt`（覆盖 **11 个文件**）。
- `release.py verify` 拒绝错标签/提交（相对传入 `--tag`/`--commit`）、缺失或额外资产、路径越界、符号链接、包内容漂移、**与交付内登记哈希不一致的文档篡改**、含 CR 非规范文档、清单字段/模式非法（含 `files` 缺 `BUILD-INFO.json`/`LICENSE.txt`、非字符串 `sha256`、非整数 `size_bytes` 等自洽重签恶意输入，均抛 `CommandError`/`ReleaseCommandError` 而非未捕获 traceback）和汇总哈希遗漏。它核对的是交付内哈希自洽与包身份绑定，不拿运行 `verify` 的当前仓库工作树文档去比对历史 Release 文档（避免在新工作树复核旧 Release 时误报）；流水线内 `finalize` 在精确标签工作树生成文档，`publish` 下载同一 run 产物再按精确 `--tag`/`--commit` 复核。普通用户核验不需要真实第三方服务。

### GitHub Actions 门禁

`.github/workflows/desktop-windows-release.yml`：

1. 只由 `v1.8.0-rc.*` 和 `v1.8.0` 标签 push 触发；没有分支、PR 或手动发布触发器。标签过滤器是 GitHub YAML 静态模式，无法读 Python；为防止未来 `version.py` 升级漏改过滤器导致静默不触发，`test_only_explicit_rc_and_stable_tags_trigger_the_release_pipeline` 额外断言 `f"v{VERSION}"` 与 `f"v{VERSION}-rc.*"` 都在过滤器列表中。
2. Windows build 记录 `Win32_OperatingSystem`、架构和实际 runner image，明确禁止从 `windows-latest` 推断 Windows 10/11。
3. 运行完整桌面测试，真实构建标签对应的 PyInstaller onedir ZIP 和 Inno 安装器。pip 依赖安装方式（`requirements.txt` + `pyinstaller==6.16.0`）与既有桌面 portable/installer 工作流一致，传递依赖未做全量哈希锁定，因此跨天重复构建字节级一致性不作承诺，以每次 Release 的 `SHA256SUMS.txt` 与清单交叉核验为准（已在 `RELEASE-NOTES.md` 说明）。
4. 构建受控真实 `1.7.9-dev` 旧安装器，只用于跨版本验收，不上传为 Release 资产。
5. 必须通过打包 exe 的受控采集/GUI 重启、原生安装/升级/失败恢复/卸载、跨版本和一次性非管理员用户黑盒。**另新增强制实时公开来源步骤 `live_acceptance`**：对同一标签便携 exe 调用 `check_portable.py --mode live --source-url "https://www.dsf.gov.mo/zh-hans/about/tenderInfo" --keyword "开标" --require-windows-gui`（补齐 #1 发布黑盒验收「选择当时可访问的稳定公开来源做一次受控真实采集…实时来源失败不能被伪造成自动化测试通过」）。该步骤无 `if` 跳过条件、无 `continue-on-error`，并显式传入 `--source-name "澳门财政局采购资讯公开列表页（标签发布实时验收）"`（避免 `check_portable.py` 默认值把标签 run 证据误标为 `workflow_dispatch 显式验收`）；实时来源失败会直接使 build job 失败并阻断 `publish`，同时 `live-public-source.json` 通过 `always()` 证据上传保留失败现场。工作流 build job 中**所有**调用 `python` 的步骤（含 pip 安装、`release.py plan`、单测）均显式 `shell: pwsh` 并带 `if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }` 守卫（有测试逐个断言）。
6. 汇总并再次验证发布目录及所有 SHA-256（PowerShell 循环改为 `if ($line -match ...)` 分支内读 `$Matches`、`else { throw }`，保证 `$Matches` 由 `-match` 可靠填充）；上传完整 delivery（精确 `dist/release/*`）与单独验收证据。证据上传**不再使用宽泛 `*.log` 通配**，只列 6 个已知 Inno 日志文件名加 `standard-user-install.log`（已核查 `standard_user_acceptance.ps1`：一次性口令用完立即将 `$plainPassword` 置空、`$state` 无口令字段、`standard-user-install.log` 只是 Inno 安装日志、`check_installer.py` 固定将 `orchestrator_output` 记为 `omitted_to_protect_credentials_and_environment`）以及 `controlled/*.json` 和 `live/live-public-source.json`。
7. 调用现有 `desktop-windows-ui.yml` 的可复用 `workflow_call`，真实 100%/150% UI 是 Release 的必要依赖。`desktop-windows-ui.yml` 行为：
   - `matrix.scale`：`inputs.scale == '100'` 跑 `[100]`、`== '150'` 跑 `[150]`，其余（`both`、`push`/`PR` 下的空值或意外字符串）安全回退 `[100, 150]`（fail-safe 方向，手工 dispatch 的 choice 本身已限制 `both/100/150`）。
   - `WRITE_DPI_REGISTRY` 直接为 `${{ inputs.write_dpi_registry }}`，PowerShell 条件改为 `$env:WRITE_DPI_REGISTRY -ne "false"`：在 `workflow_dispatch` 和 `workflow_call` 中显式布尔 `false` 渲染为字符串 `'false'` 从而跳过注册表写入（即使 `workflow_call` 调用方是标签 `push`，也不再被 `github.event_name` 短路忽略）；而 `push`/`pull_request` 事件无输入时该环境变量为 `''`（空串），`'' -ne 'false'` 为真，保持原有默认写注册表行为。可复用工作流内 `github` 上下文关联调用方，故这一设计刻意不依赖 `github.event_name`。
   - 测试同时锁定 `runs-on` 消费 `inputs.self_hosted`（`self_hosted: false` 时跑 `windows-latest`），以及 `actions/checkout` 不覆写 `ref`（标签 push 调用默认检出调用方的精确 `github.sha`，即被推送标签提交）。
8. Ubuntu publish job 仅在 build 与 UI 成功后运行，下载同一 run artifact，按精确标签和 SHA 再次复核，然后才 `gh release create --verify-tag`。RC 添加 `--prerelease`，正式版添加 `--latest`。Windows 构建步骤显式声明 `shell: pwsh`。
9. 其他桌面工作流没有 `gh release create`；普通 push 仍只上传开发 artifacts。`issue/15-release` 已加入既有 portable/installer 检查分支。
10. **标签工作流的 OS 边界**：该工作流的 Windows build 与复用 UI 都跑在 `windows-latest`（当前为 Windows Server 2025）上。标签 run 全绿并自动创建 Release 只证明标签提交在 Server 2025 门禁通过，**不能替代**真实 Windows 10/11 x64 验收；Windows 10/11 证据必须在打标签前具备并写入验收记录。RC 使用 `--prerelease`，不进入应用更新检查查询的 GitHub `/releases/latest`。
11. **发布确认门与 GitHub Environment（如实说明，不做虚假 YAML 审批门）**：#1 Implementation Decisions 第 24 条规定「正式 Release 只由经过确认的发布标签触发」，因此按规格「经用户确认后的发布标签 push」本身就是确认信号；工作流保持仅标签触发、不添加 `workflow_dispatch` 后门。Spec 审查提出给 `publish` 加 `environment` 审批的建议后，我们查询了 `GET /repos/wangyongjing0128/BidMonitor-AI/environments`，结果为 `{"total_count":0,"environments":[]}`——**仓库当前未配置 GitHub Environment**。在 GitHub 中，YAML 单独写 `environment: release` 若遇到不存在的同名环境只会自动创建一个**没有 required reviewers 保护规则**的环境，并不构成任何人工审批门，反而会让静态阅读者误以为已有保护规则。因此本工作流不添加名义 `environment:` 字段并在 YAML 注释中说明原因；用户已预先授权主会话执行标签/Release，主会话必须在**打标签/推标签之前**核对 Windows 10/11 验收证据与所有发布门槛后执行（标签 push 即规格确认信号，见文末清单）。任何具备仓库标签 push 权限的凭据都能触发该发布，属于仓库权限治理边界；如用户希望 GitHub 端再强制 required reviewers，需要仓库所有者在 GitHub 仓库设置中实际创建并保护 Environment 后再在 YAML 引用（属仓库设置变更，本票未执行也不代做）。

这只是可执行发布门禁，不表示它在当前未推送提交上已经运行成功。

### 最小部署清单、用途与体积

按最小部署原则，目标机器只承担运行职责（PyInstaller onedir 已冻结 Python 运行时，不需要在目标机安装 Python、编译器或源码），文档与验收证据不混入程序运行目录：

1. **程序运行目录**（便携 ZIP 解压后的 `BidMonitorDesktop\` 与安装后的 `%LOCALAPPDATA%\Programs\BidMonitor\Desktop`）：
   - 包含：`BidMonitorDesktop.exe`（程序入口；Server 2025 基线实测 sha256 `49db22ac8e044ca25c108ca735ef61b2204fcbf7151bb80c2d3c54d4160c7cc4`）、`_internal\`（Python 3.12 与生产依赖运行时、含 certifi 公共根证书 `cacert.pem`）、`BUILD-INFO.json`（冻结版本身份，运行时 `BuildVersion.current()` 读取）、`LICENSE.txt`（MIT 许可证）；安装版另含 `.bidmonitor-installed` 空标记（区分安装模式并定位 `%LOCALAPPDATA%\BidMonitor\Desktop` 数据目录）。
   - 排除：`.git`、`.github`、CI/构建配置、源码仓库与 `*.py` 源码仓库副本（运行时模块在 PyInstaller 冻结依赖内）、`test`/`tests`、`docs`/`doc`/`*.md`/`*.rst`、设计/验收文档、证据 JSON/PNG/日志、`__pycache__`/`*.pyc`/`.spec`/构建缓存、`.env`、用户配置（`user_config.json`/`config.yaml` 等）、数据库（`*.db`/`*.sqlite*`）、日志、`original_desktop`/`runtime` 数据目录、非 certifi 的 `.pem` 及 `.key`/`.pfx`/凭据文件。由 `reject_excluded_name` / `reject_excluded_content` 在构建和 `verify` 双向强制，并由 Windows `check_installer.py` `assert_minimal_installed_program` 实测通过。
   - 真实开发基线体积（仅对应 run `52673170758` / `52673170797`）：便携包上传 artifact zip `18208304341` 为 **27,504,951 字节（26.23 MiB）**，安装器上传 artifact zip `18208477328` 为 **20,133,479 字节（19.20 MiB）**（均含包及旁置哈希/清单的 GitHub 上传包体积）。真实 RC/正式包体积与 SHA-256 必须在对应标签 run 生成后以 `.manifest.json` 和 `RELEASE-MANIFEST.json` 为准，不预填。
2. **Release 交付目录**（`release.py finalize` 输出并原样上传为 GitHub Release 资产，共 **12 个普通文件**，`verify` 拒绝任何额外/缺失文件、子目录或符号链接）：
   - 便携 ZIP + `.zip.sha256` + `.zip.manifest.json`：运行包本身、其 SHA-256 和逐项文件哈希/大小清单。
   - 安装器 EXE + `.exe.sha256` + `.exe.manifest.json`：当前用户安装器本身、其 SHA-256 和逐项文件哈希/大小清单。
   - `USER-GUIDE.zh-CN.md`（中文安装/使用/生命周期手册）、`RELEASE-NOTES.md`（更新说明与边界）、`SMARTSCREEN.md`（未签名与哈希核验指引）、`LICENSE.txt`（MIT 许可证）：属于 #15 验收标准和用户故事 58/66 明确要求的用户阅读与法律文件，规范 **UTF-8 LF 字节**合计 **27,686 字节**（约 27.04 KiB；LF 规范分项 `15,277 + 7,655 + 3,674 + 1,080`，按手册/更新说明/SmartScreen/MIT 顺序，已随 #18 合并同步更新手册/说明中的部分升级备份与渠道证据失效说明），不安装进程序目录。**跨平台 LF 契约（三层一致）**：① `.gitattributes` 对 `/LICENSE`、`apps/desktop/docs/release/*.md`、`apps/desktop/packaging/LICENSE.txt` 显式设置 `text eol=lf`（即使 Windows runner `core.autocrlf=true` checkout 也保持 LF）；② `release.py finalize` 通过 `canonical_document_bytes`（把 `\r\n` 规范为 `\n`）写入文档，即使源工作树文件是 CRLF，Release 目录中的文档字节也固定为 LF 规范字节；③ `release.py verify` 拒绝任何含 `CR` 字节或空的发布文档（即便攻击者/误操作重算全部哈希清单也不放行）。因此文档声明的 `27,686` 字节就是 `finalize` 实际生成文档的总字节数；测试 `test_minimal_deployment_doc_byte_total_matches_real_files` 与 `test_finalize_normalizes_crlf_source_docs_to_lf_and_verify_rejects_crlf_even_when_rehashed` 同时校验规范字节总数、真实 `finalize` 输出和 `verify` 拒绝行为。
   - `RELEASE-MANIFEST.json`（汇总标签、提交、通道、`prerelease`/`formal_release` 和 **10 项资产**的大小/SHA-256）与 `SHA256SUMS.txt`（除自身外其余 11 个文件的哈希清单，即 10 项资产 + `RELEASE-MANIFEST.json`）：供发布前后机器与人工交叉核验。
   - 明确排除：跨版本验收用的 `1.7.9-dev` 旧安装器（只放临时目录，不进 `dist/release`）、所有验收证据 JSON/PNG/日志、`.artifacts/`、测试与缓存。合成夹具干跑示例值（非真实 Windows 包，仅在固定测试夹具 `COMMIT=0123456789abcdef…`、epoch `1767000000`、默认 `run-id=local` 与当前 LF 文档下实测）：RC 目录共 **36,426 字节**、正式目录共 **36,277 字节**（均含 12 个文件、`RELEASE-MANIFEST.json` 内 10 项资产；该数字随夹具参数和文档内容变化，仅用于说明目录构成，不构成真实发布大小或哈希承诺）；真实 Release 总体积 = 真实两包及其清单大小 + 上述清单/哈希文件大小，由标签 run 实测产生。

这只是可执行发布门禁，不表示它在当前未推送提交上已经运行成功。

## 最新既有云端证据：仅开发基线

主代理发布前云端提交为 `8f21a834211a62ed5a778b08e4d1afdc81b2ecdf`，tree `e2e401e61e92591818559b20c53d62336db6559e`。其 tree 与本票起始提交 `6146356` 相同，但提交不同。以下结果可以证明该开发基线，不可转移为本票新提交、RC 或正式版通过。

汇总元数据、artifact zip 摘要、job 日志哈希、每个入库文件的 zip 内来源路径和入库文件 SHA-256 见 `evidence/issue-15-actions-8f21.json`（`schema_version: 2`）。

| 范围 | 精确 Run / Job / Artifact | 实际结果与范围 |
| --- | --- | --- |
| Windows UI | Run [52673170748](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52673170748)（`push`，`head_sha=8f21a834`）；100% job `163009092406` / artifact `18209460404`，150% job `163009092781` / artifact `18207639295` | **Run success。** 两档 `status=passed`，各 24 个操作和 24 个截图记录（24 个文件、**22 个唯一内容哈希**，截图哈希与 artifact 内 PNG 逐一核对一致；重复对的成因见后文如实说明）；100% 实测 96 DPI，150% 实测 144 DPI（DisplayConfig `verified=true`），JSON 内嵌版本提交均为 `8f21a834211a62ed5a778b08e4d1afdc81b2ecdf`；AI 三态、理由、纠正、重试、更新、来源和历史均执行。 |
| 托盘/关闭/自启动 | 同一 UI run（`52673170748`）的 lifecycle 证据 | 两档 `status=passed`；真实 `pystray` `SystemTray` 后端（`real_backend=true`）可用分支和 HKCU `Run\BidMonitor` 读回/清理（`autostart_final_absent=true`）通过；托盘菜单通过 `SystemTray.show()/quit()` 公共回调而非模拟鼠标点击 OS 托盘；托盘消失/不可用分支明确记录 `deterministic runtime loss only` / `deterministic failure only` Adapter（各 5 个截图文件，100% 档 **3 个唯一内容哈希**、150% 档 **4 个唯一内容哈希**，细节与像素限制见下文）。 |
| 便携包 | Run [52673170758](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52673170758)；job `163009092068`；包 artifact `18208304341`，controlled 证据 artifact `18207539468` | **Run success。** 真实打包 exe、托盘依赖、受控来源、入库、初启/重启 GUI（窗口标题核对含 `8f21a834`）和历史保留通过，内嵌提交 `8f21a834`。本 run `live_public_source=not_requested`，不能冒充本次实时公开来源。 |
| 原生安装器 | Run [52673170797](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52673170797)；job `163009092408`；包 artifact `18208477328`，证据 artifact `18208403624` | **Run success，`full_issue_14_acceptance=passed`。** 真实 ISCC/Inno 与应用；fresh/data、同版本覆盖、失败恢复、默认卸载保留、重装、错误短语拒绝、明确删除、跨版本和标准用户 10 个场景全部 `passed`，内嵌提交 `8f21a834`。 |
| 跨版本 | 上述 native 证据的 `cross_version_upgrade` | 真实 `1.7.9-dev → 1.8.0-dev`，旧/新 exe `--build-info` 证明版本变化；自动备份创建且验证有效（`backup_created=true`、`backup_verified=true`），历史保留，卸载清理 `status=settled`。不是同版本覆盖替代。 |
| 一次性标准用户 | 上述 native 证据及 `standard-user.json` | `native_result.is_administrator=false`、安装/`--data-paths`/`--build-info` 退出码均为 0、当前用户 HKCU 注册（`current_user_registry=true`）、实际 `LOCALAPPDATA` 路径精确一致；`password_recorded=false`，`user_deleted=true`、`owned_data_removed=true`。 |
| Windows 凭据 | UI run `52673170748` 的 credentials artifact `18209100818` | 唯一 CI 命名空间的 `write`/`read_back`/`delete`/`missing_after_delete` 全为 `true`；`secret_recorded=false`、`target_name_recorded=false`，独立 `cleanup_only` 退出 `passed`。 |
| Workbench | Run [52673170760](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52673170760) | **Run success**，job 日志 Set up 段为 `ubuntu-24.04`；只证明工作台自身，不替代桌面验收。 |

PR #16 对 `8f21a834` 另有 PR 事件触发的 run `52673181404` 等 portable、installer、UI 100%/150% 和 Workbench 成功检查；PR 事件 checkout 的是合并提交 `0d62681dbdc020aededc0ba9a72d60ef2d952250`（tree 同为 `e2e401e...`），与 push run `52673170748` 是不同的运行实例，不能混写 ID。历史失败、修复和各票边界仍保留在 `issue-2.md` 至 `issue-14.md`，没有改写为当时通过。

**补充：主会话曾对审查前中间树推送 `a443d815` 并触发一轮成功检查（非本票子代理推送）**：2026-12-30T16:03:47Z，远端 `issue/15-release` 出现外部（主会话侧）提交 `a443d815f2ac7aea099dee35368665140e5755bd`（父提交 `8f21a834`，单次提交汇总了本票审查前工作树）。本机核对 `git rev-parse 10d5617^{tree}`（审查前本地 HEAD）与 API 返回的 `a443d815` tree 均为 `2a2b2840b5b052fd550b4c3a23fa48f5e2976c5a`，即与该中间审查快照内容逐字节相同。该提交触发的 `push` 事件检查全部 `completed`/`success`：UI run `52787298198`（jobs `163391193002` 100% / `163391193563` 150%，均跑 `Ran 295 tests ... OK (skipped=7)` 及真实 100%/150% GUI/生命周期冒烟）、portable run `52787298209`（job `163391193496`，`295 tests OK (skipped=7)` + 真实 onedir 构建与打包验收）、installer run `52787298206`（job `163391192969`，`295 tests OK (skipped=7)` + 真实 Inno 安装/升级/卸载黑盒）、Workbench run `52787298220`（job `163391193100`，`ubuntu-24.04` 上 `215 tests OK`）。通过 `gh api .../actions/jobs/163391193002/logs` 核对 OS 仍为 **`Microsoft Windows Server 2025` / `windows-2025-vs2026`**。边界：这只能证明**审查前中间树 `2a2b284...`** 在 Windows Server 2025 开发通道门禁通过，**不覆盖**本轮响应独立审查新增/修改的文件，也不构成 Windows 10/11 或 RC/正式验收。此后主会话又在 `a443d815` 上追加了树完全相同的提交 `e546361b5035441437c189423bb5a671a3db8a0f`（父 `a443d815`、tree 同为 `2a2b284...`），其 `push` run 便携 `52789430036`、安装器 `52789430046`、Workbench `52789430094` 均 `success`（因 `e546361` 相对 `a443d815` 的 tree diff 为空，`desktop-windows-ui.yml` 的 push `paths` 过滤未触发 UI push run，主会话补跑 `workflow_dispatch` UI run `52789895181` 亦 `success`）。此后远端 `issue/15-release` 又被主会话推进到 `0a6f6982`（tree `8bf76242...` 对应本地 `7163711`，该轮检查因 CRLF 失败，见下一节），与本票本地基于 `6146356` 的提交历史链不同；主代理后续整合推送前须先核对本地与远端分支差异（不得盲目 force push），并按规则取得用户确认。

### Windows CRLF 云端失败实录、本地复现与跨平台修复（run 52796256838 / 52796256643 / 52796256725）

主会话曾把对应本票本地 `7163711` 内容树（tree `8bf76242f25ef16fab025092397347edb7052a1c`）的提交 **`0a6f6982d962e76e4f029c8fa8f27d131a24a3a1`** 推送到 `origin/issue/15-release`（远端分支指针截至本次核查为 `0a6f6982`；推送非本子代理执行）。该提交触发的三条 `push` 工作流全部 **failure**，经 `gh api` 读取 run/job 元数据与 4 个 Windows job 原始日志核实：

| Run / Job | 工作流与实际 OS | 测试结果与唯一失败项 | 后续原生步骤状态 | 原始 job 日志 SHA-256 |
| --- | --- | --- | --- | --- |
| Run [52796256838](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52796256838)；jobs `163422019381`（100%）、`163422019706`（150%） | Desktop Windows UI smoke；`Microsoft Windows Server 2025`（`windows-2025-vs2026`） | 两 job 均 `Ran 305 tests`（`53.293s` / `51.759s`），`FAILED (failures=1, skipped=7)`；唯一失败 `test_minimal_deployment_doc_byte_total_matches_real_files`，`AssertionError: '25,869 字节' not found` | 真实凭据 Adapter、DPI、DisplayConfig、真实 Tk UI smoke、tray/lifecycle smoke、UI 证据上传全部 **`skipped`**（100% 按 `always()` 设计只执行了 CI 凭据清理和清理证据上传；150% 凭据清理也 skipped） | `098e891848c51b8ecc627104b5a1ce5601247b815503cddad21165bda5f76ce0`；`cccda7d2c6bc5a2f20193610015650c62a5b4a46cb9c387dca9401fd6148c43e` |
| Run [52796256643](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52796256643)；job `163422018107` | Desktop Windows per-user installer；`Microsoft Windows Server 2025` | `Ran 305 tests in 55.178s`，`FAILED (failures=1, skipped=7)`；同一唯一失败 | 真实 onedir 构建、Inno 编译、旧版安装器构建、原生安装黑盒验收全部 **`skipped`**（前面只有 ISCC 元数据探测通过，不是安装验收） | `77689dd11ae2ac532d4aa94727ef7f1367e1a810cdd60e1d6a76592f1a72dd1a` |
| Run [52796256725](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52796256725)；job `163422018718` | Desktop Windows portable development build；`Microsoft Windows Server 2025` | `Ran 305 tests in 46.414s`，`FAILED (failures=1, skipped=7)`；同一唯一失败 | 真实 onedir 构建、打包受控验收、包上传全部 **`skipped`**（只有 `always()` 的 live 状态说明 summary 步骤执行，非 live 采集） | `7e0736df37a6fe27bd89633f27d4de0d6ecf59c48d0dee17b4ce0eaea7ea0c65` |

- **根因（精确到字节）**：这 4 份文档/许可证的 LF 行数分别为 `137 + 58 + 55 + 21 = 271` 行。`.gitattributes` 原先对它们的 `text`/`eol` 属性均为 `unspecified`，Windows runner checkout（`core.autocrlf=true`）把 4 个文件的 271 个 `\n` 全部转成 `\r\n`，每行多 1 字节：`25,598 + 271 = 25,869` 字节（`25,598`/`25,869` 为 `0a6f6982` 失败提交上当时的文档字节数；后续补充 `SMARTSCREEN.md` 说明后当前 LF 文档合计见最小部署节）。测试断言失败准确暴露了 Windows checkout 字节与 Linux 不一致；而且原 `release.py finalize` 用 `shutil.copyfile` 原样复制源文档，若在 CRLF checkout 上打包，Release 目录里的 4 份文档也会变成当时的 `25,869` 字节而非声明值——所以**只改测试不改产物契约是不完整的**。
- **本地真实 Git CRLF 复现（非字符串模拟）**：在本工作树内用 `git clone --no-local -c core.autocrlf=true --branch issue/15-release ...` 克隆出独立检出（`core.autocrlf=true`），`git ls-files --eol` 显示这 4 个文件均为 `i/lf w/crlf`；用同一 Python 环境运行该测试得到与云端完全相同的 `AssertionError: '25,869 字节' not found`（`FAILED (failures=1)`）。随后在未改换行属性的 CRLF 工作树文件上验证修复后测试通过（因为测试按规范 LF 字节计算，而 `finalize` 本身就把 CRLF 源文档规范为 LF 输出）。
- **修复方式（产物、核验、checkout 与测试同源契约）**：新增 `.gitattributes` `text eol=lf` 规则（checkout 层）、`release.py` 公开函数 `canonical_document_bytes` 并在 `finalize` 写文档时写入规范 LF 字节（产物层）、`verify_delivery` 拒绝含 `CR` 的非规范文档（核验层），测试通过公开函数/独立 LF 规范化双重计算期望总字节并用真实 CRLF 输入测 `finalize`/`verify`。修复不会把 `25,869` 改成合法值去迎合 CRLF；Release 产物在任何 OS 上都固定输出 LF 规范文档。
- **修复后本地红绿与 CRLF 实测**：红测 `crlf-contract-red.log`（2 failures + 1 error，sha256 `96d2a99cec11fa5fb9f738c1f2064a443f87cd06e95588c3670b8a44574e1672`）→ green `crlf-contract-green.log`（16 tests OK，sha256 `160159021619adf16510130649858b6477f45569bfbdd9d78b59d25808d5a285`）。修复后在本工作树 LF 环境跑全套 **307 tests，OK（28.143s）**（日志 sha256 `fe8cf952ed3c274ef52b713042ee1b69ef9c2113098e8b162fa327c1761a938e`）；又在 `core.autocrlf=true` 克隆中**强制把 4 份源文档与本文档在磁盘上写成 CRLF 字节**（4 份文档磁盘字节变为 `14,502 + 7,413 + 2,853 + 1,101 = 25,869`）跑全套，仍为 **307 tests，OK（28.841s）**（日志 sha256 `69334a05fdf3966d22c43dfe2467ad0d4ae0b5714941260da1e9a6f3fd5ee1a9`，其中包含 CRLF 输入经 `finalize` 输出 LF 文档及 CRLF 重签哈希被 `verify` 拒绝的真实测试）。

### Windows run 52801093215 实录：LF 文档修复生效、150% 冒烟未映射窗口竞态与修复

CRLF 契约修复提交后，主会话把内容树对应本地 `90f6f3b` 的提交 **`5641d47491d26c1632fe7d8ad50aecd1018cb4ab`**（tree `9175da9149f11c8f24df0e8e600339d63cbef510`）推送到 `issue/15-release`，触发 UI run [52801093215](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52801093215)（`push`，`completed/failure`）。经 `gh api` 核对 run/job/artifact 元数据与原始日志，并查看失败截图：

| 项 | 实际核实结果 |
| --- | --- |
| 实际 OS | 两个 job 日志 Set up 段均为 `Microsoft Windows Server 2025`（`Image: windows-2025-vs2026`），不是 Windows 10/11。 |
| 确定性桌面测试（两 job） | **CRLF 修复在 Windows 上生效**：两 job 均 `Ran 307 tests`（100% `34.781s`，150% `64.737s`）且均为 `OK (skipped=7)`（跳过项为 Windows 平台条件跳过，不计为新执行）。 |
| 100% job `163438489372` | **conclusion `success`**；真实 Tk UI smoke、托盘/生命周期冒烟等步骤成功（只有 `Try the CI-only DisplayConfig source DPI API for 150%` 按 `matrix.scale == 150` 条件跳过，属设计内跳过）。artifact `18261247389`（digest `sha256:8ddb72f6584ca3498ccc0b8839a45cb4ed321c39cd30b48543479958bf6f83ba`）。job 日志 sha256 `3a73fc681bd1b21605816800320646e245b87620ace6a5ec4a1e76858a8a08d3`。 |
| 150% job `163438488893` | **conclusion `failure`**：确定性测试通过后，`Run the real Tk UI smoke with isolated adapters` 失败；后续真实托盘/生命周期冒烟 `skipped`。artifact `18260009609`（digest `sha256:f4b0ffaa331fb1e743bb78423223e9dd3369f317e2a7f3ee89b009c7876a8008`）；job 日志 sha256 `e02ba4131e697bbf7faae26243ccc70b5095310d89a6f52f7527a0695a9718fc`；失败 JSON `gui-smoke-150.json` sha256 `10d2fdfeb05b23c003e67f51ef2bb5f21759922e387ea470808b85892ed5c26e`（`status=failed`、`actual_dpi=144`），`06-failure.png` sha256 `17fb6ae30fa550b71e727b610d617be5befb1876084c64bd6437be9cd3ea5f77`。 |
| 失败精确位置与现象 | 栈：`verify_update_network_error`（`windows_gui_smoke.py:509`）调用 `self.visible_label("无法确认是否有新版本")`（`:335`）进入 `reveal`（`:316`）抛 `AssertionError: 关键控件未进入可视区域：更新检查请求失败，无法确认是否有新版本。请检查网络连接；如遇 HTTP 错误或限流，请稍后主动重试。`；该标签在未映射窗口中为 `width=1,height=1` 初始尺寸。**本机已打开 `06-failure.png` 查看**：画面只有主窗口（搜索配置/网站源配置/通知配置区域），屏幕上没有显示「检查更新」弹窗。 |

**根因（代码核实，不改产品逻辑）**：在 `gui.py` 中 `UpdateDialog` 关闭按钮执行 `destroy`；`gui.py:_check_update` 创建 `UpdateDialog` 后由后台 worker 经 `root.after(0, ...)` 极快地调用 `present(result)` 设置文本。原 smoke 脚本三处都没有过滤「当前已映射可见」：① `find_toplevel` 只看 `winfo_exists()` 和标题——**本机用真实 Tk 实测验证：Toplevel `withdraw()` 后 `winfo_exists()` 仍为 `1`，而 `winfo_ismapped()`/`winfo_viewable()` 为 `0`**，尚未完成首次映射的 `Toplevel` 同样 `winfo_exists()=1`、`winfo_ismapped()=0`；② `wait_for_update_text` 只看 Toplevel 存在和 `cget("text")` 字符串匹配，窗口还没映射上屏文本已更新就会判真并立刻执行回调；③ `visible_label` 全局匹配标签不看所属顶层与标签自身映射状态，于是匹配到未映射窗口里 `1x1` 的标签，`reveal` 正确判定未进入可视区域并报错，紧接着错误处理器截屏 `root` 时弹窗尚未在屏幕上绘制出来，因此 `06-failure.png` 只有主窗口。这解释了为什么 100% 通过而 150% 偶发失败（窗口管理器映射与 `after(0)` 回调的时序竞态）。也可能是查找途中/旧同名未销毁窗口重叠造成同类问题——同一套修复一并覆盖。

**修复（只改 smoke 查找/等待逻辑，不删除、不放宽任何验收断言）**（本地提交 `48a0c5f971bc2bd684d66f487bc9bc679d94aa03`）：
- 新增模块函数 `is_mapped_visible(widget)`：沿 `master` 祖先链逐级检查 `winfo_exists()`、`winfo_ismapped()`、`winfo_viewable()` 全真，捕获 `TclError` 返回 `False`；`walk_widgets` 跳过已销毁/访问抛 `TclError` 的子树。
- `find_toplevel` 只匹配已映射可见 Toplevel（仍要求恰好 1 个，0 个或 2 个仍抛 `AssertionError`）；`find_by_text` 只匹配已映射可见按钮/复选框（仍严格唯一，隐藏/`pack_forget` 按钮不会被当可点按钮）；`visible_label` 只匹配当前可见标签（**仍保持「恰好一个可见标签」断言**）；`reveal` 的可视区域判定增加 `is_mapped_visible(widget)`；`assert_download_unavailable` 改用 `is_mapped_visible`。
- `wait_for_update_text` 谓词要求「检查更新」Toplevel **已映射可见**且匹配文本标签本身**已映射可见**才触发回调。
- 新增 `close_and_wait(dialog, button_text, next_step)`：点击关闭按钮后，用 `wait_until` 等到该弹窗及**所有同名 Toplevel 真正 `winfo_exists()==0`（销毁，而非仅隐藏）**后才执行下一步。已应用到「关于」、下载确认取消/确认关闭、「无新版」「网络错误」「非法响应」各弹窗流转（`verify_update_network_error` 的 `visible_label` 两条文本断言、`关闭` 按钮可视断言、`assert_download_unavailable` 全部原样保留，仅最后关闭动作改为 `close_and_wait`）。
- 新增确定性测试 `apps/desktop/tests/test_gui_smoke_lookup.py`（纯 Python stub 继承 `tk` 控件类但 `object.__new__` 不连接显示器，可在无显示环境运行）：覆盖未映射/withdrawn/`winfo_exists=1` 顶层过滤、销毁途中 `TclError` 安全、可见性祖先链、`find_by_text` 唯一性、`visible_label` 忽略 `1x1` 未映射旧标签且拒绝两个可见同名、`wait_for_update_text` 谓词在未映射时 False/映射后 True、`close_and_wait` 等到真正销毁且无同名存活才触发且仅一次、已销毁时不再点按钮。**TDD 记录**：红测 `8` 项失败（4 failures + 4 errors，日志 sha256 `d575958956e1bf23ea178ead44e506f843b5ef0756b97c3e4bb74a10713dc49f`）→ 绿测 `8` tests OK（sha256 `c77a306051cf8e1ddde4c77d56f2b7a975e1005f12207d2358b24592c58384a1`）。
- **真实 Tk 端到端本地验证（明确不是 Windows 原生 DPI 验收）**：在 Linux Xvfb 下用 `--functional-only` 跑 `windows_gui_smoke` 100% 3 次、150% 3 次共 **6/6 全部退出码 0、`status=passed`、`windows_acceptance=not_run_functional_only`**；跑 `windows_lifecycle_smoke --functional-only` 100%、150% 各 1 次均 **退出码 0、`passed`** 且无残留线程（共享 `find_by_text`/`find_toplevel`/`walk_widgets` 改动对生命周期冒烟无回归）。

### 合并 #17/#18 集成线与原生阻塞清零（最新状态）

- 主会话已完成 #17（`closedAt=2026-12-30T16:38:41Z`）与 #18（`closedAt=2026-12-30T17:44:10Z`）并关闭，合入 `integration/desktop-1.8.0`：本地 `integration/desktop-1.8.0` HEAD 为 `108d72519e029c8f3575757508cf9c34682510f8`（tree `232d54c6a87ab736a9f8d02b619803735f63591c`），远端 `integration/desktop-1.8.0` 同步提交为 `7b6bbefe27de14527eacc301ea448693f931e075`（tree 同为 `232d54c6...`）。经 `gh api` 核实远端 `7b6bbefe` 的 4 条 `push` 检查全部 `completed/success`：UI `52804623761`（job `163450594806` 等，job 日志确认 OS 为 `Microsoft Windows Server 2025` / `windows-2025-vs2026`，`Ran 297 tests`——`integration` 树不含 #15 测试所以是 297 条）、portable `52804623923`、installer `52804623724`、Workbench `52804623933`（Ubuntu）。
- 按主会话明确指示，本票分支在本地执行了 `git merge --no-ff integration/desktop-1.8.0`（本地合并提交 `0f3bb33436dbe696548c1cf318dd6d424b4393c1`，其父为本地 `48a0c5f` 与 `108d725`；合并时 merge-base 为 `61463564bbd648846e1a16d4eb75d9bb811389c3`）。合并**自动完成无冲突文件**（`ort` 策略，`README.md` 自动合并同时保留 #15 发布文档/版本段落与 #18 部分升级备份/恢复证据失效说明）。
- 合并范围核对：`git diff 48a0c5f HEAD --` 对本票的 `windows_gui_smoke.py`、`windows_lifecycle_smoke.py`、`desktop-windows-release.yml`、`desktop-windows-ui.yml`、`.gitattributes` 和 `apps/desktop/packaging/` **均无改动**（即 #18 未触碰这些文件，合并后我们的冒烟修复与发布工程原样保留；此处检查是在文档收尾提交前对合并提交本身核对的）。随后把 `USER-GUIDE.zh-CN.md` 和 `RELEASE-NOTES.md` 中备份/恢复/升级描述与 #18 已验证语义（手工备份仍为完整配置+数据库；`--prepare-upgrade` 升级备份允许仅配置/仅数据库部分归档、恢复只替换包含成员；恢复成功后旧渠道验证证据失效、验证在途时拒绝恢复）对齐，并同步重算最小部署 LF 字节数与测试守卫。

### 证据来源链路与错位修正（证据真实性审计）

接替者对未提交草稿中的证据逐文件做了来源审计，发现并修正了一处跨 run 归属混写：

1. **草稿错位（已修正，不掩盖）**：初稿入库的 7 个 UI/凭据 JSON 文件名带 `-52673170748`，表格也写 run `52673170748` 和 job `163009092406`/`163009092781`，但填写的 artifact ID（`18206899952`、`18209015944`、`18208648072`）经 GitHub API 核对实际属于 **PR run `52673181404`**（其 `workflow_run_id=52673181404`、artifact 名带 `52673181404`），且这些 JSON 内嵌运行提交是 PR 合并提交 `0d62681d...`（`03:44:38` 开始），不是文件名暗示的 `52673170748` 的原始字节。
2. **修正方式**：重新用 GitHub REST API 下载 push run `52673170748` 的真实 artifact（`18209460404`、`18207639295`、`18209100818`），本地 zip SHA-256 与 API 返回的 `digest` 完全一致（分别为 `c6ab0668cd054afbeae2a3c7c4a61f9d17c7dbed2fc2c5631fb582643a1a2c60`、`ada68eea6acda95ec4cd9cf842d75a2c4bd585d6859727d903c5b3006eaa1ca7`、`eff29bf2abfec92c9f8bd305e2d75bf1be6c0833aa5a44ad34cada5db32d123f`），把 7 个 UI/凭据 JSON 替换为这些 zip 成员的原字节。两张关闭 PNG 经比对与 run `52673170748` artifact 内 `issue-13/scale-{100,150}/02-close-choice-tray-remember.png` **字节完全相同**（SHA-256 未变）。
3. **原本正确的部分**：3 个便携/安装器 JSON（`issue-15-portable-controlled-52673170758.json`、`issue-15-native-52673170797.json`、`issue-15-standard-user-52673170797.json`）经核对原本就与 run `52673170758` 证据 artifact `18207539468`（zip sha256 `f457457bd1c1e15ed6a05aa6ce155a19081d841152af210086809a15a00cfd3b`）和 run `52673170797` 证据 artifact `18208403624`（zip sha256 `e8a111e275440e34caed155224a0f6eb714b2e8c7ef4e86591bf2cd8503fd68a`）中的成员字节完全一致，SHA-256 未变。
4. **可复核闭环**：当前 12 个入库证据文件全部满足——artifact API `digest` == 本地下载 zip SHA-256、artifact `workflow_run_id` == 文件名 run 后缀、入库文件字节 == 该 zip 对应成员字节，且 GUI/便携/安装器 JSON 内嵌提交 == `8f21a834...`。离线测试 `test_issue15_evidence_index_matches_files_provenance_os_and_channel_catalog` 校验 `evidence_sha256`、run/artifact 归属、OS 声明和渠道目录一致性，CI 不访问网络即可运行。本地 `.artifacts/`（经 `.git/info/exclude` 排除）中的旧下载目录（如 `cloud-artifacts/`）仅为历史临时文件，不是上述入库文件的来源。Windows 原始 JSON 为 CRLF 行尾；为保持与 zip 成员逐字节一致，`.gitattributes` 按仓库既有 `research/source-census/*.csv -whitespace` 先例对 `issue-15-*.json` 设置 `-text -whitespace`，禁止换行转换并豁免 CRLF 的 `diff --check` 行尾告警。
5. **包 artifact 本地整包复核边界**：包 artifact `18208304341`（约 27.50 MB）和 `18208477328`（约 20.13 MB）的 ID、名称、`workflow_run_id`、`size_in_bytes`、`digest` 已通过 GitHub API 核验；接替者尝试把整包 zip 下载到本地做二次 `verify` 时网络连接被对端重置（`read: connection reset by peer`），**未完成**本地整包二次解包复核。真实包的字节/内容/清单核验以对应 Windows run 内 `check_portable.py` / `check_installer.py` 实际执行通过的结果及上述入库证据 JSON 为据，不把未完成的本地整包复核写成已完成。

### 真实 OS 的硬性判定

通过 `gh api repos/wangyongjing0128/BidMonitor-AI/actions/jobs/<job_id>/logs` 直接取得的 **4 个 Windows job**（UI 100% `163009092406`、UI 150% `163009092781`、portable `163009092068`、installer `163009092408`）的 Set up job 原始日志均明确写出：

```text
Microsoft Windows Server 2025
Image: windows-2025-vs2026
```

这 4 份 job 日志的 SHA-256、字节数和匹配行已记录在 `issue-15-actions-8f21.json` 的 `actual_windows_environment.job_log_os_verification`（例如 job `163009092408` 日志 sha256 `1122dccc663161d848d16cc2c21d5f622f228619695ae069bd65d4832c4d2479`）。GUI/lifecycle/credential JSON 同时记录 `Windows-2025Server-10.0.26100-SP0` 和 AMD64 Python 3.12.10。因此：

- 可以声明 **Windows Server 2025 x64** 的 100%/150% 和上述场景已验证；
- **不可以**声明 Windows 10 或 Windows 11 已验证；Windows Server 2025 不是 Windows 10/11；
- 标签发布工作流里 `windows-latest` 的 UI/build 全绿同样只是 Server 2025 证据，不能替代 Windows 10/11；
- Linux/Xvfb 文件（包括旧 `issue-14-gui-smoke-*.json`）只证明 Linux 下的功能调试，不是 Windows 证据；
- 当前开发证据不证明尚未构建的 RC/正式版本。

### 关闭对话框人工查看

接替者已实际打开并查看当前入库的 `issue-15-close-100-52673170748.png` 与 `issue-15-close-150-52673170748.png`（SHA-256 与 run `52673170748` 内 `02-close-choice-tray-remember.png` 一致）：两档均可清楚读到「后台到托盘」「停止并退出」「取消」和「记住本次关闭选择」，文字完整无截断。这支持 #13 关闭选择对话框在 Server 2025 当前开发基线上可读，但不外推到 Windows 10/11 或尚未构建的 RC/正式包。

### 截图唯一哈希与生命周期 PNG 像素边界（Spec 审查 A2 复核后的如实披露）

独立 Spec 审查发现入库的 `issue-15-lifecycle-100-52673170748.json` 中 04/05 两个截图条目 sha256 相同。接替者下载核对了对应 artifact 内全部 PNG 字节、读取了生成脚本代码并实际打开图像查看，结论如下（不修改、不重算、不美化任何原始产物）：

1. **GUI smoke 的 24 个文件 = 22 个唯一内容哈希**（100% 与 150% 两档相同）：两对重复分别是 `08-ai-criteria-visible.png` 与 `12-ai-enabled-after-confirmation.png`、`11-ai-enable-disclosure.png` 与 `20-ai-enable-disclosure.png`。核对 `windows_gui_smoke.py:566` 与 `:619`，前者两次调用 `self.capture(..., self.view.ai_prompt_text)` 抓的是**同一个 Label 控件**的屏幕矩形且该标签文本未变，故像素字节相同属预期；`11`/`20` 两次都走 `self.capture("ai-enable-disclosure", dialog)`（`windows_gui_smoke.py:638`）抓同一个「AI 数据外发与费用确认」对话框，像素相同亦属预期。
2. **生命周期关闭对话框 `02` 与 `03` 字节相同**（100% 均 sha256 `a539dd37b6d8c679581c763edd527a90dc174c07791703323f7d84c8f3f4ee7d`，150% 均 `0572ffe2135f9dc227464bb1380e822390c743bc5288dd88dd7003bc6de265c3`）：`windows_lifecycle_smoke.py` 的 `close_with_choice` 在弹出同一个「关闭窗口」对话框后、分别点击「后台到托盘」或「停止并退出」按钮**之前**抓屏；同一对话框本身同时展示三个按钮和复选框，所以两次抓屏天然相同。入库的 close PNG 真实呈现该共享对话框（非两个不同界面）。
3. **生命周期托盘异常分支 `04`/`05` 的 PNG 不能作为「肉眼看到两条不同错误提示」的像素证据**：
   - 100% 档 `04-tray-disappeared-window-restored.png` 与 `05-tray-unavailable-visible-error.png` **字节相同**（各 44,256 字节，sha256 均为 `e12468e8d15c3358325f68be7b140c708c57a0263e06ed1f5afe4026716e76e6`），因此 100% lifecycle 的 5 个 PNG 文件只有 **3 个唯一内容哈希**。150% 档 `04`/`05` sha256 不同（`903dda20c156c4f5e5ba8b48fe7360012bd1e3088a9d8342cfceb598164d1a19` 与 `cf8504f2e8eb9813c1e59e2cbe40c88943deac9c1883c82a75bc0ebf9ca8f89f`），故 150% 有 **4 个唯一内容哈希**（其第 2 对相同来自上述 `02`/`03`）。
   - 实际打开 100% `04`、100% `05` 和 150% `05` 查看：三张 PNG 画面都是**主窗口顶部视图**（「搜索配置」「网站源配置」等区域），画面里**没有显示那两条托盘错误状态文字**。原因在脚本抓取机制：`reveal` 只做 `canvas.yview_moveto(...)` 与 `root.update_idletasks()` 后即调用 `ImageGrab.grab(bbox=view.root 屏幕矩形)`，没有完整事件/重绘同步，抓到的屏幕像素仍停留在窗口顶部初始帧；而 `controls` 几何探针记录的是当时 Tk 控件坐标状态。
   - 因此这两条托盘异常分支（本身也明确是确定性失败 Adapter 场景）已验证的依据是脚本在真实 Tk 上的断言通过（窗口状态非 `withdrawn`、监控 `lifecycle_status()["busy"]` 为真、`messagebox.showerror` 提示非空、`label_containing`/`visible_text` 匹配）以及 JSON `controls` 中记录的两条**不同**真实控件文本（「系统托盘后端已停止，窗口已恢复；不再显示为后台运行。」与「系统托盘启动失败：确定性托盘不可用；窗口仍保持打开，监控未转入后台。」，记录时 `fully_visible_in_viewport=true`），而**不是** 04/05 PNG 里可直接读到的错误文字。所有原始 PNG 仍在 run `52673170748` 的 artifact `18209460404`/`18207639295` 中可凭 sha256 核对（本票未额外复制这 4 张大图进仓库以免把不能区分错误文字的图当成视觉证据，只入库哈希与 `path_in_artifact`）。
   - 若用户要求正式验收中「错误提示文字必须在 PNG 截图里肉眼可读」，需由主代理在后续验收中修正抓屏前重绘/滚动稳定逻辑（或人工在真实 Windows 上截图读图）后重跑验收；这属于后续验收执行事项，本票不修改既有 smoke 脚本去伪造当前基线的历史截图。
4. **JSON 内 `issue` 字段含义说明**：入库证据 JSON 内出现的 `"issue": 11`（GUI smoke）、`"issue": 13`（lifecycle）、`"issue": 7`（凭据）和 `"issue": 3`（便携）是各既有验收脚本写入的**脚本来源规格编号**（分别来自 #11/#13/#7/#3 脚本），文件名前缀 `issue-15-` 表示「汇总给 #15 审查的证据副本」，实际采集 run/artifact/内嵌提交以 `evidence_source_paths` 与内嵌 `8f21a834` 为准。

## 公开来源证据汇总

| 时间 / 证据 | 实际结果 | 明确限制 |
| --- | --- | --- |
| 2026-12-29 01:40:21–01:40:23 UTC；`issue-2-controlled-public-source-20261229.json` | 澳门财政局采购资讯一个公开列表页；提取 50 个链接，「开标」新增 16 条；新进程历史 16 条，两个退出码 0 | 不依赖 Chrome/AI/通知；只请求列表页，未验证 PDF/详情；发布日期未提取，不承诺持续可用或完整覆盖。 |
| 构建后实时 Run [52461992648](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52461992648)（`workflow_dispatch`，`head_sha=1e6efb26bdbcddefcd202ec6eec5b5aa45ebe66a`，`conclusion=success`），artifact `18119587444`（API `digest=sha256:d76e9d5b96af24c12a44fe38d95352df2de6fd66d1d2faa009adca03e1dbc90b`） | `issue-3.md` 记录为 `status=passed`、`live_public_source=passed`、完整 #3 通过；同类 50 链接/16 条及 GUI 重启 | 属于 #3 当时提交 `1e6efb26` 的构建和当时网站状态（本次复核了 run/artifact API 元数据与 `issue-3.md` 记录，未重新下载解包该 live artifact，也未在当前提交重新实时采集），不是当前 #15 提交或当前实时复采。 |

其他受控本机 HTTP 证据只验证打包和安装流程，不属于公开互联网正结果。常规测试不依赖实时网站，实时失败不得改写为通过。

## 通知未验证/禁用证据

`issue-12.md` 及当前公开 `DesktopApplication.notification_channels()` 契约一致：

- **已验证：无。** 本票及 #12 均未使用真实邮件、PushPlus、阿里云短信或阿里云语音账号。
- **未验证：邮件、PushPlus、阿里云短信、阿里云语音。** 新安装默认禁用；旧显式开关保留但未验证标记不消失。
- **禁用：腾讯云短信、企业微信。** 前者只有模拟占位，后者未接桌面自动通知；均不进入自动流程或产生成功账本。
- 机器可读核对：直接调用当前代码 `channel_catalog({})`，`release_notes` 逐字为 `verified=[]`、`unverified=["邮件","PushPlus","阿里云短信","阿里云语音"]`、`disabled=["腾讯云短信","企业微信"]`；`issue-15-actions-8f21.json` 同时保存该原文和精确渠道 ID（`email`、`pushplus`、`aliyun_sms`、`aliyun_voice`；`tencent_sms`、`enterprise_wechat`），并由上述离线测试断言与 `channel_catalog({})` 一致。
- 已提交只表示请求发出/受理；已送达必须有真实回执。`BizId`/`CallId` 不是送达证据，其值及散列不进入渠道证据。
- 真实验证需要明确同意、合法配置和授权目标；配置/目标变更、失败或恢复后旧证据均需失效处理。#18 的恢复证据失效修复已由主会话完成并 **CLOSED**（`closedAt=2026-12-30T17:44:10Z`），并随本地 `integration/desktop-1.8.0`（`108d725`）合并进入本分支，合并后桌面全套测试通过（其精确目标提交的云端 CI 仍属 AC1 待跑项）。

## 本票验证与未运行边界

- TDD 原始 red/green 日志位于本地未提交的 `.artifacts/issue15/`（被 `.git/info/exclude` 排除，不进入提交或发布包；前一实现者日志全部保留未删）。第三方复核无需这些本地文件即可自行运行下方公开命令复现；本地日志 SHA-256 另列作旁证而非替代命令。公开测试覆盖标签、版本源动态派生、PyInstaller 前预检、包身份、RC/正式安装器、完整发布目录、中文文档、工作流门禁、生命周期截图唯一哈希披露说明与入库证据索引一致性。
- 接替者先红后绿（两轮均保留本地红绿日志）：
  - 第一轮（版本源/基础派生/`workflow_call`）：red `resume-red.log`（7 failures + 1 error，sha256 `038082f6381553cba9665f22fd16156308cec13286e622f49ddf029ea5136888`）与 `evidence-index-red.log`（证据索引旧哈希不一致失败）→ green `resume-green.log`。
  - 第二轮（响应两轴独立审查：强制 dev 无标签通道、`verify_*_paths` 公开接口、畸形 `files` 清单拒绝、标签实时来源步骤、DPI `-ne "false"`、`-match` 分支、资产数/截图唯一哈希文档）：red `review-fix-red2.log`（**7 failures + 3 errors** 针对真实实现缺口；另有首轮一次测试文件自身 `patch` 导入/`addCleanup` 顺序笔误在 `review-fix-red.log` 中已修正后重跑红测确认，不把测试笔误算作产品红测）→ green `review-fix-green.log`（目标 42 tests OK，sha256 `eb32645d114d36e1b606609685b941ccec039de4f28df36b2f858eae09405927`），red2 sha256 `9d44b17d32a6f7f44f84e9faf1032f2f1fb5c983a0641ef959e1cd1cb1b0c901`。
- 桌面全套可复现命令（在任何装有 `requirements.txt` 的隔离 Python 3.12 环境 `python` 下运行）：`xvfb-run -a python -W error::ResourceWarning -m unittest discover -s apps/desktop/tests -v`。审查前中间提交曾为 293/295 tests OK；本轮审查修复后在**本工作树自有隔离环境**（`.artifacts/issue15/desktop-venv`，不借用其它 worktree 环境）连续两次完整实测 **305 tests，OK**：`31.806s`（日志 sha256 `a0c836fad7f6059b552ca53761f8fece0c2c5f0a46651300ffb8db83c90546ee`）与文档收尾前最后一次 `27.830s`（日志 sha256 `5a8a764b057d82e6191719add25e413ed563bbdbaf4aa29e040c6e15b0e87c46`；该次运行后仅修改本文档记录文字并复跑文档/工作流测试确认通过，Python 代码、测试代码与工作流未再变动）。期间曾因兄弟会话并行重建 `issue-17` 工作树的 venv 导致借用该环境的命令返回 `127 not found`，该次命令不算测试通过也不算断言失败，改用本工作树自有 venv 重跑得到上述结果。Linux Xvfb 桌面测试只证明确定性业务/夹具行为，不是 Windows 原生验收。
- 根目录工作台套件可复现命令（在装有 `deploy/test-requirements.lock --require-hashes` 依赖的环境执行 `python -m unittest discover -s tests -q`）由接替者在本工作树自有 `root-venv` 三次实测通过：**215 tests，OK（194.456s）**、**215 tests，OK（184.825s）**，以及审查修复后最后一次 **215 tests，OK（184.367s）**（该次日志 sha256 `6f3d5a1c2e719cf136185f99759d17b1ec4064a76abc64dd8c411c77eaee2e9a`）；只有既有 StarletteDeprecationWarning。根目录 `tests/` 不引用 `apps.desktop.packaging` 或桌面 workflow。前一实现者曾因系统环境缺依赖出现导入错误未计为通过，该边界继续如实保留。
- 官方 actionlint **1.7.7**：发行 tar.gz 的 SHA-256（`023070a287cd8cccd71515fedc843f1985bf96c436b7effaecce67290e7e0757`）经本地保存的官方 `checksums.txt`（其 SHA-256 `ac22e6577b8d133c7cd779682e65712ef722e719a297633699a4da05e9f351e0` 与既有校验文件一致）核对匹配，二进制 SHA-256 为 `9f7dedb4e23f89f2922073d1a6720405b7b520d4f5832ebb96f0d55a2958886c`。用它检查仓库全部 **5 个** workflow 文件（含本轮加入 `live_acceptance` 后的 `desktop-windows-release.yml` 和修改后的 `desktop-windows-ui.yml`），**退出码 0、输出 0 字节**（空输出日志 sha256 即空串标准哈希 `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`）。Python `compileall` 与 `git diff --check` 均通过。
- 入库证据复核：12 个文件 SHA-256 与索引一致，且全部与 API `digest` 匹配的 artifact zip 成员字节一致；4 个 Windows job 原始日志均确认 `Windows Server 2025`。
- 本地合成 onedir/ISCC 夹具只测试公开命令，不冒充真实 Windows exe、Inno 编译或安装验收；真实原生证据只来自上述 Actions。
- 当前执行环境经核对为 **Ubuntu 24.04.5 LTS / x86_64 / Python 3.12.3**；`which pwsh`、`which ISCC` 均无结果，本环境没有真实 Windows、pwsh、ISCC，也没有购买证书或访问任何真实第三方通知/AI 付费账号。
- 本票 GitHub Actions 状态分层如实记录（全部为时间点历史或已标明范围）：① 审查前中间树 `2a2b284...`（远端 `a443d815`/`e546361`）在 Server 2025 云端通过（旧树 295 tests）；② 对应 `7163711` 树的 `0a6f6982`（tree `8bf76242...`）4 个 Windows job **全部 failure**（CRLF 文档字节差，原生步骤 skipped）；③ 对应 `90f6f3b` 树的 `5641d474`（tree `9175da91...`）run `52801093215`：CRLF 文档测试已通过（两档 `307 tests OK (skipped=7)`），100% UI job **success**，但 150% job 在真实 GUI smoke `verify_update_network_error` 因未映射窗口控件匹配竞态 **failure**（lifecycle 步骤 skipped，见下节实录）；④ 本地随后修复冒烟查找逻辑（`48a0c5f`）并按主会话指示合并 `integration/desktop-1.8.0`（`108d725`，含 #17/#18），形成合并后本地提交树；**本票最新合并后目标提交尚未推送，精确提交 SHA 上的 GitHub Actions 尚未运行**（由主会话按用户预授权同步执行并核验全绿）。
- 真实 RC/正式 ZIP、安装器、哈希：**尚未生成**。`SHA256SUMS.txt` 由标签 run 对真实资产生成，不能预填旧开发哈希。
- GitHub Release 与 `v1.8.0*` 标签：**未创建**。
- Windows 10/11 x64：**未运行，正式验收阻塞**。
- 阻塞 Issue 实时状态（2026-12-30 经 GitHub API 复核）：**#17 已 CLOSED**（`closedAt=2026-12-30T16:38:41Z`），**#18 已 CLOSED**（`closedAt=2026-12-30T17:44:10Z`）；#1、#15 仍 OPEN（总规格与发布票本身）。#15 当前**无开放的原生 blocked_by Issue**，AC1 仅剩精确最终提交推送与云端全绿。离线证据测试只对 `remaining_blockers.open_issues` 做类型/结构断言，不把某票开/关状态写死成永久不变量。另注意：`evidence/issue-15-actions-8f21.json` 的 `audited_at_utc`（`2026-12-30T15:48:07Z`）早于 #17 关闭时刻（`16:38:41Z`），所以该索引内 `remaining_blockers.open_issues: [17, 18]` 是**采集时刻的历史快照值**，最新实时开/关状态以 GitHub 与本段带时间戳的记录为准，二者不矛盾。用户故事 66 的 MIT 许可证文件（根目录 `LICENSE` 与打包 `LICENSE.txt` 一致，保留 `Copyright (c) 2025 BidMonitor 开源项目`）已备齐，上游仓库树中无既有根 `LICENSE` 文件。
- `upstream/main`：**已于 2026-12-30 只读预检并在提交收尾时经 GitHub API 复核**（`repos/zhiqianzheng/BidMonitor-AI/commits/main` 仍为 `23a8df9e49b09906ead35d4dfdf31853913b3108`，已是 HEAD 祖先，待合并上游提交 0；复核期间 `git ls-remote` 遇到一次 GnuTLS 传输中断，随即用 GitHub API 成功核实同一 SHA）；打标签前仍须在最终候选提交上再次检查。

## 主代理后续发布命令建议（条件满足前不要执行）

1. **通知主代理同步最终本地提交并跑精确 SHA 云端检查**：远端 `origin/issue/15-release` 截至本次核查为 `5641d474`（内容对应本地 `90f6f3b` CRLF 修复 tree `9175da91...`，其上不含本地后续 `a9d3ac8` 审查小项修复、`48a0c5f` 冒烟查找修复以及本地 `integration/desktop-1.8.0` 合并提交 `0f3bb33` 与状态文档提交）。远端分支链（`8f21a834` 起）与本地链（`6146356` 起）历史父链不同但中间树曾多次逐字节对应；**请主会话按它此前同步的方式把本地最终净改动同步到远端 `issue/15-release`**（避免未经确认 force push；用户已预授权主会话在核对门槛后执行推送）。同步后核验远端推送提交的 tree 与本地交付最终 tree 一致（若不同须显式列出差异），并以**精确远端提交 SHA** 取得 UI 100%/150%、portable、installer、Workbench 等相关 Actions 全部 `completed/success`，确认真实 GUI/安装/构建步骤均为 success 而非 skipped。
2. #17、#18 均已关闭，本票本地分支已合并 `integration/desktop-1.8.0`（本地 `108d725`、远端 `7b6bbefe`）；在最终候选提交上重新只读/必要时合并检查 `upstream/main`（当前 `23a8df9` 无待合并更新；如有新上游提交，小步合并且完整重跑桌面验证）。AC1 确认后只剩**精确最终目标提交上的云端检查全绿**（若 #15 合入 `integration/desktop-1.8.0` 后以集成分支精确提交作为发布候选，需在该精确提交 SHA 上确认全部相关 Actions 成功，且候选包/版本身份来自该提交）。用户已预先授权主会话按门槛执行分支/提交/推送/PR/标签/Release/关闭真正完成的 Issue；本票 #15 是否关闭须由主会话确认 AC4 等真实验收完成后决定，本子代理不关闭任何 Issue。
3. 在真实 Windows 10/11 x64 分别设置 100% 和 150%，记录 `Get-CimInstance Win32_OperatingSystem` 的 Caption/Version/OSArchitecture（确认 Caption 是 Windows 10 或 Windows 11 而非 Server）及实机/runner 信息，并复播核心 GUI、便携包与安装/升级/卸载流程；人工读取 PNG，不能只记录脚本绿色。注意上文 A2 复核发现：`windows_lifecycle_smoke.py` 在 `reveal` 后未做完整重绘同步就抓屏，导致 `04`/`05` 像素停留在窗口顶部而非错误文案——在真实 Windows 10/11 验收时如需以截图证明两条错误提示肉眼可见，请人工在状态提示可见时截图读图（或另开缺陷修正脚本抓屏时序后重跑），不要把旧 `04`/`05` PNG 当作视觉差异证据。在具备真实 Windows 10/11 证据前，不得勾选 #15 第 4 项，也不得把标签工作流的 Server 2025 绿色当作替代。
4. 复核 `RELEASE-NOTES.md` 与验收记录反映最终精确提交及最新证据状态，确认 `version.py` 的 `VERSION` 与工作流标签过滤器一致（已有测试把关）。按用户对主会话的预授权，主会话在核对上述门槛（精确 SHA 云端全绿、真实 Windows 10/11 证据、`upstream/main` 复核、最终改动独立审查无阻断）满足后创建并推送 RC 标签。标签 run 会额外执行强制 `--mode live` 公开来源实时采集（默认澳门财政局列表页、关键词「开标」），若该实时网站临时不可访问，标签 run 会按规则失败且不创建 Release（这符合「实时来源失败不能伪装通过」，此时应排查来源/网络并在获确认后重跑，不得删除 live 门禁来硬发）。以下命令仅为获用户确认后的主代理示例（本票未执行）：

```powershell
$commit = "<已完成上述验收的完整提交>"
git tag -a v1.8.0-rc.1 $commit -m "BidMonitor Desktop 1.8.0 RC1"
git push origin v1.8.0-rc.1
gh run list --repo wangyongjing0128/BidMonitor-AI --branch v1.8.0-rc.1
# 找到 Desktop Windows confirmed tag release 的精确 run 后：
gh run watch <run-id> --repo wangyongjing0128/BidMonitor-AI --exit-status
gh release view v1.8.0-rc.1 --repo wangyongjing0128/BidMonitor-AI
```

5. RC 工作流内的 `build` 与 `ui` job 跑在 `windows-latest`（当前 Server 2025），且标签 push 后若 build+UI（及标签 build 内的 live 来源门禁）全绿会自动创建带 `--prerelease` 的 GitHub Release（无 YAML 假 environment 门，仓库也未配 required reviewers）。用户已预授权主会话执行标签/Release，**主会话负责按规格门槛顺序把关**：若严格按 #15 AC4「在 Windows 10/11 x64 完成验收并留证」是正式发布的前提，则正式 `v1.8.0` 必须在真实 Windows 10/11 x64 100%/150% 证据具备后才打标签；对于 RC 是否允许先在 Server 2025 门禁出 prerelease 再到真实 Windows 10/11 补验 RC 产物，由主会话按用户对 #15 的要求决定并如实记录顺序（不能把 RC 的 Server 2025 证据写成 Win10/11 验收）。正式 `v1.8.0` 前必须全部满足：真实 Windows 10/11 x64 100%/150% 证据、#17/#18 等所有阻塞 Issue 关闭、精确候选提交云端检查全绿、最终候选提交 `upstream/main` 复核、最终改动独立审查无未解决阻断、主会话按用户预授权核对后执行。随后 `gh run watch` 精确 run 并用 `release.py verify` / `SHA256SUMS.txt` 核验 Release 资产；不能用重复推送普通分支代替标签，也不能重打已有标签绕过审计。
