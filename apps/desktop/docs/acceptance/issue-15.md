# Issue #15：1.8.0 RC 与正式发布验收记录

记录日期：2026-12-30。分支 `issue/15-release`，本票起始提交（也是本票审查基准）`61463564bbd648846e1a16d4eb75d9bb811389c3`。前一实现者因 Kimi 订阅中断后，由接替实现者（OpenCode Go 的 Kimi K3.2 Flash，`opencode-go/kimi-k3.2-flash`）在不 reset、不 clean、不丢弃任何已有未提交/未跟踪发布文件的前提下逐一检查并继续。本票只做本地提交（发布工程、中文文档、证据汇总与离线证据测试）；没有推送、合并、打标签、创建 PR、创建 Release 或关闭 Issue。

**当前不是正式 1.8.0 验收通过结论。** #17、#18 是 #15 的原生打开阻塞；真实 Windows 10/11 x64 验收未运行；本票最终提交的 Actions 未运行；发布前 `upstream/main` 检查由主代理执行。本文件把这些状态与既有 Windows Server 2025 开发证据严格分开。

## 验收项状态

| # | Issue #15 验收项 | 当前真实状态 |
| --- | --- | --- |
| 1 | 所有阻塞完成，目标提交相关 Actions 全部成功 | **阻塞。** #17「GUI 配置与恢复回归」和 #18「运行、证据与升级边界」均 OPEN；本票最终提交的云端检查未运行。不得沿用旧树成功状态替代目标提交。 |
| 2 | 完整中文文档 | **完成。** `docs/release/USER-GUIDE.zh-CN.md` 覆盖安装、便携、来源限制、AI 外发、通知证据、凭据、备份恢复、升级、卸载和故障排查；README 已链接。 |
| 3 | RC 包含 ZIP、安装器、SHA-256、更新说明、MIT、SmartScreen | **发布流程和公开核验命令完成；真实 RC 未构建/发布。** `release.py finalize` 只在两个包分别通过后生成完整目录；RC 标签触发的工作流负责真实 Windows 构建。 |
| 4 | Windows 10/11 x64 与 100%/150% 核心验收 | **阻塞。** 现有两档真实结果全部来自 Microsoft Windows Server 2025，不能冒充 Windows 10/11。需要在可用 Windows 10/11 x64 环境补验并保存实际 OS、DPI、JSON/PNG。 |
| 5 | 通知声明与证据一致，未验证/模拟禁用或标明 | **完成且保持保守。** 已验证渠道无；邮件、PushPlus、阿里云短信、阿里云语音未验证；腾讯云短信、企业微信禁用。本票未访问真实第三方账号。 |
| 6 | 发布前检查 upstream/main，小步合并并完整验证 | **已执行只读预检，当前无待合并上游更新；正式打标签前仍须在最终候选提交上复核。** 2026-12-30 通过 `git ls-remote upstream refs/heads/main` 与 GitHub API `repos/zhiqianzheng/BidMonitor-AI/commits/main` 双重核对：`upstream/main` 为 `23a8df9e49b09906ead35d4dfdf31853913b3108`（committer date `2026-12-07T13:43:43Z`），已是 `6146356` 的祖先，`23a8df9..HEAD` 领先 118 个提交，待合并上游更新为 0。未执行 fetch/merge/push；打标签前的复核义务与结果一并记录，上游变化不得自动发布。 |
| 7 | 开发、RC、正式可区分，产物版本一致 | **实现和确定性黑盒通过。** 开发 `1.8.0-dev` 无发布标签；RC `v1.8.0-rc.N → 1.8.0-rc.N`（GitHub prerelease，`formal_release=false`）；正式 `v1.8.0 → 1.8.0`（GitHub latest，`formal_release=true`）。`--base-version` 默认在调用时从 `version.py VERSION` 派生；真实 RC/正式包仍需标签 run。 |
| 8 | 提交/推送/标签/PR/Release 授权边界，新缺陷另立票 | **遵守。** 本票只做本地提交，不推送、不合并、不打标签、不建 PR、不建 Release、不关闭 Issue；后续推送/PR/发布动作须由主代理取得用户明确确认后执行。阻塞缺陷已由主代理另立 #17/#18，本票未扩产品。 |

## 发布工程交付

### 公开行为

- `release_identity.py` 只接受当前 `VERSION=1.8.0` 对应的 `v1.8.0` 或 `v1.8.0-rc.N`（N 为正整数），拒绝开发标签、其他版本和 RC.0。
- `build_portable.py`、`portable_package.py` 与 `installer_package.py` 接受 `--release-tag`（安装器要求与 onedir 一致）。三者的 `--base-version` 默认都在调用时动态读取 `version.py VERSION`（不是 import 时固化的常量快照），也不硬编码 `1.8.0`。
- `build_portable.py` 在启动 PyInstaller 之前预检 `--commit`、基础版本格式和 `--release-tag` 合法性及与基础版本的一致性；非法输入直接返回退出码 1，不进入 PyInstaller 构建。
- `release_identity.identity_for_tag` 每次调用动态读取 `version.py VERSION`：只接受当前基础版本的 `v<VERSION>` 或 `v<VERSION>-rc.N`（N 为正整数），拒绝 RC.0、开发标签和其他版本标签。
- 便携 ZIP 的文件名、`BUILD-INFO.json`、逐项 manifest、标签、完整提交、通道、RC 序号和 `formal_release` 交叉核验。只有 stable 的 `formal_release=true`；开发及 RC 都不是正式版。
- `installer_package.py` 对真实 Inno 安装器执行相同契约；开发安装器不得绑定发布标签，RC/正式安装器必须与 onedir 标签完全一致。三者共享 `release_identity.validate_release_tag_for_build` 做标签与 `BuildVersion` 的一致性校验，公开 `verify` 对 `release_tag`/`formal_release`/`release_channel` 篡改有专门拒绝测试。
- `release.py finalize` 先验证两个包，再生成最小完整发布目录：ZIP、EXE、各自 `.sha256`/`.manifest.json`、中文手册、更新说明、SmartScreen 说明、MIT、汇总 `RELEASE-MANIFEST.json` 和 `SHA256SUMS.txt`。
- `release.py verify` 拒绝错标签/提交、缺失或额外资产、路径越界、符号链接、包内容漂移、文档篡改、清单不一致和汇总哈希遗漏。普通用户核验不需要真实第三方服务。

### GitHub Actions 门禁

`.github/workflows/desktop-windows-release.yml`：

1. 只由 `v1.8.0-rc.*` 和 `v1.8.0` 标签 push 触发；没有分支、PR 或手动发布触发器。
2. Windows build 记录 `Win32_OperatingSystem`、架构和实际 runner image，明确禁止从 `windows-latest` 推断 Windows 10/11。
3. 运行完整桌面测试，真实构建标签对应的 PyInstaller onedir ZIP 和 Inno 安装器。
4. 构建受控真实 `1.7.9-dev` 旧安装器，只用于跨版本验收，不上传为 Release 资产。
5. 必须通过打包 exe 的受控采集/GUI 重启、原生安装/升级/失败恢复/卸载、跨版本和一次性非管理员用户黑盒。
6. 汇总并再次验证发布目录及所有 SHA-256；上传完整 delivery 与单独验收证据。
7. 调用现有 `desktop-windows-ui.yml` 的可复用 `workflow_call`，真实 100%/150% UI 是 Release 的必要依赖。已修复 `desktop-windows-ui.yml`：`inputs.scale`（`100`/`150`/`both`）和 `inputs.write_dpi_registry` 对 `workflow_call` 调用真实生效，不再只看 `github.event_name == 'workflow_dispatch'`；push/PR 默认仍为 `[100, 150]` 和允许写 DPI 注册表。
8. Ubuntu publish job 仅在 build 与 UI 成功后运行，下载同一 run artifact，按精确标签和 SHA 再次复核，然后才 `gh release create --verify-tag`。RC 添加 `--prerelease`，正式版添加 `--latest`。Windows 构建步骤显式声明 `shell: pwsh`。
9. 其他桌面工作流没有 `gh release create`；普通 push 仍只上传开发 artifacts。`issue/15-release` 已加入既有 portable/installer 检查分支。
10. **标签工作流的 OS 边界**：该工作流的 Windows build 与复用 UI 都跑在 `windows-latest`（当前为 Windows Server 2025）上。标签 run 全绿并自动创建 Release 只证明标签提交在 Server 2025 门禁通过，**不能替代**真实 Windows 10/11 x64 验收；Windows 10/11 证据必须在打标签前具备并写入验收记录。RC 使用 `--prerelease`，不进入应用更新检查查询的 GitHub `/releases/latest`。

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
   - `USER-GUIDE.zh-CN.md`（中文安装/使用/生命周期手册）、`RELEASE-NOTES.md`（更新说明与边界）、`SMARTSCREEN.md`（未签名与哈希核验指引）、`LICENSE.txt`（MIT 许可证）：属于 #15 验收标准和用户故事 58/66 明确要求的用户阅读与法律文件，共 **24,423 字节**（约 23.85 KiB），不安装进程序目录。
   - `RELEASE-MANIFEST.json`（汇总标签、提交、通道、`prerelease`/`formal_release` 和 11 项资产的大小/SHA-256）与 `SHA256SUMS.txt`（除自身外其余 11 个文件的哈希清单）：供发布前后机器与人工交叉核验。
   - 明确排除：跨版本验收用的 `1.7.9-dev` 旧安装器（只放临时目录，不进 `dist/release`）、所有验收证据 JSON/PNG/日志、`.artifacts/`、测试与缓存。合成夹具干跑（非真实 Windows 包，仅验证 12 文件布局与公开命令）目录总体积为 RC 33,163 字节、正式 33,014 字节；真实 Release 总体积 = 真实两包及其清单大小 + 上述清单/哈希文件大小，由标签 run 实测产生。

这只是可执行发布门禁，不表示它在当前未推送提交上已经运行成功。

## 最新既有云端证据：仅开发基线

主代理发布前云端提交为 `8f21a834211a62ed5a778b08e4d1afdc81b2ecdf`，tree `e2e401e61e92591818559b20c53d62336db6559e`。其 tree 与本票起始提交 `6146356` 相同，但提交不同。以下结果可以证明该开发基线，不可转移为本票新提交、RC 或正式版通过。

汇总元数据、artifact zip 摘要、job 日志哈希、每个入库文件的 zip 内来源路径和入库文件 SHA-256 见 `evidence/issue-15-actions-8f21.json`（`schema_version: 2`）。

| 范围 | 精确 Run / Job / Artifact | 实际结果与范围 |
| --- | --- | --- |
| Windows UI | Run [52673170748](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52673170748)（`push`，`head_sha=8f21a834`）；100% job `163009092406` / artifact `18209460404`，150% job `163009092781` / artifact `18207639295` | **Run success。** 两档 `status=passed`，各 24 个操作和 24 张 PNG（24 个截图哈希与 artifact 内 PNG 逐一核对一致）；100% 实测 96 DPI，150% 实测 144 DPI（DisplayConfig `verified=true`），JSON 内嵌版本提交均为 `8f21a834211a62ed5a778b08e4d1afdc81b2ecdf`；AI 三态、理由、纠正、重试、更新、来源和历史均执行。 |
| 托盘/关闭/自启动 | 同一 UI run（`52673170748`）的 lifecycle 证据 | 两档 `status=passed`；真实 `pystray` `SystemTray` 后端（`real_backend=true`）可用分支和 HKCU `Run\BidMonitor` 读回/清理（`autostart_final_absent=true`）通过；托盘菜单通过 `SystemTray.show()/quit()` 公共回调而非模拟鼠标点击 OS 托盘；托盘消失/不可用分支明确记录 `deterministic runtime loss only` / `deterministic failure only` Adapter。 |
| 便携包 | Run [52673170758](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52673170758)；job `163009092068`；包 artifact `18208304341`，controlled 证据 artifact `18207539468` | **Run success。** 真实打包 exe、托盘依赖、受控来源、入库、初启/重启 GUI（窗口标题核对含 `8f21a834`）和历史保留通过，内嵌提交 `8f21a834`。本 run `live_public_source=not_requested`，不能冒充本次实时公开来源。 |
| 原生安装器 | Run [52673170797](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52673170797)；job `163009092408`；包 artifact `18208477328`，证据 artifact `18208403624` | **Run success，`full_issue_14_acceptance=passed`。** 真实 ISCC/Inno 与应用；fresh/data、同版本覆盖、失败恢复、默认卸载保留、重装、错误短语拒绝、明确删除、跨版本和标准用户 10 个场景全部 `passed`，内嵌提交 `8f21a834`。 |
| 跨版本 | 上述 native 证据的 `cross_version_upgrade` | 真实 `1.7.9-dev → 1.8.0-dev`，旧/新 exe `--build-info` 证明版本变化；自动备份创建且验证有效（`backup_created=true`、`backup_verified=true`），历史保留，卸载清理 `status=settled`。不是同版本覆盖替代。 |
| 一次性标准用户 | 上述 native 证据及 `standard-user.json` | `native_result.is_administrator=false`、安装/`--data-paths`/`--build-info` 退出码均为 0、当前用户 HKCU 注册（`current_user_registry=true`）、实际 `LOCALAPPDATA` 路径精确一致；`password_recorded=false`，`user_deleted=true`、`owned_data_removed=true`。 |
| Windows 凭据 | UI run `52673170748` 的 credentials artifact `18209100818` | 唯一 CI 命名空间的 `write`/`read_back`/`delete`/`missing_after_delete` 全为 `true`；`secret_recorded=false`、`target_name_recorded=false`，独立 `cleanup_only` 退出 `passed`。 |
| Workbench | Run [52673170760](https://github.com/wangyongjing0128/BidMonitor-AI/actions/runs/52673170760) | **Run success**，job 日志 Set up 段为 `ubuntu-24.04`；只证明工作台自身，不替代桌面验收。 |

PR #16 对 `8f21a834` 另有 PR 事件触发的 run `52673181404` 等 portable、installer、UI 100%/150% 和 Workbench 成功检查；PR 事件 checkout 的是合并提交 `0d62681dbdc020aededc0ba9a72d60ef2d952250`（tree 同为 `e2e401e...`），与 push run `52673170748` 是不同的运行实例，不能混写 ID。历史失败、修复和各票边界仍保留在 `issue-2.md` 至 `issue-14.md`，没有改写为当时通过。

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
- 真实验证需要明确同意、合法配置和授权目标；配置/目标变更、失败或恢复不匹配证据均需失效处理。#18 的恢复证据失效问题仍是打开阻塞，不在本票伪称修复。

## 本票验证与未运行边界

- TDD 原始 red/green 日志位于本地 `.artifacts/issue15/tdd/`（被 `.git/info/exclude` 排除，不进入提交或发布包；前一实现者日志全部保留未删）。公开测试覆盖标签、版本源动态派生、PyInstaller 前预检、包身份、RC/正式安装器、完整发布目录、中文文档、工作流门禁与入库证据索引一致性。
- 接替者先红后绿：新增测试先跑出 `resume-red.log`（7 failures + 1 error，证明 import 时版本快照、`workflow_call` 忽略输入、缺显式 `pwsh` 等真实失败）与 `evidence-index-red.log`（旧证据索引哈希与修正后来源文件不一致而失败），实现后转绿（`resume-green.log`、`evidence-index-green.log`）。前一实现者桌面全套在其环境下曾为 285 tests OK；接替者修改后最终桌面全套（`xvfb-run -a /root/workspace/BidMonitor-AI/.worktrees/issue-17/.venv/bin/python -W error::ResourceWarning -m unittest discover -s apps/desktop/tests -v`）实测为 **293 tests，OK**（提交前最后一次完整运行 **295 tests，OK（35.552s）**；本地日志 `.artifacts/issue15/final-desktop-resume4.log` 不提交，命令与测试代码全部在提交内可复现。Linux Xvfb 桌面测试只证明确定性业务/夹具行为，不是 Windows 原生验收）。
- 根目录工作台套件（`.artifacts/issue15/root-venv/bin/python -m unittest discover -s tests -q`）由接替者两次实测通过：**215 tests，OK（194.456s）** 与 **215 tests，OK（184.825s）**；只有既有 StarletteDeprecationWarning。根目录 `tests/` 不引用 `apps.desktop.packaging` 或桌面 workflow。前一实现者曾因系统环境缺依赖出现导入错误未计为通过，该边界继续如实保留。
- 官方 actionlint **1.7.7**：发行 tar.gz 的 SHA-256（`023070a287cd8cccd71515fedc843f1985bf96c436b7effaecce67290e7e0757`）经本地保存的官方 `checksums.txt`（其 SHA-256 `ac22e6577b8d133c7cd779682e65712ef722e719a297633699a4da05e9f351e0` 与既有校验文件一致）核对匹配，二进制 SHA-256 为 `9f7dedb4e23f89f2922073d1a6720405b7b520d4f5832ebb96f0d55a2958886c`。用它检查仓库全部 **5 个** workflow 文件（含新增 `desktop-windows-release.yml` 和修改后的 `desktop-windows-ui.yml`），**退出码 0、无诊断**（`.artifacts/issue15/actionlint-resume.log` 为空）。
- 入库证据复核：12 个文件 SHA-256 与索引一致，且全部与 API `digest` 匹配的 artifact zip 成员字节一致；4 个 Windows job 原始日志均确认 `Windows Server 2025`。
- 本地合成 onedir/ISCC 夹具只测试公开命令，不冒充真实 Windows exe、Inno 编译或安装验收；真实原生证据只来自上述 Actions。
- 当前执行环境经核对为 **Ubuntu 24.04.5 LTS / x86_64 / Python 3.12.3**；`which pwsh`、`which ISCC` 均无结果，本环境没有真实 Windows、pwsh、ISCC，也没有购买证书或访问任何真实第三方通知/AI 付费账号。
- 本票最终提交的 GitHub Actions：**未运行（未推送）**。本票新提交的所有 `.py` 测试只在本地 Linux/Xvfb 跑过，尚未在 Windows runner 执行。
- 真实 RC/正式 ZIP、安装器、哈希：**尚未生成**。`SHA256SUMS.txt` 由标签 run 对真实资产生成，不能预填旧开发哈希。
- GitHub Release 与 `v1.8.0*` 标签：**未创建**。
- Windows 10/11 x64：**未运行，正式验收阻塞**。
- #17/#18：**OPEN（2026-12-30 经 `gh issue list` 核实），发布阻塞**；#1 亦 OPEN。用户故事 66 的 MIT 许可证文件（根目录 `LICENSE` 与打包 `LICENSE.txt` 一致，保留 `Copyright (c) 2025 BidMonitor 开源项目`）已备齐，上游仓库树中无既有根 `LICENSE` 文件。
- `upstream/main`：**已于 2026-12-30 只读预检**（`23a8df9` 已是 HEAD 祖先，待合并上游提交 0）；打标签前仍须在最终候选提交上再次检查。

## 主代理后续发布命令建议（条件满足前不要执行）

1. 先完成并集成 #17、#18（当前均 OPEN），把 `issue/15-release` 合入集成线后，在最终候选提交上重新检查 `upstream/main`（如有新提交，小步合并且完整重跑桌面验证）；推送集成提交后确认精确提交的 portable、installer、UI 100%/150%、Workbench 及本票涉及的其他相关 Actions 全部 `completed/success`，未运行/排队/失败项如实标注。按项目规则，推送/PR/打标签/Release/关闭 Issue 均须先取得用户明确确认。
2. 在真实 Windows 10/11 x64 分别设置 100% 和 150%，记录 `Get-CimInstance Win32_OperatingSystem` 的 Caption/Version/OSArchitecture（确认 Caption 是 Windows 10 或 Windows 11 而非 Server）及 runner 镜像/实机信息，并复播核心 GUI、便携包与安装/升级/卸载流程；人工读取 PNG，不能只记录脚本绿色。在具备真实 Windows 10/11 证据前，不得勾选 #15 第 4 项，也不得把标签工作流的 Server 2025 绿色当作替代。
3. 复核 `RELEASE-NOTES.md` 与验收记录反映新精确提交，取得用户对推送 RC 标签的明确确认后再创建 RC 标签。以下命令仅为获用户确认后的主代理示例（本票未执行）：

```powershell
$commit = "<已完成上述验收的完整提交>"
git tag -a v1.8.0-rc.1 $commit -m "BidMonitor Desktop 1.8.0 RC1"
git push origin v1.8.0-rc.1
gh run list --repo wangyongjing0128/BidMonitor-AI --branch v1.8.0-rc.1
# 找到 Desktop Windows confirmed tag release 的精确 run 后：
gh run watch <run-id> --repo wangyongjing0128/BidMonitor-AI --exit-status
gh release view v1.8.0-rc.1 --repo wangyongjing0128/BidMonitor-AI
```

4. RC 工作流内的 `ui` job 跑在 `windows-latest`（当前 Server 2025），因此 RC Release 生成后仍必须在可用 **真实 Windows 10/11 x64** 环境对 RC 产物核验并留下证据。只有全部正式验收（含 Windows 10/11 x64 100%/150%、#17/#18 关闭、精确提交云端检查全绿、最终提交 `upstream/main` 复核、必要证据更新后的完整验证、两轴独立审查无未解决阻断项、用户明确确认）满足后，才可对精确提交创建并推送 `v1.8.0`，随后同样 `gh run watch` 精确 run 并用 `release.py verify` / `SHA256SUMS.txt` 核验 Release 资产；不能用重复推送普通分支代替标签，也不能重打已有标签绕过审计。
