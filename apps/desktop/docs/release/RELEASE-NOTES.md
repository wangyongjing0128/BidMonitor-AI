# BidMonitor 桌面版 1.8.0 更新说明

## 通道与下载身份

| 通道 | 界面/产物版本 | 发布标签 | 用途 |
| --- | --- | --- | --- |
| 开发构建 | `1.8.0-dev`，另含完整提交 | 无发布标签 | 日常 Actions artifacts，不是 RC 或正式 Release |
| Release Candidate | `1.8.0-rc.N` | 例如 `v1.8.0-rc.1` | 候选验收，GitHub 标记 prerelease，不代表正式版 |
| 正式版 | `1.8.0` | `v1.8.0` | 只有全部发布门禁和所需人工验收完成后使用 |

ZIP、安装器、`BUILD-INFO.json`、逐项清单、汇总 `RELEASE-MANIFEST.json` 和发布标签由同一构建身份交叉核验。每次发布的精确文件哈希只以该 Release 的 `SHA256SUMS.txt` 和旁置 `.sha256` 为准，不在通用说明中预填其他构建的哈希。

## 本版能力

- 提供 Windows x64 PyInstaller `onedir` 便携 ZIP 和 Inno Setup 每用户安装器，无需预装 Python。
- GUI 与 CLI 通过同一桌面 Module 完成来源登记、单次/持续采集、停止、历史查询和 CSV 导出。
- 安装版把普通配置、数据库和日志放在 `%LOCALAPPDATA%\BidMonitor\Desktop`；便携版默认放在 `runtime\desktop\`；显式数据目录继续优先。
- 区分已登记来源与已验证来源，展示失败和部分采集；普通采集不依赖 Chrome，动态采集使用用户自己的系统 Chrome。
- AI 默认关闭，显式端点、完整外发披露和可编辑筛选标准；保留 AI 相关公告、已筛除公告和待复核公告，支持纠正和有界复核。
- 新秘密进入当前用户 Windows 凭据管理器；旧明文迁移需备份与同意，失败不静默回退明文。
- 提供无秘密普通配置与 SQLite 一致性备份、验证恢复、诊断遮蔽和限定目录的彻底删除。
- 通知账本区分失败、已提交和已送达；失败可重试，已提交/已送达不重复，SMTP 拒收记为失败。
- 手动检查发布方 Fork 的更新；安装器下载校验与运行分别确认；升级前自动备份，卸载默认保留数据。
- 支持真实托盘握手、关闭选择及当前用户自启动读回；空闲关闭直接退出，托盘不可用不伪装后台。

## 发布资产

- 一个真实便携 ZIP 及 `.zip.sha256`、`.zip.manifest.json`；
- 一个真实每用户安装器 EXE 及 `.exe.sha256`、`.exe.manifest.json`；
- `SHA256SUMS.txt` 与汇总 `RELEASE-MANIFEST.json`；
- `USER-GUIDE.zh-CN.md`、`SMARTSCREEN.md`、`LICENSE.txt` 和本更新说明。

`RELEASE-MANIFEST.json` 的 `assets` 固定包含 **10 项资产**（两个包本身、各自 `.sha256` 与 `.manifest.json` 共 6 项，加上 4 份文档/许可证），`SHA256SUMS.txt` 则覆盖除自身外的全部 **11 个文件**（上述 10 项资产加 `RELEASE-MANIFEST.json`）。

最小部署边界：便携 ZIP 与安装后的程序目录只含运行所需 `BidMonitorDesktop.exe`、`_internal\` 运行依赖、`BUILD-INFO.json` 版本身份和 `LICENSE.txt`（安装版另有安装标记 `.bidmonitor-installed`），**不包含** `.git`、CI 配置、源码仓库、测试、设计/验收文档、证据截图、用户数据库、日志、私人配置、凭据或开发缓存。Release 资产层面的中文用户手册、更新说明、SmartScreen/哈希核验说明、MIT 许可证、`RELEASE-MANIFEST.json` 与各 SHA-256 是本票和用户故事明确要求的法律/核验交付物，与程序运行目录分离，不会安装进程序运行目录。

## 验证结论与边界

- 已有集成线开发构建（属不含本票最终发布工程与最终合并目标提交的历史集成/开发提交）在 GitHub Actions 的便携构建/受控启动与重启、100%（96 DPI）和 150%（144 DPI）GUI、托盘/HKCU、自启动、隔离 Windows 凭据、真实 Inno 安装/升级/失败恢复/卸载、真实 1.7.9-dev → 1.8.0-dev 跨版本及一次性非管理员用户场景中成功。精确 run 和证据边界见 Issue #15 验收记录；本票最终候选提交仍须在精确提交 SHA 上重新取得全部相关检查成功。
- 这些 `windows-latest` 证据的真实操作系统是 **Microsoft Windows Server 2025**，**不是 Windows 10/11**。只有验收记录明确列出真实 Windows 10/11 x64 结果时，才能将该环境标为完成；服务器、Linux/Xvfb 或本地编译器夹具均不得替代。
- 标签发布工作流（`desktop-windows-release.yml`）中的 Windows 构建门禁和可复用 UI 门禁同样运行在 `windows-latest`（当前为 Windows Server 2025）。标签 run 全绿并自动创建 GitHub Release **不能替代**发布前在真实 Windows 10/11 x64 上完成的 100%/150% 核心验收；真实 Windows 10/11 证据必须在推送对应发布标签前具备并写入验收记录。
- 公开来源正结果只覆盖当时澳门财政局一个公开列表页、50 个链接和「开标」关键词 16 条入库/重启查询；未验证详情/PDF，不承诺持续可用或完整覆盖。
- 当前**已验证渠道为无**：邮件、PushPlus、阿里云短信、阿里云语音未验证；腾讯云短信和企业微信禁用。没有访问真实第三方账号，也未购买证书。
- RC 标签 `v1.8.0-rc.N` 创建的 GitHub Release 带 `--prerelease`，不会成为应用「检查更新」查询的 GitHub `/releases/latest`；希望试用 RC 的用户需在发布方 Fork 的 Releases 页面主动选择并核验哈希。正式 `v1.8.0` 发布为 latest 后，运行 `1.8.0-rc.N` 的用户主动检查更新可按 SemVer 看到正式版可用（`1.8.0` 高于 `1.8.0-rc.N`）。
- RC/正式产物仍需在其精确标签提交上重新构建、验收和核验；旧开发 run 不得冒充 RC 或正式 1.8.0 结果。标签发布工作流会在标签提交上对同一个便携 exe 强制执行一次受控公开来源实时采集（`--mode live`，默认列表页 `https://www.dsf.gov.mo/zh-hans/about/tenderInfo`、关键词「开标」）并归档 `live-public-source.json`；实时来源失败会直接使标签 run 失败并阻止 Release 创建，不会被改写成通过。公开来源实时结果只代表当时列表请求范围，不扩展为全网覆盖承诺。
- 构建依赖安装与既有桌面 portable/installer 工作流一致（`requirements.txt` 的版本区间约束 + 固定 `pyinstaller==6.16.0`），未对传递依赖做全量哈希锁定；因此不承诺跨日期重复构建得到逐字节相同的安装包。每次发布的精确字节一致性以该 Release 的 `SHA256SUMS.txt`、旁置 `.sha256` 和 `RELEASE-MANIFEST.json` 交叉核验为准。

## 安装、升级与卸载

新用户先阅读 `USER-GUIDE.zh-CN.md` 和 `SMARTSCREEN.md`，校验哈希后再运行。安装器为当前用户安装，不要求管理员权限。

从旧版升级前请另行创建备份。安装器会在程序文件替换前自动创建并验证普通配置和数据库备份（仅有普通配置或仅有数据库时按实际存在的成员备份，恢复只替换备份内成员、不清空未包含成员；手工「创建并验证备份」仍为完整配置与数据库契约）；失败时停止，冲突数据不自动合并。恢复后需重启并重新授权秘密（普通备份不包含 Windows 凭据），且旧渠道验证证据在成功恢复时同步失效，需按恢复后的配置重新验证。

默认卸载保留配置、数据库、日志和备份。只有独立明确确认 `彻底删除桌面数据` 才删除选定桌面数据目录，其他应用上下文不受影响。

## 许可证与签名

继续采用 MIT License，保留 `Copyright (c) 2025 BidMonitor 开源项目`。本发布流程未购买商业代码签名证书，也不使用要求用户信任的自签名证书替代。Windows SmartScreen 可能显示未知发布者；必须按 `SMARTSCREEN.md` 和 `SHA256SUMS.txt` 核验，不得以关闭安全功能代替验证。
