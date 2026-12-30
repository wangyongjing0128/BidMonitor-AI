# SmartScreen、未签名程序与 SHA-256 核验

## 为什么可能出现警告

当前发布流程**未购买商业代码签名证书**，便携程序和安装器可能显示 Windows SmartScreen「未知发布者」或「Windows 已保护你的电脑」。这不等于文件一定安全或一定危险，也不应仅凭继续运行按钮作出判断。

项目不使用要求用户安装或信任的**自签名证书**替代商业签名。不要为了运行程序而关闭 SmartScreen、杀毒软件或其他安全功能。

## 下载后先核验

1. 确认下载来自发布方 Fork `wangyongjing0128/BidMonitor-AI` 的同一 Release，标签与版本一致。
2. 同时下载程序、其旁置 `.sha256`、`.manifest.json` 和 Release 的 `SHA256SUMS.txt`。
3. 在文件所在目录打开 PowerShell，计算实际 SHA-256：

```powershell
$path = ".\BidMonitorDesktop-Setup-1.8.0.<提交前12位>-windows-x64.exe"
(Get-FileHash -Algorithm SHA256 -LiteralPath $path).Hash.ToLowerInvariant()
```

便携 ZIP 使用同样的命令，只替换 `$path`。

4. 将输出的 64 位小写十六进制值与该文件 `.sha256` 中的哈希逐字比较，并确认 `.sha256` 内文件名与实际文件完全一致。也可让 PowerShell 读取汇总清单并逐项核验：

```powershell
$lines = Get-Content -LiteralPath ".\SHA256SUMS.txt" -Encoding ascii
foreach ($line in $lines) {
  if ($line -match '^([0-9a-f]{64}) \*(.+)$') {
    $expected = $Matches[1]
    $name = $Matches[2]
    $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $PWD $name)).Hash.ToLowerInvariant()
    if ($actual -ne $expected) { throw "哈希不匹配：$name" }
  } else {
    throw "SHA256SUMS.txt 格式无效"
  }
}
"全部列出的文件 SHA-256 一致"
```

5. 需要审计包内容与发布目录时，下载该 Release 对应标签的源码（或在对应标签工作树中），使用公开命令复核并显式传入期望的标签和完整提交 SHA：

```powershell
python apps/desktop/packaging/portable_package.py verify --archive <便携ZIP>
python apps/desktop/packaging/installer_package.py verify --installer <安装器EXE>
python apps/desktop/packaging/release.py verify --delivery-dir <完整Release目录> --tag <发布标签，如v1.8.0> --commit <40位完整提交SHA>
```

这些命令需要 Python 仅供核验；普通运行发布程序不需要 Python。`release.py verify` 除了核对交付目录内清单与 `SHA256SUMS.txt` 哈希自洽，还会核对便携 ZIP 与安装器清单中的标签、提交、版本、RC 序号和 `formal_release` 与 `--tag`/`--commit` 一致（不传 `--tag`/`--commit` 时只按交付内 `RELEASE-MANIFEST.json` 自洽复核，无法发现连汇总清单一起伪造的重签篡改，因此务必显式传入）。文档文件核对的是交付内登记哈希与换行规范（UTF-8 LF），不会拿你本地任意分支工作树的文档去比对历史 Release 的文档；流水线在精确标签工作树内先 `finalize` 生成文档，再由 `publish` 下载同一 run 产物按精确标签和提交复核。

## 不一致时怎么处理

只要哈希、文件名、标签、版本或清单任一不一致，**不要运行**，不要通过修改校验文件让它“通过”。删除可疑文件，重新从同一官方 Release 下载；仍不一致时停止并报告发布方。

哈希一致只证明下载字节与发布清单一致，不证明第三方服务、公开来源或所有 Windows 环境均已验证。验收范围仍以 Release 更新说明和 Issue #15 记录为准。

未来如启用合法代码签名，仍应保留 SHA-256 核验；签名与哈希是互补证据，不是互相替代。
