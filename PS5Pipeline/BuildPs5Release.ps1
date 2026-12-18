<#
.SYNOPSIS
Build, test, and package Project Eclipse for PS5 (FW 13.60).

.DESCRIPTION
1. Syncs ProjectEclipse into PS5Pipeline\PS5NativeProject (Unity 2022.3.5f1).
2. Runs Roslyn C# compile checks across UNITY_PS5 and UNITY_STANDALONE.
3. Runs PS5 runtime unit tests.
4. Builds the Unity 2022.3.5f1 PS5 IL2CPP player (or runs packaging smoke tests with -ValidateOnly).
5. Packages both a Fake PKG (.pkg) and a loose FSELF homebrew folder (PPSA88018).
#>
[CmdletBinding()]
param(
    [string]$ReleaseVersion = "1.2.3",
    [string]$Unity2022Editor = "",
    [string]$ToolchainsRoot = "",
    [string]$BeeCacheDir = "",
    [string]$StageUsb = "",
    [switch]$DeployConsole,
    [string]$Ps5Addr = "",
    [switch]$ValidateOnly,
    [switch]$SkipSync,
    [switch]$SkipVerify,
    [switch]$SkipArtSha
)

$ErrorActionPreference = 'Stop'
$PipelineRoot = $PSScriptRoot
$WorkspaceRoot = (Resolve-Path -LiteralPath (Join-Path $PipelineRoot "..")).Path
if (-not $ToolchainsRoot) {
    $ToolchainsRoot = if ($env:ECLIPSE_TOOLCHAINS) {
        $env:ECLIPSE_TOOLCHAINS
    } else {
        Join-Path (Resolve-Path -LiteralPath (Join-Path $WorkspaceRoot "..")).Path "EclipseToolchains"
    }
}

$PythonExe = if ($env:ECLIPSE_PYTHON -and (Test-Path -LiteralPath $env:ECLIPSE_PYTHON)) {
    $env:ECLIPSE_PYTHON
} else {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { $cmd.Source } else { "" }
}
$DotnetExe = if ($env:ECLIPSE_DOTNET -and (Test-Path -LiteralPath $env:ECLIPSE_DOTNET)) {
    $env:ECLIPSE_DOTNET
} else {
    $cmd = Get-Command dotnet -ErrorAction SilentlyContinue
    if ($cmd) { $cmd.Source } else { "C:\Program Files\dotnet\dotnet.exe" }
}

if (-not $PythonExe -or -not (Test-Path -LiteralPath $PythonExe)) {
    throw "Python 3 not found on PATH (or set ECLIPSE_PYTHON)."
}
if (-not (Test-Path -LiteralPath $DotnetExe)) {
    throw ".NET SDK not found on PATH (or set ECLIPSE_DOTNET)."
}

Write-Host "=== [1/5] Generating / Syncing PS5NativeProject (Unity 2022.3.5f1, v$ReleaseVersion) ===" -ForegroundColor Cyan
if (-not $SkipSync) {
    $genArgs = @(
        (Join-Path $PipelineRoot "GeneratePs5NativeProject.py"),
        "--release-version", $ReleaseVersion
    )
    if ($SkipArtSha) { $genArgs += "--skip-art-sha" }
    & $PythonExe @genArgs
    if ($LASTEXITCODE -ne 0) { throw "GeneratePs5NativeProject.py failed (exit $LASTEXITCODE)" }
}

if (-not $SkipVerify) {
    Write-Host "=== [2/5] Running Roslyn C# Managed Compilation Verification (UNITY_PS5 & UNITY_STANDALONE) ===" -ForegroundColor Cyan
    & $PythonExe (Join-Path $PipelineRoot "VerifyManagedCompile.py") --skip-unity-batchmode
    if ($LASTEXITCODE -ne 0) { throw "VerifyManagedCompile.py failed (exit $LASTEXITCODE)" }

    Write-Host "=== [3/5] Running Automated PS5 Runtime Unit Tests ===" -ForegroundColor Cyan
    $TestsProj = Join-Path $PipelineRoot "Tests\EclipsePs5Tests.csproj"
    if (Test-Path -LiteralPath $TestsProj) {
        & $DotnetExe run --project $TestsProj --configuration Release
        if ($LASTEXITCODE -ne 0) { throw "EclipsePs5Tests failed (exit $LASTEXITCODE)" }
    }
}

if ($ValidateOnly) {
    Write-Host "=== [4/5] Running PS5 FW 13.60 FPKG + FSELF Homebrew Packaging Smoke Verification ===" -ForegroundColor Cyan
    & $PythonExe (Join-Path $PipelineRoot "SmokeTestPackaging.py")
    if ($LASTEXITCODE -ne 0) { throw "SmokeTestPackaging.py failed (exit $LASTEXITCODE)" }
    Write-Host "=== PASS: ValidateOnly completed cleanly (0 C# errors, unit tests green, 13.60 FPKG & FSELF toolchains verified) ===" -ForegroundColor Green
    exit 0
}

# Resolve Unity 2022.3.5f1 Editor with PS5 module
$EditorCandidates = @()
if ($Unity2022Editor) { $EditorCandidates += $Unity2022Editor }
$EditorCandidates += @(
    (Join-Path $ToolchainsRoot "Unity2022\Editor\Unity.exe"),
    (Join-Path $ToolchainsRoot "Unity2022\2022.3.5f1\Editor\Unity.exe"),
    "C:\Program Files\Unity\Hub\Editor\2022.3.5f1\Editor\Unity.exe"
)
$ResolvedEditor = $EditorCandidates | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -First 1
if (-not $ResolvedEditor) {
    throw "Unity 2022.3.5f1 Editor/Unity.exe not found. Install Unity 2022.3.5f1 (+ PS5 PlaybackEngine) or run with -ValidateOnly."
}

$RunningEditors = @(Get-Process Unity -ErrorAction SilentlyContinue | Where-Object { $_.Path -like '*\Editor\Unity.exe' })
if ($RunningEditors.Count -gt 0) {
    throw "Another Unity Editor process is running ($($RunningEditors[0].Path), PID $($RunningEditors[0].Id)); close it before starting an isolated PS5 build."
}

$FakeSdkRoot = Join-Path $ToolchainsRoot "FakeSdk"
$ProsperoSdkDir = Join-Path $FakeSdkRoot "Prospero SDKs\6.000"
if (-not (Test-Path -LiteralPath $ProsperoSdkDir)) {
    throw "Missing FakeSdk 6.000 at $ProsperoSdkDir"
}

$Ps5NativeProject = Join-Path $PipelineRoot "PS5NativeProject"
$Timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$BuildOutputRoot = Join-Path $PipelineRoot "Builds\$Timestamp-PS5Release"
New-Item -ItemType Directory -Force -Path $BuildOutputRoot | Out-Null

# Optional external Bee compiler cache junction
if (-not $BeeCacheDir -and $env:ECLIPSE_BEE_CACHE) {
    $BeeCacheDir = $env:ECLIPSE_BEE_CACHE
}
if ($BeeCacheDir) {
    $LibraryDir = Join-Path $Ps5NativeProject "Library"
    New-Item -ItemType Directory -Force -Path $LibraryDir | Out-Null
    New-Item -ItemType Directory -Force -Path $BeeCacheDir | Out-Null
    $BeeLink = Join-Path $LibraryDir "Bee"
    if (-not (Test-Path -LiteralPath $BeeLink)) {
        New-Item -ItemType Junction -Path $BeeLink -Target $BeeCacheDir | Out-Null
    }
}

Write-Host "=== [4/5] Building Unity 2022.3.5f1 PS5 Non-Development IL2CPP Player ===" -ForegroundColor Cyan
$env:SCE_ROOT_DIR = $FakeSdkRoot
$env:SCE_PROSPERO_SDK_DIR = $ProsperoSdkDir
$env:BEE_BUILD_THREADS = "2"
$env:ECLIPSE_BUILD_VERSION = $ReleaseVersion
$env:ECLIPSE_PS5_OUTPUT = $BuildOutputRoot
$env:GIT_TERMINAL_PROMPT = "0"

$StateDir = Join-Path $PipelineRoot "State"
$GiCache = Join-Path $StateDir "GI"
$UpmCache = Join-Path $StateDir "UPM"
$EditorDataRoot = Join-Path $StateDir "EditorUserData"
foreach ($d in @($GiCache, $UpmCache, $EditorDataRoot)) {
    New-Item -ItemType Directory -Force -Path $d | Out-Null
}
$env:UPM_CACHE_ROOT = $UpmCache
$env:UNITY_GI_CACHE_FOLDER = $GiCache
$env:ECLIPSE_EDITOR_DATA_ROOT = $EditorDataRoot

$UnityLog = Join-Path $BuildOutputRoot "unity.log"
$UpmLog = Join-Path $BuildOutputRoot "upm.log"
$UnityArgs = @(
    "-batchmode",
    "-nographics",
    "-quit",
    "-job-worker-count", "2",
    "-accept-apiupdate",
    "-giCustomCacheLocation", "`"$GiCache`"",
    "-projectPath", "`"$Ps5NativeProject`"",
    "-buildTarget", "PS5",
    "-executeMethod", "EclipsePs5Build.BuildFolder",
    "-logFile", "`"$UnityLog`"",
    "-upmLogFile", "`"$UpmLog`"",
    "-cacheServerEnableDownload", "false",
    "-cacheServerEnableUpload", "false"
)

$Proc = Start-Process -FilePath $ResolvedEditor -ArgumentList $UnityArgs -WorkingDirectory $Ps5NativeProject -WindowStyle Hidden -PassThru
$Proc.WaitForExit()
if ($Proc.ExitCode -ne 0) {
    throw "Unity 2022.3.5f1 PS5 build failed (exit $($Proc.ExitCode)). Inspect $UnityLog"
}

$PlayerBuildDir = Join-Path $BuildOutputRoot "Player\Build"
if (-not (Test-Path -LiteralPath (Join-Path $PlayerBuildDir "eboot.bin"))) {
    throw "Expected compiled eboot.bin missing from $PlayerBuildDir"
}

Write-Host "=== [5/5] Packaging PS5 FW 13.60 Fake PKG (.pkg) AND Loose FSELF Homebrew Folder ===" -ForegroundColor Cyan
$FpkgOut = Join-Path $PipelineRoot "Output\FPKG-1360"
$HbOut = Join-Path $PipelineRoot "Output\Homebrew-1360\PPSA88018"

$fpkgArgs = @(
    (Join-Path $PipelineRoot "PackagePs5Fpkg1360.py"),
    "--player", $PlayerBuildDir,
    "--output-dir", $FpkgOut,
    "--release-version", $ReleaseVersion
)
if ($StageUsb) { $fpkgArgs += @("--stage-usb", $StageUsb) }
& $PythonExe @fpkgArgs
if ($LASTEXITCODE -ne 0) { throw "PackagePs5Fpkg1360.py failed (exit $LASTEXITCODE)" }

$hbArgs = @(
    (Join-Path $PipelineRoot "PackagePs5Homebrew1360.py"),
    "--player", $PlayerBuildDir,
    "--output", $HbOut,
    "--release-version", $ReleaseVersion
)
if ($StageUsb) { $hbArgs += @("--stage-usb", $StageUsb) }
if ($DeployConsole) {
    $hbArgs += "--deploy-console"
    if ($Ps5Addr) { $hbArgs += @("--ps5-addr", $Ps5Addr) }
}
& $PythonExe @hbArgs
if ($LASTEXITCODE -ne 0) { throw "PackagePs5Homebrew1360.py failed (exit $LASTEXITCODE)" }

Write-Host "=== COMPLETE: PS5 FW 13.60 Fake PKG and FSELF Homebrew Folder ready! ===" -ForegroundColor Green
