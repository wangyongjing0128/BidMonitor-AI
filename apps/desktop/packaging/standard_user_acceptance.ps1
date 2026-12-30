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
$parentStage = "credential_prepare"
$state = [ordered]@{
    schema_version = 2
    status = "running"
    username = $username
    password_recorded = $false
    user_created = $false
    user_deleted = $false
    owned_data_removed = $false
    cleanup_errors = @()
    cleanup_warnings = @()
}

try {
    $passwordBytes = [byte[]]::new(32)
    [Security.Cryptography.RandomNumberGenerator]::Fill($passwordBytes)
    $plainPassword = [Convert]::ToBase64String($passwordBytes) + "!Aa1"
    $securePassword = ConvertTo-SecureString $plainPassword -AsPlainText -Force
    $credential = [Management.Automation.PSCredential]::new($username, $securePassword)
    $plainPassword = $null
    $passwordBytes = $null

    $parentStage = "user_create"
    $user = New-LocalUser -Name $username -Password $securePassword `
        -AccountNeverExpires -PasswordNeverExpires -UserMayNotChangePassword
    $profileSid = $user.SID.Value
    $state.user_created = $true
    $adminMembership = @(Get-LocalGroupMember -Group "Administrators" |
        Where-Object { $_.SID.Value -eq $profileSid })
    if ($adminMembership.Count -ne 0) { throw "Unexpected administrator membership" }

    $parentStage = "isolated_acl"
    # Do not grant the test user any access to the runner's D:\a workspace. A unique
    # ProgramData directory is directly traversable and receives only three explicit ACLs.
    $ownedRoot = Join-Path $env:ProgramData ("BidMonitorCI-" + [Guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $ownedRoot | Out-Null
    & icacls.exe $ownedRoot /inheritance:r /Q
    if ($LASTEXITCODE -ne 0) { throw "ACL inheritance removal failed" }
    & icacls.exe $ownedRoot /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" "${username}:(OI)(CI)F" /Q
    if ($LASTEXITCODE -ne 0) { throw "Scoped ACL grant failed" }
    $ownedInstaller = Join-Path $ownedRoot "installer.exe"
    Copy-Item -LiteralPath $InstallerPath -Destination $ownedInstaller

    $childScript = Join-Path $ownedRoot "standard-user-child.ps1"
    @'
param([string]$Installer, [string]$Program, [string]$Root)
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $false
$stage = "start"
$installerExit = $null
$launchErrorType = $null
$pathsExit = $null
$expectedHome = $null
$actualHome = $null
$pathText = $null
# Frozen desktop stdout is UTF-8. The disposable pwsh must decode it as UTF-8,
# rather than interpreting the Chinese field label with the host code page.
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
try {
    $stage = "profile_resolve"
    $profile = [Environment]::GetFolderPath([Environment+SpecialFolder]::UserProfile)
    if ([string]::IsNullOrWhiteSpace($profile)) { throw "No loaded profile" }
    $profile = [IO.Path]::GetFullPath($profile)
    $env:USERPROFILE = $profile
    $env:HOME = $profile
    $env:LOCALAPPDATA = Join-Path $profile "AppData\Local"
    $env:APPDATA = Join-Path $profile "AppData\Roaming"
    $env:TEMP = Join-Path $env:LOCALAPPDATA "Temp"
    $env:TMP = $env:TEMP
    Remove-Item Env:BIDMONITOR_DESKTOP_HOME -ErrorAction SilentlyContinue
    Remove-Item Env:BIDMONITOR_DESKTOP_MODE -ErrorAction SilentlyContinue

    $stage = "profile_initialize"
    New-Item -ItemType Directory -Force -Path $env:LOCALAPPDATA, $env:APPDATA, $env:TEMP | Out-Null
    $profileProbe = Join-Path $env:LOCALAPPDATA "owner-probe.tmp"
    [IO.File]::WriteAllText($profileProbe, "owned")
    Remove-Item -LiteralPath $profileProbe -Force

    $stage = "installer_read"
    $stream = [IO.File]::OpenRead($Installer)
    $stream.Dispose()

    $stage = "program_write"
    New-Item -ItemType Directory -Force -Path $Program | Out-Null
    $programProbe = Join-Path $Program "owner-probe.tmp"
    [IO.File]::WriteAllText($programProbe, "owned")
    Remove-Item -LiteralPath $programProbe -Force

    $stage = "native_install"
    $installLog = Join-Path $Root "install.log"
    $installerArguments = @(
        "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-",
        "`"/DIR=$Program`"", "`"/LOG=$installLog`""
    )
    try {
        $installerProcess = Start-Process -FilePath $Installer -WorkingDirectory $Root `
            -ArgumentList $installerArguments -Wait -PassThru
        $installerExit = $installerProcess.ExitCode
    } catch {
        $launchErrorType = $_.Exception.GetType().FullName
        throw
    }
    if ($installerExit -ne 0) { throw "Native installer failed" }

    $stage = "install_log_verify"
    if (-not (Test-Path -LiteralPath $installLog -PathType Leaf)) { throw "Install log missing" }
    if ((Get-Item -LiteralPath $installLog).Length -le 0) { throw "Install log empty" }

    $stage = "install_stability"
    $exe = Join-Path $Program "BidMonitorDesktop.exe"
    $registry = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{B7A4A0F5-72B4-4D5B-9F65-8D8E14A0C001}_is1"
    $deadline = [DateTime]::UtcNow.AddMinutes(3)
    $stable = 0
    $previousSignature = ""
    while ($true) {
        $uninstallers = @(Get-ChildItem -LiteralPath $Program -Filter "unins*.exe" -File -ErrorAction SilentlyContinue)
        $ready = (Test-Path -LiteralPath $exe -PathType Leaf) -and (Test-Path $registry) -and ($uninstallers.Count -eq 1)
        $signature = if ($ready) { $uninstallers[0].Name + ":" + $uninstallers[0].Length + ":" + $uninstallers[0].LastWriteTimeUtc.Ticks } else { "" }
        $stable = if ($ready -and $signature -eq $previousSignature) { $stable + 1 } elseif ($ready) { 1 } else { 0 }
        $previousSignature = $signature
        if ($stable -ge 2) { break }
        if ([DateTime]::UtcNow -ge $deadline) { throw "Install stability timeout" }
        Start-Sleep -Milliseconds 250
    }

    $stage = "data_paths"
    $paths = @(& $exe --data-paths)
    $pathsExit = $LASTEXITCODE
    $pathText = $paths | Out-String
    $expectedHome = [IO.Path]::GetFullPath((Join-Path $env:LOCALAPPDATA "BidMonitor\Desktop"))
    if ($pathsExit -ne 0) { throw "Data path readback failed" }
    $pathLines = @($paths | ForEach-Object { [string]$_ } | Where-Object {
        $_.StartsWith("数据目录：", [StringComparison]::Ordinal)
    })
    if ($pathLines.Count -ne 1) { throw "Expected exactly one data-home line" }
    $actualHome = [IO.Path]::GetFullPath($pathLines[0].Substring("数据目录：".Length).Trim())
    if (-not [String]::Equals($actualHome, $expectedHome, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Data home mismatch"
    }

    $stage = "build_info"
    $build = @(& $exe --build-info)
    $buildExit = $LASTEXITCODE
    if ($buildExit -ne 0) { throw "Build info readback failed" }
    $buildInfo = $build | Out-String | ConvertFrom-Json

    $stage = "identity_non_admin"
    $currentIdentity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = [Security.Principal.WindowsPrincipal]::new($currentIdentity)
    $isAdmin = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    if ($isAdmin) { throw "Unexpected administrator token" }

    $stage = "hkcu_readback"
    $registration = Get-ItemProperty -LiteralPath $registry
    [ordered]@{
        installer_exit_code = $installerExit
        data_paths_exit_code = $pathsExit
        build_info_exit_code = $buildExit
        actual_user = $currentIdentity.Name
        is_administrator = $isAdmin
        profile = $profile
        local_app_data = $env:LOCALAPPDATA
        data_home = $actualHome
        expected_data_home = $expectedHome
        actual_data_home = $actualHome
        data_paths_output = $pathText
        current_user_registry = $true
        install_location = $registration.InstallLocation
        display_version = $registration.DisplayVersion
        build_info = $buildInfo
        completed_stage = "hkcu_readback"
    } | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath "$Root\child-result.json" -Encoding utf8
} catch {
    [ordered]@{
        failure_stage = $stage
        child_error_type = $_.Exception.GetType().FullName
        installer_exit_code = $installerExit
        launch_error_type = $launchErrorType
        data_paths_exit_code = $pathsExit
        expected_data_home = $expectedHome
        actual_data_home = $actualHome
        data_paths_output = $pathText
        error = "omitted"
    } | ConvertTo-Json | Set-Content -LiteralPath "$Root\child-error.json" -Encoding utf8
    exit 1
}
'@ | Set-Content -LiteralPath $childScript -Encoding utf8

    $parentStage = "native_child"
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
    if (-not $process.WaitForExit($TimeoutSeconds * 1000)) { throw "Native child timeout" }
    $state.child_exit_code = $process.ExitCode
    $childError = Join-Path $ownedRoot "child-error.json"
    if (Test-Path -LiteralPath $childError) {
        $childFailure = Get-Content -LiteralPath $childError -Raw | ConvertFrom-Json
        $state.failure_stage = $childFailure.failure_stage
        $state.child_error_type = $childFailure.child_error_type
        $state.installer_exit_code = $childFailure.installer_exit_code
        $state.launch_error_type = $childFailure.launch_error_type
        $state.data_paths_exit_code = $childFailure.data_paths_exit_code
        $state.expected_data_home = $childFailure.expected_data_home
        $state.actual_data_home = $childFailure.actual_data_home
        $state.data_paths_output = $childFailure.data_paths_output
    }
    if ($process.ExitCode -ne 0) { throw "Native child failed" }

    $parentStage = "native_result"
    $childResult = Get-Content -LiteralPath (Join-Path $ownedRoot "child-result.json") -Raw | ConvertFrom-Json
    $state.status = "passed"
    $state.native_result = $childResult
} catch {
    $state.status = if ($null -eq $user) { "blocked" } else { "failed" }
    if (-not $state.Contains("failure_stage")) { $state.failure_stage = $parentStage }
    $state.error_type = $_.Exception.GetType().FullName
    $state.error = "omitted"
} finally {
    if ($null -ne $process -and -not $process.HasExited) {
        try { & taskkill.exe /PID $process.Id /T /F | Out-Null }
        catch { $state.cleanup_warnings += "process_tree:" + $_.Exception.GetType().FullName }
    }
    if ($state.user_created) {
        try {
            Get-Process -IncludeUserName -ErrorAction SilentlyContinue |
                Where-Object { $_.UserName -eq $identity } |
                Stop-Process -Force -ErrorAction SilentlyContinue
        } catch { $state.cleanup_warnings += "owned_processes:" + $_.Exception.GetType().FullName }
        try { Remove-LocalUser -Name $username -ErrorAction Stop }
        catch {
            if (Get-LocalUser -Name $username -ErrorAction SilentlyContinue) {
                $state.cleanup_errors += "user_delete:" + $_.Exception.GetType().FullName
            }
        }
        $state.user_deleted = $null -eq (Get-LocalUser -Name $username -ErrorAction SilentlyContinue)
    }

    $profilePaths = @()
    if ($profileSid) {
        try {
            # One CIM enumeration only. No post-delete CIM query is used for verification.
            $profiles = @(Get-CimInstance Win32_UserProfile -Filter "SID='$profileSid'" -ErrorAction Stop)
            foreach ($profile in $profiles) {
                if ($profile.LocalPath) { $profilePaths += [IO.Path]::GetFullPath($profile.LocalPath) }
                try {
                    $deleted = Invoke-CimMethod -InputObject $profile -MethodName Delete -ErrorAction Stop
                    if ($deleted.ReturnValue -ne 0) { throw "Profile provider deletion failed" }
                } catch { $state.cleanup_warnings += "profile_provider:" + $_.Exception.GetType().FullName }
            }
        } catch [Microsoft.Management.Infrastructure.CimException] {
            if ([int]$_.Exception.NativeErrorCode -ne 2) {
                $state.cleanup_warnings += "profile_query:" + $_.Exception.GetType().FullName
            }
        }
    }
    $expectedProfile = [IO.Path]::GetFullPath((Join-Path (Join-Path $env:SystemDrive "Users") $username))
    if ($profilePaths -notcontains $expectedProfile) { $profilePaths += $expectedProfile }
    foreach ($path in @($profilePaths | Select-Object -Unique)) {
        if ([IO.Path]::GetFileName($path) -ne $username) {
            $state.cleanup_errors += "profile_scope"
            continue
        }
        if (Test-Path -LiteralPath $path) {
            try { Remove-Item -LiteralPath $path -Recurse -Force -ErrorAction Stop }
            catch { $state.cleanup_errors += "profile_files:" + $_.Exception.GetType().FullName }
        }
    }
    if ($ownedRoot -and (Test-Path -LiteralPath (Join-Path $ownedRoot "install.log"))) {
        try {
            Copy-Item -LiteralPath (Join-Path $ownedRoot "install.log") -Destination (Join-Path $EvidenceDirectory "standard-user-install.log") -Force
        } catch { $state.cleanup_warnings += "evidence_copy:" + $_.Exception.GetType().FullName }
    }
    if ($ownedRoot) {
        try { Remove-Item -LiteralPath $ownedRoot -Recurse -Force -ErrorAction Stop }
        catch { $state.cleanup_errors += "owned_root:" + $_.Exception.GetType().FullName }
    }
    $remainingProfiles = @($profilePaths | Where-Object { Test-Path -LiteralPath $_ })
    $state.owned_data_removed = (-not $ownedRoot -or -not (Test-Path -LiteralPath $ownedRoot)) -and $remainingProfiles.Count -eq 0
    if ($state.cleanup_errors.Count -gt 0) { $state.status = "failed" }
    $plainPassword = $null
    $securePassword = $null
    $credential = $null
    $state | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $evidencePath -Encoding utf8
}

if ($state.status -eq "passed" -and $state.user_deleted -and $state.owned_data_removed -and $state.cleanup_errors.Count -eq 0) { exit 0 }
exit 1
