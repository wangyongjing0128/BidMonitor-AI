[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$InstallerPath,
    [Parameter(Mandatory=$true)][string]$EvidenceDirectory,
    [int]$TimeoutSeconds = 240
)

$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $false
$evidencePath = [IO.Path]::GetFullPath((Join-Path $EvidenceDirectory "standard-user.json"))
$username = "bmci" + ([Guid]::NewGuid().ToString("N").Substring(0, 12))
$identity = "$env:COMPUTERNAME\$username"
$user = $null
$process = $null
$ownedRoot = $null
$profileSid = $null
$plainPassword = $null
$securePassword = $null
$credential = $null
$state = [ordered]@{
    schema_version = 1
    status = "running"
    username = $username
    password_recorded = $false
    user_created = $false
    user_deleted = $false
    owned_data_removed = $false
}

try {
    $passwordBytes = [byte[]]::new(32)
    [Security.Cryptography.RandomNumberGenerator]::Fill($passwordBytes)
    $plainPassword = [Convert]::ToBase64String($passwordBytes) + "!Aa1"
    $securePassword = ConvertTo-SecureString $plainPassword -AsPlainText -Force
    $credential = [Management.Automation.PSCredential]::new($username, $securePassword)
    $plainPassword = $null
    $passwordBytes = $null

    $user = New-LocalUser -Name $username -Password $securePassword `
        -AccountNeverExpires -PasswordNeverExpires -UserMayNotChangePassword
    $profileSid = $user.SID.Value
    $state.user_created = $true
    $adminMembership = @(Get-LocalGroupMember -Group "Administrators" |
        Where-Object { $_.SID.Value -eq $profileSid })
    if ($adminMembership.Count -ne 0) { throw "The test user unexpectedly joined Administrators" }

    $ownedRoot = Join-Path ([IO.Path]::GetFullPath($EvidenceDirectory)) ("standard-user-work-" + [Guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $ownedRoot | Out-Null
    & icacls.exe $ownedRoot /grant "${username}:(OI)(CI)F" /Q | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Cannot grant the test user its isolated directory" }
    $ownedInstaller = Join-Path $ownedRoot "installer.exe"
    Copy-Item -LiteralPath $InstallerPath -Destination $ownedInstaller

    $childScript = Join-Path $ownedRoot "standard-user-child.ps1"
    @'
param([string]$Installer, [string]$Program, [string]$Root)
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $false
$profile = [Environment]::GetFolderPath([Environment+SpecialFolder]::UserProfile)
if ([string]::IsNullOrWhiteSpace($profile)) { throw "No loaded test-user profile" }
$env:USERPROFILE = $profile
$env:HOME = $profile
$env:LOCALAPPDATA = Join-Path $profile "AppData\Local"
$env:APPDATA = Join-Path $profile "AppData\Roaming"
$env:TEMP = Join-Path $env:LOCALAPPDATA "Temp"
$env:TMP = $env:TEMP
Remove-Item Env:BIDMONITOR_DESKTOP_HOME -ErrorAction SilentlyContinue
Remove-Item Env:BIDMONITOR_DESKTOP_MODE -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $env:LOCALAPPDATA, $env:APPDATA, $env:TEMP | Out-Null
& $Installer /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- "/DIR=$Program" "/LOG=$Root\install.log"
$installerExit = $LASTEXITCODE
if ($installerExit -ne 0) { throw "Standard-user native installer exit $installerExit" }
$exe = Join-Path $Program "BidMonitorDesktop.exe"
$registry = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{B7A4A0F5-72B4-4D5B-9F65-8D8E14A0C001}_is1"
$deadline = [DateTime]::UtcNow.AddMinutes(3)
$stable = 0
while ($true) {
    $uninstallers = @(Get-ChildItem -LiteralPath $Program -Filter "unins*.exe" -File -ErrorAction SilentlyContinue)
    $ready = (Test-Path -LiteralPath $exe -PathType Leaf) -and (Test-Path $registry) -and ($uninstallers.Count -eq 1)
    $signature = if ($ready) { $uninstallers[0].Name + ":" + $uninstallers[0].Length + ":" + $uninstallers[0].LastWriteTimeUtc.Ticks } else { "" }
    $stable = if ($ready -and $signature -eq $previousSignature) { $stable + 1 } elseif ($ready) { 1 } else { 0 }
    $previousSignature = $signature
    if ($stable -ge 2) { break }
    if ([DateTime]::UtcNow -ge $deadline) { throw "Standard-user install did not stabilize" }
    Start-Sleep -Milliseconds 250
}
$paths = @(& $exe --data-paths)
$pathsExit = $LASTEXITCODE
$build = @(& $exe --build-info)
$buildExit = $LASTEXITCODE
if ($pathsExit -ne 0 -or $buildExit -ne 0) { throw "Installed exe diagnostics failed" }
$expectedHome = Join-Path $env:LOCALAPPDATA "BidMonitor\Desktop"
$pathText = $paths | Out-String
if (-not $pathText.Contains("数据目录：$expectedHome")) { throw "Installed exe used an unexpected data home" }
$currentIdentity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($currentIdentity)
$isAdmin = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if ($isAdmin) { throw "Start-Process credential unexpectedly produced an administrator token" }
$registration = Get-ItemProperty -LiteralPath $registry
[ordered]@{
    installer_exit_code = $installerExit
    data_paths_exit_code = $pathsExit
    build_info_exit_code = $buildExit
    actual_user = $currentIdentity.Name
    is_administrator = $isAdmin
    profile = $profile
    local_app_data = $env:LOCALAPPDATA
    data_home = $expectedHome
    current_user_registry = $true
    install_location = $registration.InstallLocation
    display_version = $registration.DisplayVersion
    build_info = ($build | Out-String | ConvertFrom-Json)
} | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath "$Root\child-result.json" -Encoding utf8
'@ | Set-Content -LiteralPath $childScript -Encoding utf8

    $program = Join-Path $ownedRoot "program"
    $arguments = @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$childScript`"",
        "-Installer", "`"$ownedInstaller`"", "-Program", "`"$program`"", "-Root", "`"$ownedRoot`""
    )
    $process = Start-Process -FilePath (Get-Command pwsh).Source `
        -Credential $credential -LoadUserProfile -WorkingDirectory $ownedRoot `
        -ArgumentList $arguments -PassThru `
        -RedirectStandardOutput (Join-Path $ownedRoot "child.stdout.txt") `
        -RedirectStandardError (Join-Path $ownedRoot "child.stderr.txt")
    if (-not $process.WaitForExit($TimeoutSeconds * 1000)) {
        throw "Standard-user native acceptance timed out; owned process tree will be cleaned"
    }
    if ($process.ExitCode -ne 0) { throw "Standard-user child exited $($process.ExitCode)" }
    $childResult = Get-Content -LiteralPath (Join-Path $ownedRoot "child-result.json") -Raw | ConvertFrom-Json
    $state.status = "passed"
    $state.native_result = $childResult
} catch {
    $state.status = if ($null -eq $user) { "blocked" } else { "failed" }
    $state.error_type = $_.Exception.GetType().FullName
    $message = $_.Exception.Message
    if ($plainPassword) { $message = $message.Replace($plainPassword, "<REDACTED>") }
    $state.error = $message.Substring(0, [Math]::Min(500, $message.Length))
} finally {
    try {
        if ($null -ne $process -and -not $process.HasExited) {
            & taskkill.exe /PID $process.Id /T /F | Out-Null
        }
        if ($state.user_created) {
            Get-Process -IncludeUserName -ErrorAction SilentlyContinue |
                Where-Object { $_.UserName -eq $identity } |
                Stop-Process -Force -ErrorAction SilentlyContinue
        }
        if ($state.user_created) {
            Remove-LocalUser -Name $username -ErrorAction Stop
            $state.user_deleted = $null -eq (Get-LocalUser -Name $username -ErrorAction SilentlyContinue)
        }
        if ($profileSid) {
            $profiles = @(Get-CimInstance Win32_UserProfile -Filter "SID='$profileSid'" -ErrorAction SilentlyContinue)
            foreach ($profile in $profiles) { Invoke-CimMethod -InputObject $profile -MethodName Delete | Out-Null }
        }
        if ($ownedRoot -and (Test-Path -LiteralPath (Join-Path $ownedRoot "install.log"))) {
            Copy-Item -LiteralPath (Join-Path $ownedRoot "install.log") -Destination (Join-Path $EvidenceDirectory "standard-user-install.log") -Force
        }
        if ($ownedRoot) { Remove-Item -LiteralPath $ownedRoot -Recurse -Force -ErrorAction Stop }
        $remainingProfile = if ($profileSid) { @(Get-CimInstance Win32_UserProfile -Filter "SID='$profileSid'" -ErrorAction SilentlyContinue).Count } else { 0 }
        $state.owned_data_removed = (-not $ownedRoot -or -not (Test-Path -LiteralPath $ownedRoot)) -and $remainingProfile -eq 0
    } catch {
        $state.status = "failed"
        $state.cleanup_error = $_.Exception.GetType().FullName
    }
    $plainPassword = $null
    $securePassword = $null
    $credential = $null
    $state | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $evidencePath -Encoding utf8
}

if ($state.status -eq "passed" -and $state.user_deleted -and $state.owned_data_removed) { exit 0 }
exit 1
