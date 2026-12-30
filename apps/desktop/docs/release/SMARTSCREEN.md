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

5. 需要审计包内容时，使用同一 Release 源码中的公开命令复核：

```powershell
python apps/desktop/packaging/portable_package.py verify --archive <便携ZIP>
python apps/desktop/packaging/installer_package.py verify --installer <安装器EXE>
python apps/desktop/packaging/release.py verify --delivery-dir <完整Release目录>
```

这些命令需要 Python 仅供核验；普通运行发布程序不需要 Python。

## 不一致时怎么处理

只要哈希、文件名、标签、版本或清单任一不一致，**不要运行**，不要通过修改校验文件让它“通过”。删除可疑文件，重新从同一官方 Release 下载；仍不一致时停止并报告发布方。

哈希一致只证明下载字节与发布清单一致，不证明第三方服务、公开来源或所有 Windows 环境均已验证。验收范围仍以 Release 更新说明和 Issue #15 记录为准。

未来如启用合法代码签名，仍应保留 SHA-256 核验；签名与哈希是互补证据，不是互相替代。
