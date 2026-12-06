[CmdletBinding()]
param(
    [string]$AospDir = (Join-Path $HOME "aosp-emu-main-dev"),
    [ValidateRange(1, 128)]
    [int]$SyncJobs = 8,
    [ValidateRange(1, 512)]
    [int]$MinimumFreeSpaceGB = 40,
    [switch]$ExperimentalArm64OnX86_64,
    [switch]$Help
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Show-Usage {
    @"
Usage:
  .\scripts\bootstrap-aosp-ranchu-host.ps1 [-AospDir <path>] [-SyncJobs <count>] [-MinimumFreeSpaceGB <GB>] [-ExperimentalArm64OnX86_64]

Example:
  .\scripts\bootstrap-aosp-ranchu-host.ps1 -AospDir "$HOME\aosp-emu-main-dev" -SyncJobs 8

Requirements:
  - Windows development environment for Android Emulator (Visual Studio 2022
    with C++ build tools, ATL, MFC and Windows SDK)
  - Git, Python and Google's repo launcher (repo.cmd) on PATH

The script syncs AOSP emu-main-dev, runs external\qemu\android\rebuild.cmd,
then verifies qemu-system-aarch64.exe advertises the Ranchu machine.

This checks the host engine only. It does NOT prove that Wear OS boots.
"@
}

if ($Help) {
    Show-Usage
    exit 0
}

# Fail early before syncing a large source tree if the host is not ready.
$vswhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio\Installer\vswhere.exe"
if (-not (Test-Path -LiteralPath $vswhere -PathType Leaf)) {
    throw "Visual Studio Installer (vswhere.exe) was not found. Install Visual Studio 2022 with Desktop development with C++, ATL, MFC and Windows SDK before starting the AOSP sync."
}

foreach ($commandName in @("repo", "git", "python")) {
    if (-not (Get-Command $commandName -ErrorAction SilentlyContinue)) {
        throw "Required command not found on PATH: $commandName"
    }
}

$AospDir = [System.IO.Path]::GetFullPath(
    [Environment]::ExpandEnvironmentVariables($AospDir)
)
New-Item -ItemType Directory -Force -Path $AospDir | Out-Null

$driveRoot = [System.IO.Path]::GetPathRoot($AospDir)
$drive = [System.IO.DriveInfo]::new($driveRoot)
$freeGB = [math]::Round($drive.AvailableFreeSpace / 1GB, 1)
if ($freeGB -lt $MinimumFreeSpaceGB) {
    throw "Only $freeGB GB are free on $driveRoot; at least $MinimumFreeSpaceGB GB are required by this safety preflight. No AOSP sync was started. Choose a drive with more space or explicitly adjust -MinimumFreeSpaceGB after checking the actual build requirements."
}

$RepoMetadata = Join-Path $AospDir ".repo"
if (-not (Test-Path -LiteralPath $RepoMetadata -PathType Container)) {
    $existing = @(Get-ChildItem -LiteralPath $AospDir -Force)
    if ($existing.Count -gt 0) {
        throw "AOSP directory is non-empty but has no .repo metadata: $AospDir"
    }

    Push-Location $AospDir
    try {
        & repo init -u "https://android.googlesource.com/platform/manifest" -b "emu-main-dev"
        if ($LASTEXITCODE -ne 0) {
            throw "repo init failed with exit code $LASTEXITCODE"
        }
    }
    finally {
        Pop-Location
    }
}

# repo sync must execute from the checkout root, not the caller's directory.
Push-Location $AospDir
try {
    & repo sync -j $SyncJobs --no-tags --optimized-fetch --prune
    if ($LASTEXITCODE -ne 0) {
        throw "repo sync failed with exit code $LASTEXITCODE"
    }
}
finally {
    Pop-Location
}

$QemuDir = Join-Path $AospDir "external\qemu"
if ($ExperimentalArm64OnX86_64) {
    $Patcher = Join-Path $PSScriptRoot "patch-aosp-ranchu-arm64-x86_64.py"
    if (-not (Test-Path -LiteralPath $Patcher -PathType Leaf)) {
        throw "Experimental patcher not found: $Patcher"
    }
    Write-Warning "Applying EXPERIMENTAL ARM64 guest support to the x86_64 launcher."
    & python $Patcher $QemuDir --apply
    if ($LASTEXITCODE -ne 0) {
        throw "Experimental ARM64/x86_64 launcher patch failed with exit code $LASTEXITCODE"
    }
}

$RebuildCommand = Join-Path $QemuDir "android\rebuild.cmd"
if (-not (Test-Path -LiteralPath $RebuildCommand -PathType Leaf)) {
    throw "AOSP sync did not provide the Windows build command: $RebuildCommand"
}

Push-Location $QemuDir
try {
    & $RebuildCommand
    if ($LASTEXITCODE -ne 0) {
        throw "Android Emulator build failed with exit code $LASTEXITCODE"
    }
}
finally {
    Pop-Location
}

$Distribution = Join-Path $QemuDir "objs\distribution\emulator"
if (-not (Test-Path -LiteralPath $Distribution -PathType Container)) {
    throw "Expected emulator distribution was not created: $Distribution"
}

$EngineCandidates = @(
    Get-ChildItem -LiteralPath $Distribution -Recurse -File -Filter "qemu-system-aarch64.exe"
)
if ($EngineCandidates.Count -eq 0) {
    throw "No qemu-system-aarch64.exe was found in $Distribution"
}

# Match the runtime DLL search path normally prepared by the Android Emulator
# launcher before probing the engine directly.
$RuntimeSearchPaths = @(
    $Distribution,
    (Join-Path $Distribution "lib64"),
    (Join-Path $Distribution "lib64\qt\bin"),
    (Join-Path $Distribution "lib64\gles_swiftshader"),
    (Join-Path $Distribution "lib64\vulkan")
)
$ExistingRuntimePaths = @(
    $RuntimeSearchPaths | Where-Object { Test-Path -LiteralPath $_ -PathType Container }
)
$OriginalPath = $env:PATH
$env:PATH = (@($ExistingRuntimePaths) + @($OriginalPath -split ";") |
    Where-Object { $_ } |
    Select-Object -Unique) -join ";"

$FoundEngine = $null
$FoundMachineList = ""
foreach ($candidate in $EngineCandidates) {
    Write-Host "Checking engine: $($candidate.FullName)"
    $engineDirectory = Split-Path -Parent $candidate.FullName
        $env:PATH = (@($engineDirectory) + @($ExistingRuntimePaths) + @($OriginalPath -split ";") |
            Where-Object { $_ } |
            Select-Object -Unique) -join ";"
    try {
        $machineOutput = (& $candidate.FullName -machine help 2>&1 | Out-String)
        if ($LASTEXITCODE -eq 0 -and $machineOutput -match "(?i)ranchu") {
            $FoundEngine = $candidate.FullName
            $FoundMachineList = $machineOutput
            break
        }
        Write-Warning "Engine did not report Ranchu (exit $LASTEXITCODE): $($candidate.FullName)"
        if ($machineOutput) { Write-Host $machineOutput }
    }
    catch {
        Write-Warning "Could not start engine $($candidate.FullName): $_"
    }
}
$env:PATH = $OriginalPath

if (-not $FoundEngine) {
    throw "ARM64 QEMU engine was built, but none advertised Ranchu. No guest boot was attempted."
}

$QemuRevision = (& git -C $QemuDir rev-parse HEAD 2>&1 | Out-String).Trim()
if ($LASTEXITCODE -ne 0) {
    $QemuRevision = "unknown"
}

$EnginePathFile = Join-Path $AospDir "ranchu-qemu-system-aarch64.path"
$BuildInfoFile = Join-Path $AospDir "ranchu-build-info.txt"
Set-Content -LiteralPath $EnginePathFile -Value $FoundEngine -Encoding UTF8
@(
    "manifest_branch=emu-main-dev"
    "external_qemu_revision=$QemuRevision"
    "engine_path=$FoundEngine"
    "verified_machine=ranchu"
    ""
    "[machine_list]"
    $FoundMachineList
) | Set-Content -LiteralPath $BuildInfoFile -Encoding UTF8

Write-Host ""
Write-Host "Ranchu ARM64 host engine verified:" -ForegroundColor Green
Write-Host "  $FoundEngine"
Write-Host "Build metadata:"
Write-Host "  $BuildInfoFile"
Write-Host ""
Write-Host "This verifies the host engine only. A matching Wear OS AVD still needs"
Write-Host "a desktop boot test; it does not prove iOS compatibility."
