# BidMonitor AI · 应用与代码导航

`main` 中按应用维护代码。**找桌面版进入 `apps/desktop/`；找团队工作台进入 `apps/workbench/`。** 原始归档通过 Git 标签保留，不以版本号目录重复堆放源码。

| 应用 | 状态 | 唯一业务代码位置 | 启动命令 |
| --- | --- | --- | --- |
| 原版桌面修复版 1.7.6 | 维护中 | [`apps/desktop/bidmonitor_desktop`](apps/desktop/bidmonitor_desktop) | `python run_original.py` |
| 团队工作台企业独立部署版 | 维护中 | [`apps/workbench/bidmonitor_workbench`](apps/workbench/bidmonitor_workbench) | `python run_workbench.py` |
| 历史 Web 后台 | 兼容保留 | [`apps/legacy_web/bidmonitor_legacy_web`](apps/legacy_web/bidmonitor_legacy_web) | 旧入口 `server/app.py`，默认 8080 |
| 未经维护的原始 1.7 | 只读归档 | [`v1.7-original`](https://github.com/zhiqianzheng/BidMonitor-AI/tree/v1.7-original) 标签 | 单独克隆归档标签运行 |

## 企业交付候选版 2.3.1

管理员、成员和只读账号共用服务器公告库。新账号首次登录即可按相同条件检索历史公告，采集服务新入库的公告也会出现在检索结果中。未解锁时，标题显示采购标的和公告类型；单位、具体项目名称和原文链接在该账号解锁对应公告后可见。管理员在“数据与成员”核实收款并批准后，该账号即可打开这条公告的原文。

登录后可在标讯搜索中设置关键词、排除词、地区和发布日期，再将条件保存为个人订阅。「仅看新增」按公告进入共享库的先后筛选，包括刚补采的历史公告。选择「近 7 天」等日期条件时，范围按北京时间每天滚动。「我的收藏」保存当前账号关注的公告，查看原文沿用该账号的逐条解锁权限。

标讯搜索把同一地区、同一公告类型、同一北京发布日期且原始标题完全相同的记录折叠显示。可以展开查看各次发布；采购意向同名时可能包含不同标的或预算。无日期的记录独立展示。列表翻页与展开沿用本次检索的入库位置，重新搜索可看到新收录的公告。详情、收藏和原文权限继续按条处理。采集器依据已核验的链接别名识别同一原文，例如北京医院公告的动态时间参数。

管理员在「数据与成员 → 智能预警」为每位联系人设置关注词、排除词、可选的 AI 复核标准和接收渠道。可用近期真实公告在本机预览关键词，也可选一条命中公告试跑已配置的 AI，查看判断和理由后再启用通知。邮件、企业微信、短信和语音电话的接入方法见[智能预警配置](docs/ALERTS.md)。

客户预览页从公告库实时读取公告标题和平台所在地。客户页面与团队管理后台使用独立入口。启动、原文访问权限和核款操作见[客户公告预览](docs/DELIVERY.md#客户公告预览)。

连续采集支持小范围重点栏目试点，按公告变化调整复查间隔。栏目配置、分页续采、延迟统计和官网抽检见[重点栏目试点](docs/DELIVERY.md#重点栏目试点)。

工作台已加入强制登录、管理员/成员/只读权限、操作审计、连续采集、全文检索及备份恢复工具。客户环境签收状态见[上线复核报告](docs/ACCEPTANCE.md)。首次使用需初始化管理员，不存在默认密码。企业单实例的安装、升级、监控和验收见 [交付与运维手册](docs/DELIVERY.md)；部署依赖见 `deploy/requirements.lock`。旧桌面应用的入口和私有数据目录保持独立。

## 目录说明

```text
apps/
  desktop/bidmonitor_desktop/
    gui.py                    桌面界面
    monitor_core.py           桌面监控调度与处理
    ai_api.py、ai_guard.py     模型发现、调用检测、AI筛选
    crawler/                  桌面来源适配
    storage/                  桌面SQLite数据存储
    notifier/                 邮件、短信、微信、语音
    paths.py                  桌面私有数据路径
    data_protection.py        桌面本机备份、恢复与删除实现
  workbench/bidmonitor_workbench/
    api.py                    工作台HTTP接口
    collectors/               全国与省级来源采集
    storage/                  项目、线索、分类、截止状态
    web/                      工作台页面与静态资源
    paths.py                  工作台私有数据路径
  legacy_web/bidmonitor_legacy_web/
    app.py                    历史Web接口
    core/                     历史后台所需的冻结实现
    web/                      历史页面
run.py、run_original.py        桌面兼容启动命令
run_workbench.py              工作台兼容启动命令
original_desktop/run.py        更早的桌面兼容命令
server/                       历史部署资料、依赖清单和薄兼容入口
runtime/                      新安装的配置、数据库、日志；运行时生成，不提交
```

原先混在根 `src/`、`server/` 里的业务实现已按归属迁入上述应用目录。`server/app.py` 和 `server/workbench_app.py` 仅保留兼容导出，修改功能时应进入实际应用包。`original_desktop/` 不再保存另一套桌面业务源码。

本轮只整理应用边界、导入、路径与入口，保留各版业务行为；没有强行合并两版的采集器。`legacy_web/core/` 是历史后台兼容实现，不能把它当作桌面维护版或工作台的修改入口。

## 安装

推荐带 Tkinter 的 Python 3.10 或更高版本。Windows PowerShell：

```powershell
git clone https://github.com/zhiqianzheng/BidMonitor-AI.git
cd BidMonitor-AI
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r server/requirements.txt
```

只运行桌面版时可只安装根目录依赖；浏览器模式另外需要 `selenium`、`webdriver-manager` 和本机 Google Chrome。部分省级公开接口的解析需要 `cryptography`：

```powershell
.\.venv\Scripts\python.exe -m pip install selenium webdriver-manager cryptography
```

依赖清单本轮保留原位置；`server/requirements.txt` 中的 Web 和浏览器依赖也供工作台使用。短信、语音等服务还需安装对应 SDK 并配置自己的账号。

## 启动与功能

桌面维护版：

```powershell
.\.venv\Scripts\python.exe run_original.py
# 旧命令 python run.py 和 python original_desktop/run.py 仍可使用
# 也可使用包入口：python -m apps.desktop.bidmonitor_desktop
```

桌面 CLI 与 GUI 共用同一个应用 Module。CLI 在全新目录默认使用 `config/config.yaml`，GUI 默认使用 `user_config.json`；一旦目录中已有配置，两个入口统一选择现有 JSON（优先）或 YAML，不会再分别备份/恢复不同文件。也可用 `--config` 显式指定配置：

```powershell
python -m apps.desktop.bidmonitor_desktop.main --add-source "公开来源名称" "https://example.com/notices"
python -m apps.desktop.bidmonitor_desktop.main --crawl-once
python -m apps.desktop.bidmonitor_desktop.main --history
```

支持自定义网站、普通/浏览器采集、AI模型列表与实际调用检测、历史结果查询和CSV导出、规则预览及通知重试。至少启用一个有效来源；填写 AI 信息本身不会配置采集来源。模型列表不保证每个模型都有调用权限，调用检测可能消耗接口额度。

### Windows 每用户安装、手动更新与卸载

完整发布资料：[中文用户手册](apps/desktop/docs/release/USER-GUIDE.zh-CN.md)（安装/便携/来源/AI/通知/凭据/备份/升级/卸载/故障排查）、[1.8.0 更新说明](apps/desktop/docs/release/RELEASE-NOTES.md)、[SmartScreen 与 SHA-256 说明](apps/desktop/docs/release/SMARTSCREEN.md)及 [MIT License](LICENSE)。

Windows 安装器使用 Inno Setup 和同一 PyInstaller `onedir` 运行文件，默认安装到当前用户 `%LOCALAPPDATA%\Programs\BidMonitor\Desktop`，不要求管理员权限。普通配置、数据库和默认日志始终使用 `%LOCALAPPDATA%\BidMonitor\Desktop`；显式 `BIDMONITOR_DESKTOP_HOME` 仍优先。安装包只含运行所需 onedir、安装标记、版本身份和 MIT 许可证，不含源码仓库、测试文档、开发缓存、用户数据或秘密配置。

从「检查更新」主动查询发布方 Fork 后，有合规安装器资产的 Release 会显示“下载并校验安装器”。用户先确认下载并选择目录，应用核对 Release 资产的大小和 SHA-256；随后还需独立点击“确认运行安装器”。启动前再次核验文件，安装器以正常交互方式运行，不静默安装。没有可校验资产时仍可确认后打开 Release 页面手动下载。

用户确认运行升级安装器后，旧应用在程序文件替换前自动执行 `--prepare-upgrade`：普通配置和 SQLite 数据库备份保存到 `%LOCALAPPDATA%\BidMonitor\Desktop\backups\upgrades\`，并重新验证配置、逐项 SHA-256 和数据库完整性。仅有普通配置或仅有数据库的安装也会按实际存在的成员生成并验证升级备份；恢复只替换备份包含的成员，未包含的现有配置或数据库不被清空。旧程序目录中的数据先完成同样的备份，再受控迁移到安装数据目录；旧目录不删除，冲突数据不自动合并。备份或迁移失败会中止升级并保留可恢复数据。故障后可从「数据管理 → 验证并恢复备份」选择该 ZIP，或使用真实安装版命令：

```powershell
& "$env:LOCALAPPDATA\Programs\BidMonitor\Desktop\BidMonitorDesktop.exe" `
  --restore-backup "<升级备份.zip>" --yes
```

恢复后重启应用并核对公告和普通设置；秘密不进入普通备份，旧目录迁移后需要重新授权秘密。成功恢复备份后旧的渠道验证证据同时失效，需按恢复后的配置重新验证，不会把其他配置或目标的证据展示为已验证。默认卸载只移除程序，保留配置、数据库、日志和备份。交互卸载需要另行选择并二次确认才会删除界面所示桌面数据目录；自动化场景必须独立提供精确参数 `/DELETEDATA=彻底删除桌面数据`。错误短语会中止，删除仍由桌面 Module 执行，不触及其他应用上下文。

每个安装器旁边提供 `.sha256` 和逐项 `.manifest.json`。当前允许不购买商业签名证书；Windows SmartScreen 可能因此显示未知发布者，应先核对发布方提供的 SHA-256，而不是信任自签名证书。构建器保留可选 `--sign-tool <Inno 已配置工具名>`，供未来使用合法签名凭据，默认不读取证书或秘密。

基础版本只由 `apps/desktop/bidmonitor_desktop/version.py` 的 `VERSION` 派生：日常开发构建为 `1.8.0-dev` 且没有发布标签；经确认的 `v1.8.0-rc.N` 标签由公开 `--release-tag` 输入派生 `1.8.0-rc.N`，`v1.8.0` 派生正式 `1.8.0`。窗口/关于、便携包、安装器、汇总清单和 Release 必须交叉核验这一身份，不能分别手改显示版本；普通分支 push 不创建 Release。
AI 启用后，关键词命中的公告按“AI 相关公告 / 已筛除公告 / 待复核公告”完整保存在本机。「历史结果」可按 AI 判定筛选，查看原始理由、复核轮次、下次复核时间及人工纠正理由，并导出相同信息。AI 相关公告进入正常结果和通知流程；已筛除公告默认不通知，可选中后纠正为相关，纠正仍遵循当前通知开关和既有逐目标账本，已提交/已送达不会重复发送。待复核不是不相关：自动复核最多三轮、相邻轮次间隔 60 秒，预算耗尽后停在本机等待用户显式重试；每次显式重试只执行一轮，页面提供“停止复核”。AI 未启用时历史标为“无 AI 判定”，不伪造三态，关键词展示和通知行为不变。

GUI 的纠正和重试与以下 CLI 一样，全部通过 `DesktopApplication`：

```powershell
python -m apps.desktop.bidmonitor_desktop.main --history --history-ai-state rejected
python -m apps.desktop.bidmonitor_desktop.main --correct-ai "https://example.com/notices/1"
python -m apps.desktop.bidmonitor_desktop.main --retry-ai
```

启动时发现旧 `ai_pending` 待复核旁表会请求迁移确认；也可在「数据管理 → 迁移 AI 三态记录」主动执行。迁移先备份并验证真实 SQLite，不调用 AI 或通知，不重复生成公告，也不改写 #10 的既有投递证据。过去已被旧版丢弃、从未入库的筛除公告无法恢复，迁移不会伪称找回。CLI 对应命令为 `--migrate-ai-review`，确认执行时另加 `--yes`。

新安装的邮件、短信、微信和语音全局通知开关默认全部关闭；旧配置中明确保存的启用状态原样保留。通知账本按公告、渠道和收件目标分别记录“失败”“已提交”“已送达”：发送函数返回或服务受理只表示已提交，只有带真实回执标识的结果才是已送达。失败目标会在后续检索中重试，已提交/已送达目标不重复发送，禁用渠道不创建请求。SMTP 明确拒收记为失败；尚未真实实现的腾讯云短信保持禁用，不会写入成功状态。历史页和 CSV 使用同一状态语义，“已提交”不代表收件人已经收到。
同时存在旧版 `email` 块和联系人配置时，明确启用的联系人邮件、短信、微信、语音也统一经过通知账本执行，不再被旧邮件兼容路径静默忽略；未明确启用的联系人渠道仍不发送。旧 `email` 块自身在未保存开关时保持旧版启用行为，联系人目标则需要对应的显式启用状态。

#### 桌面通知渠道验证与发布状态

本提交没有执行真实邮件、PushPlus、阿里云短信或阿里云语音验证；确定性 Adapter 和本地伪传输只证明代码契约，**不构成真实服务可用证据**。发布状态如实列出如下：

| 渠道 | 能力与证据范围 | 当前发布状态 |
| --- | --- | --- |
| 邮件 | 已有 SMTP 请求提交实现；未取得本次真实服务验证证据 | **未验证**，新安装默认禁用 |
| PushPlus | 已有请求提交实现；未取得本次真实服务验证证据 | **未验证**，新安装默认禁用 |
| 阿里云短信 | 已有 `SendSms` 请求提交实现；`BizId` 只记录是否取得该受理字段，不保存其值，也不是送达回执 | **未验证**，新安装默认禁用 |
| 阿里云语音 | 已有 `SingleCallByTts` 请求提交实现；`CallId` 只记录是否取得该受理字段，不保存其值，也不代表接听或送达 | **未验证**，新安装默认禁用 |
| 腾讯云短信 | 只有模拟占位，没有真实签名请求 | **禁用**；不进入自动通知，也不能发起验证 |
| 企业微信 | 未接入桌面自动通知流程 | **禁用**；不宣传为桌面可用渠道 |

因此，本提交的**已验证渠道为无，未验证渠道为邮件、PushPlus、阿里云短信、阿里云语音，禁用渠道为腾讯云短信、企业微信**。旧配置明确保存的启用状态仍保留，但界面会同时标明“未验证”，启用开关本身不是验证结论。缺少付费账号不妨碍其他核心能力发布。

真实渠道验证只在用户自己有权使用的完整配置、已获授权的测试目标及明确同意后执行。GUI 的邮件、短信、PushPlus 和语音测试按钮先展示费用/外发说明，拒绝后不创建请求；测试不会自动启用渠道。CLI 的邮件验证同样必须显式添加 `--yes`：

```powershell
# 只读查看每个渠道的能力、验证时间、脱敏证据、启用和发布状态
python -m apps.desktop.bidmonitor_desktop.main --notification-channels
# 未带 --yes 只返回确认要求，不连接 SMTP
python -m apps.desktop.bidmonitor_desktop.main --test-email
python -m apps.desktop.bidmonitor_desktop.main --test-email --yes
```

验证记录保存在当前桌面数据目录的 `notification-channel-evidence.json`，只含固定状态、时间和证据类型；不保存 AccessKey、授权码、Token、邮箱、手机号、收件目标散列，也不保存 `BizId`、`CallId` 或回执标识的值或其散列。失败及无效配置尝试会覆盖此前的“已验证”展示并回到未验证；经 Module 修改通知配置或收件目标也会作废旧证据，需要重新验证。服务受理始终只记为“已提交”，只有结构化真实送达回执才能记为“已送达”。普通备份不包含该证据文件，不能把其他实例的验证记录当作本实例证据。GUI 设置页和上述 CLI 均通过 `DesktopApplication` 读取同一状态，验证完成后设置页立即刷新，不另行拼接支持声明。

真实请求前会先检查数据写入闸门和证据持久化能力，预检失败不会调用渠道。若请求结束后证据保存失败，界面/CLI 会保留“已提交”等实际渠道结果，但返回失败操作结果和“未验证”，并提示不要直接重复可能收费的重试；不会把落盘故障改写成渠道失败或验证通过。

GUI 启动时发现旧布尔通知账本会请求确认，也可从「数据管理 → 迁移旧通知账本」主动执行。CLI 使用同一桌面 Module：

```powershell
# 未带 --yes 时只返回确认要求，不修改数据库
python -m apps.desktop.bidmonitor_desktop.main --migrate-notifications
python -m apps.desktop.bidmonitor_desktop.main --migrate-notifications --yes
```

迁移先创建并验证同目录 SQLite 备份，在副本上完成状态迁移和逐行比对后再替换正式库；历史 `success=1` 最多迁移为已提交。失败时保留备份并恢复原库，不会因旧记录缺少回执而生成已送达状态。

### 桌面本机备份、恢复与彻底删除

GUI 的「数据管理」菜单提供创建并验证备份、验证并恢复备份、导出诊断和彻底删除数据。CLI 使用同一桌面 Module：

```powershell
python -m apps.desktop.bidmonitor_desktop.main --backup "D:\SafeLocation\desktop.zip"
python -m apps.desktop.bidmonitor_desktop.main --verify-backup "D:\SafeLocation\desktop.zip"
python -m apps.desktop.bidmonitor_desktop.main --export-diagnostics "D:\SafeLocation\diagnostics.json"
# 恢复会替换当前普通配置和数据库，必须单独明确确认：
python -m apps.desktop.bidmonitor_desktop.main --restore-backup "D:\SafeLocation\desktop.zip" --yes
# 删除不复用恢复确认；以下完整短语才会执行：
python -m apps.desktop.bidmonitor_desktop.main --delete-all-data "彻底删除桌面数据"
```

备份 ZIP 固定包含无秘密普通配置、经 SQLite 一致性快照生成的数据库和逐项 SHA-256 清单。普通配置必须实际存在且非空，不能把缺失配置静默包装成有效备份。创建后会重新打开归档并验证 JSON、清单、哈希、SQLite 完整性和公告表。已存在的目标不会被直接覆盖。Windows 凭据管理器中的值、凭据引用及认证材料不进入备份或清单。GUI 恢复成功后会关闭仍持有旧内存配置的窗口，防止后续保存把恢复结果覆盖；请重新启动应用，确认公告和普通设置，再在 AI、邮箱及各通知设置中重新输入并保存秘密。CLI 恢复后同样应重启。复制备份不会复制或重绑定 Windows 凭据。当前旧凭据缺失或不可读时，仍允许恢复经过严格结构/秘密校验的备份；归档不会导入这些秘密。

恢复前先完整验证备份、暂存新文件并生成现有数据库的保护副本。替换或恢复后校验失败会回滚已尝试的配置和数据库；如果回滚本身失败，界面会明确报告并保留保护副本，不能继续写入。安装模式的旧目录/冲突写闸门仍然有效；旧样本可以先做只读备份，但带非空 WAL 时须先关闭旧程序并进入受控迁移，备份不会创建 sidecar。

彻底删除只作用于界面和 `--data-paths` 所示的当前桌面数据目录，必须独立输入完整确认短语；GUI 会先关闭指向该目录的常驻日志句柄、停止应用和托盘，再调用 Module，避免 Windows 文件占用。共享 `runtime`、程序目录、其他上下文及其上级目录会拒绝删除；其他桌面目录、工作台、历史 Web 和 Windows 凭据均不被操作。位于该目录内的备份也会删除，需保留时请先把备份放到目录外。诊断导出继续按凭据规则遮蔽秘密及认证材料；创建、验证、导出诊断和检查更新均不会自动清理历史公告。

团队工作台：

企业工作台建议按锁定依赖安装：`python -m pip install --require-hashes -r deploy/requirements.lock`。首次启动前初始化管理员（密码隐藏输入，无通用默认密码）：

```bash
python -m apps.workbench.bidmonitor_workbench.manage init-admin --username admin
```

```powershell
.\.venv\Scripts\python.exe run_workbench.py
# 可选：--no-browser --port 8766
# 包入口：python -m apps.workbench.bidmonitor_workbench
```

本机监听 <http://127.0.0.1:8765>；企业对外访问使用配置好的 HTTPS 网关。安全 Cookie 默认开启，纯本机 HTTP 调试可显式设置 `BIDMONITOR_COOKIE_SECURE=0`，该设置不应用于公网部署。支持标题搜索、公告类型多选、与已有条件同时满足的关键词二次筛选、负责人和销售线索跟进、来源状态及定时更新。工作台仅收录标题、原始 URL 和公告发布时间，保留来源及分类用于筛选；常规采集保留列表字段，详情会显示已入库的业务字段和正文。CSV 导出仅包含标题、原始 URL、公告发布时间三列。中标、成交及合同验收等结果类公告不再入库，已有结果记录保留但不显示在公告搜索中。遇到访问限制或安全验证时自动停用来源，可在来源页手动重新启用。服务进程停止后不会继续采集；默认入口是本机工作台，不等于已部署多人公网服务。

历史 Web 后台：旧 `server/start.sh`、`server/setup.sh` 和服务文件继续指向兼容入口，运行的是历史 8080 后台，**不会启动 8765 团队工作台**。`server/README.md` 和 `server/DEPLOY.md` 是这套历史服务的资料。新开发和新部署应先选择所需应用，不要混用历史后台说明。

## 工作台来源库与覆盖验证

连续采集会把已入库的公告和本轮来源进度保存在工作台的本地数据库。服务重启后会继续处理本轮未完成的来源。关机期间暂停采集，开机后由已启用的后台服务接续。详见[交付与运维手册的采集恢复说明](docs/DELIVERY.md#采集中断后的恢复)。

来源不按行业限制：包含全国、省市公共资源及政府采购、央企国企、市场化交易平台、代理机构、高校科研、医疗、金融、交通、能源、制造、农业、服务业等入口。跨行业目录保存在 `apps/workbench/bidmonitor_workbench/collectors/extra_sources.json`，每条保留网址出处。集团首页属于待识别入口，不能算已接通采购列表。辅助行业分类、网站数、频道数、实际入库数据、待适配及受限状态在“数据与成员”分别展示；同站跨行业会重复出现在行业统计中。

采集时会从公开导航中发现关联采购平台，保留发现页面、去重入库并接续验证；每轮最多扩展两层，后续定时更新继续推进。新增来源自动加入采集，优先核验新入口；反爬受限来源自动停用；同站多个频道重复限制访问时整体停用该站点，新发现的同站入口也会跳过。手动启用来源或单独重试会清除该站点的跳过记录。固定目录和动态发现均无法证明全国全部网站已经找全，不能将目录数量当作完整率。

通用网页采集器也会检查原始发布站导航中的采购栏目。栏目在本轮页数限额内实际读到至少两条标题和链接各异、带发布日期的招采公告后，系统会记录栏目网址和发现它的导航页，去重后纳入后续采集。

工作台排除千里马、采招网、比地、剑鱼、乙方宝、招标雷达等第三方标讯聚合网站及其子域名，按实际网址判断，不依赖来源名称。排除规则统一维护在 `apps/workbench/bidmonitor_workbench/source_policy.py`，同时用于目录、导入、关联发现、采集请求和公告搜索。历史聚合站记录保留在数据库中，但不出现在公告搜索、CSV 导出和公告总数中；已有线索和跟进记录不删除。政府、公共资源、高校、采购主体及实际交易平台继续按原配置采集。

也可通过页面上传 UTF-8 CSV 或粘贴 `名称,网址,地区,类别`，单批最多 10000 条；网址按主机、路径、查询参数及有意义的路由去重，导入后保存在工作台数据库，重启后继续使用。静态列表会识别栏目及下一页；动态接口未适配、日期不明或响应异常时明确报告，不作为成功采集。

维护目录和独立核验脚本（均只访问公开页面，不执行下载的 JavaScript）：

```bash
uv pip install --python .venv/bin/python -r scripts/requirements.txt
PYTHONPATH=. .venv/bin/python scripts/refresh_source_directory.py
.venv/bin/python scripts/discover_etrading_sources.py
PYTHONPATH=. .venv/bin/python scripts/verify_source_catalogue.py
```

核验结果保存在正常工作台的来源状态中，JSON 报告位于 `runtime/workbench/`。核验脚本直接写入本机工作台数据库，包含实际采集的公告；避免与页面采集同时执行。目录发现脚本的候选 JSON 仍需去重并入维护目录，不能将候选当作成功来源。支持公开网页的自定义端口，采集时仍拒绝本机或内网地址。

### 行业与来源联动

标讯搜索的“来源行业”和来源页的“采购主体行业”会同时约束来源选项、来源列表、搜索结果、导出和新发起的采集。搜索页和来源管理页的行业选择双向同步。切换行业会自动清除不匹配的原来源；选择“全部行业”恢复完整范围。来源页的采集按钮处理当前完整筛选结果，不局限于已展开的前 50 条。

来源行业以网站所属行业为准；例如能源网站发布的软件采购也属于能源网站范围。卡片上的“项目方向”仍是公告标题的辅助分类。人工录入项目按手动填写的行业归类保留。行业名与来源细分标签的映射统一维护在 `collectors/sectors.py`，前端和接口共用，不为单个行业另外编写筛选逻辑。

已经启动的后台任务保留原范围，页面显示其范围；界面筛选不会修改全库来源的启用状态或定时更新计划。新增关联网站可保存到全库，但行业限定任务只追采符合该行业的来源。没有匹配来源时返回明确的空范围，不会退回全网采集。

## 配置与数据库位置

程序使用明确路径，不再靠修改进程工作目录或 `sys.path` 来选择版本。路径选择不会自动移动、复制、覆盖或删除已有私人配置、数据库和日志。

| 应用 | 默认私有数据目录 | 兼容原有数据 | 显式覆盖 |
| --- | --- | --- | --- |
| 桌面版（便携/源码） | 程序目录下 `runtime/desktop/` | `original_desktop/` 下已有 JSON、YAML、数据库或日志时继续使用该目录 | `BIDMONITOR_DESKTOP_HOME` |
| 桌面版（安装模式） | 当前 Windows 用户 `%LOCALAPPDATA%\BidMonitor\Desktop` | 程序目录中的 `original_desktop/` 或上一版 `runtime/desktop/` 仅供只读识别，写入前需要受控迁移 | `BIDMONITOR_DESKTOP_HOME` |
| 工作台 | `runtime/workbench/` | 根目录已有 `data/bids.db` 时继续使用根目录数据 | `BIDMONITOR_WORKBENCH_HOME`；数据库路径可用 `BIDMONITOR_DB` |
| 历史 Web | `runtime/legacy_web/` | 已有根目录数据库或 `server/server_config.json` 时保留历史路径 | `BIDMONITOR_LEGACY_HOME`、`BIDMONITOR_LEGACY_DB` |

- 桌面 JSON 为所选目录的 `user_config.json`，YAML 为 `config/config.yaml`，数据库为 `data/bids.db`，默认 GUI 日志为 `output_log.txt`；不会读取工作台的父目录配置。
- 桌面没有安装标记时默认便携模式。程序目录中的 `.bidmonitor-installed` 标记表示安装模式；也可用 `BIDMONITOR_DESKTOP_MODE=portable` 或 `installed` 明确选择。安装器应在安装目录写入该标记，便携包不得包含它。
- `BIDMONITOR_DESKTOP_HOME` 优先于模式、安装标记和旧目录识别。启动程序前设置变量，不要在运行中切换路径。
- GUI 与 CLI 对同目录配置使用一致选择：已有 `user_config.json` 时共同使用 JSON，否则使用已有 `config/config.yaml`；两者都缺失时才保留 GUI JSON / CLI YAML 的各自初始默认。双文件并存因此明确由 JSON 优先，需要继续使用旧 YAML 时须显式 `--config`。秘密命名空间随实际选择的配置文件路径确定，切换格式可能需要重新授权。`--config` 或 Module 显式 `config_file` 始终优先。安装模式检测到程序目录中的旧配置或数据库时，可以读取配置和历史；旧目录只有 JSON 或 YAML 其中一种时，GUI 与 CLI 都会回退读取实际存在的那一份。保存、采集与清除历史会提示先进入受控迁移；默认日志仍写入 LOCALAPPDATA，配置日志若指向安装目录会被拒绝。若旧库带尚未检查点的非空 WAL，只读查询会在连接前停止并提示关闭旧程序和受控迁移，不会为读取而创建 SHM。若旧目录与已有安装数据并存，则显示冲突诊断、读取安装数据并暂停写入，绝不自动合并。只有升级准备的受控迁移成功后，`legacy-migration.json` 回执才将该旧目录标记为已迁移；普通并存状态不会被回执以外的文件静默解除。
- 非法 `BIDMONITOR_DESKTOP_MODE` 即使同时设置显式目录也会明确报错；GUI 对这类启动路径错误提供中文控制台信息，并在显示服务可用时弹出中文提示。
- GUI 启动日志显示实际数据目录。CLI 可执行 `python -m apps.desktop.bidmonitor_desktop.main --data-paths` 查看模式、配置、数据库、默认日志和迁移状态；该命令只读，不启动采集，也不能与采集、来源、邮件或历史动作组合。
- CLI 的相对 `logging.file` 同样相对实际桌面数据目录；工作台显式传入的数据库路径优先，其次是 `BIDMONITOR_DB`，再根据所选运行目录确定路径。
- 历史 Web 为兼容旧安装可能沿用根目录数据库；若与工作台并行使用，先为历史 Web 指定独立目录，避免两个服务写同一个旧库。迁移数据应另做备份与验证，本轮不会擅自迁移。
- `runtime/`、LOCALAPPDATA 私人数据、配置、数据库和日志不提交到 Git。转发源码或发布包时，也应排除这些数据和访问凭据。

桌面设置在开始检索、启动监控和保存网站配置等操作时写入本机；仅填写并测试 API 不等于已经保存全部设置。运行中修改规则或来源后，停止再启动才能应用新的本轮配置。

## 版本与维护方式

- `main` 是当前应用布局和日常开发基线，按应用目录修改，经独立功能分支和 PR 合入。
- `maintenance/original-v1.7` 保留旧布局的桌面维护线；不与 main 的新包布局自动同步，需要修补时明确目标，不能只修其中一份却宣称两边已更新。
- `v1.7-original` 和现有工作台标签保留历史状态。需要历史代码时按标签克隆，不在 main 中新增 `v1.7.6/`、`v2.0/` 等复制目录。
- 目录重组不会更新已安装程序或免安装包。Windows包需单独构建、排除私人数据并实际启动验证。

## 覆盖范围

来源已登记不等于当前采集成功，也不保证覆盖全部栏目、分页和历史数据。浏览器模式可读取动态内容，不能保证处理登录、验证码或会员限制；访问失败和部分采集会报告状态。字段提取以来源公开内容为基础，未知值不代表已核实，最终以原文为准。

采用 [MIT License](https://opensource.org/license/mit/)。报告问题时请注明应用名、版本/提交、入口和脱敏操作记录。
