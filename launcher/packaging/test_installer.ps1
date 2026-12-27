# Installs the Windows installer silently, checks what it should have put on the machine, runs
# the launcher's --version, installs again over it with the "Online features" option off
# (/ONLINE=no), uninstalls and checks that everything is gone. Used by the
# installer-test job of .github/workflows/release.yml and by hand on a Windows VM:
#   powershell -File test_installer.ps1 -Setup ForzaHorizon1-ReImagined-Setup-0.1.1.exe
# -Signature release or test (a signed build, #354): the installer, the installed forza-launcher.exe and
# unins000.exe must pass verify_signature.ps1 in that mode.
param(
    [Parameter(Mandatory = $true)][string]$Setup,
    [string]$ExpectVersion = "",
    [ValidateSet('none', 'test', 'release')][string]$Signature = 'none'
)
$ErrorActionPreference = "Stop"
$Setup = (Resolve-Path $Setup).Path
$short = "Forza Horizon 1 - ReImagined"
$app = Join-Path $env:LOCALAPPDATA "Programs\ForzaHorizon1-ReImagined"
$start = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\$short.lnk"
$desktop = Join-Path ([Environment]::GetFolderPath("Desktop")) "$short.lnk"
$uninstKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{B0C6F2A4-5D1E-4D0B-9B1B-7B5A0F3E6C21}_is1"
$log = Join-Path $env:TEMP "forza-setup.log"
$seed = Join-Path $app "install_options.json"
$failed = @()
function Check($ok, $what) {
    if ($ok) { Write-Host "ok    $what" } else { Write-Host "FAIL  $what"; $script:failed += $what }
}
function Install([string[]]$extra) {
    $p = Start-Process $Setup -ArgumentList (@("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER",
        "/TASKS=desktopicon", "/LOG=$log") + $extra) -Wait -PassThru
    $with = if ($extra) { " with $($extra -join ' ')" } else { "" }
    Check ($p.ExitCode -eq 0) "installer$with exit code 0 (was $($p.ExitCode))"
    if ($p.ExitCode -ne 0 -and (Test-Path $log)) { Get-Content $log -Tail 40 }
}
# The "Online features" choice the installer leaves for the launcher (launcher/forza_launcher/online_features.py).
function CheckSeed([bool]$online) {
    $choice = $null
    if (Test-Path -LiteralPath $seed) { $choice = Get-Content -LiteralPath $seed -Raw | ConvertFrom-Json }
    Check ($null -ne $choice -and $choice.online_features -eq $online -and "$($choice.stamp)" -match '^\d{14}$') `
        "install_options.json says online_features $online ($(if ($choice) { $choice | ConvertTo-Json -Compress } else { 'missing' }))"
}

$runtimeKey = 'HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64'
function RuntimeVersion {
    $k = Get-ItemProperty -LiteralPath $runtimeKey -ErrorAction SilentlyContinue
    if ($k -and $k.Installed -eq 1 -and $null -ne $k.Major) { return [version]"$($k.Major).$($k.Minor).$($k.Bld)" }
    return $null
}
$runtimeBefore = RuntimeVersion
Install @()
# The Microsoft VC++ runtime (#1028): Setup installs the bundled one when the PC's is missing or older than the
# game's floor (pins.py VC_RUNTIME_FLOOR), so after Setup it is at least the floor.
$pin = (python -c "import sys; sys.path.insert(0, sys.argv[1]); from forza_launcher import pins; print(pins.VC_REDIST_VERSION, '%d.%d' % pins.VC_RUNTIME_FLOOR)" (Split-Path -Parent $PSScriptRoot) | Out-String).Trim()
$bundled, $floor = $pin -split ' '
$runtimeAfter = RuntimeVersion
$ranRedist = (Test-Path $log) -and [bool](Select-String -LiteralPath $log -Pattern 'vc_redist\.x64\.exe' -Quiet)
Write-Host "info  VC++ runtime before Setup: $runtimeBefore, after: $runtimeAfter, bundled: $bundled, floor: $floor, Setup ran it: $ranRedist"
$pinOk = $bundled -match '^\d+\.\d+\.\d+\.\d+$' -and $floor -match '^\d+\.\d+$'
Check $pinOk "pins.py gives the bundled runtime version and the floor ('$pin')"
if ($pinOk) {
    Check ($null -ne $runtimeAfter -and $runtimeAfter -ge [version]$floor) `
        "VC++ runtime at least the floor $floor after Setup (was $runtimeBefore, now $runtimeAfter)"
    if ($null -ne $runtimeBefore -and $runtimeBefore -ge [version]$floor) {
        Check (-not $ranRedist) "no runtime step on a PC already at $runtimeBefore (floor $floor)"
    }
}
$exe = Join-Path $app "forza-launcher.exe"
Check (Test-Path $exe) "forza-launcher.exe in $app"
Check (Test-Path (Join-Path $app "licenses\PRIVACY.txt")) "privacy policy installed (the installer's Privacy policy page)"
CheckSeed $true
# Both programs carry a Windows version resource (company, product, original file name; #482, #354).
# Inno Setup writes its strings into fixed-size slots padded with spaces, so compare them trimmed.
$si = (Get-Item -LiteralPath $Setup).VersionInfo
$siName = "$($si.OriginalFilename)".Trim(); $siProduct = "$($si.ProductName)".Trim(); $siCompany = "$($si.CompanyName)".Trim()
Check ($siName -eq 'ForzaHorizon1-ReImagined-Setup.exe' -and $siProduct -and $siCompany) "installer has its version resource ($siProduct $("$($si.ProductVersion)".Trim()), $siCompany, $siName)"
if (Test-Path $exe) {
    $vi = (Get-Item -LiteralPath $exe).VersionInfo
    Check ($vi.OriginalFilename -eq 'forza-launcher.exe' -and $vi.ProductName -and $vi.CompanyName) "launcher has its version resource ($($vi.ProductName) $($vi.ProductVersion), $($vi.CompanyName))"
}
Check (Test-Path (Join-Path $app "project\forza-recomp\CMakeLists.txt")) "project sources installed"
Check (Test-Path (Join-Path $app "sdk-overlay\rexglue-overlay-windows-amd64.tar.gz")) "SDK overlay installed"
$manifestPath = Join-Path $app "windows-build-manifest.json"
Check (Test-Path $manifestPath) "Windows payload manifest installed"
if ((Test-Path $manifestPath) -and (Test-Path $exe)) {
    $manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
    $launcherFiles = @($manifest.files | Where-Object { $_.path -eq 'forza-launcher.exe' })
    Check ($manifest.schema -eq 1 -and $manifest.source_commit -match '^[0-9a-fA-F]{40}$') "manifest build provenance"
    Check ($launcherFiles.Count -eq 1) "manifest identifies the launcher once"
    if ($launcherFiles.Count -eq 1) {
        Check ((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -eq $launcherFiles[0].sha256) "installed launcher matches payload manifest"
    }
}
if ($Signature -ne 'none') {
    foreach ($signedFile in @($Setup, $exe, (Join-Path $app "unins000.exe"))) {
        $leaf = Split-Path -Leaf $signedFile
        if (Test-Path -LiteralPath $signedFile) {
            & (Join-Path $PSScriptRoot "verify_signature.ps1") -Mode $Signature $signedFile
            Check ($LASTEXITCODE -eq 0) "$leaf is signed ($Signature)"
        } else {
            Check $false "$leaf is signed ($Signature): file missing"
        }
    }
}
Check (Test-Path $start) "Start menu shortcut"
Check (Test-Path $desktop) "desktop shortcut"
Check (Test-Path $uninstKey) "uninstall entry in the registry"

if (Test-Path $exe) {
    $v = (& $exe --version | Out-String).Trim()
    Write-Host "forza-launcher --version -> $v"
    Check ($LASTEXITCODE -eq 0 -and $v -ne "") "--version runs"
    if ($ExpectVersion) { Check ($v -eq $ExpectVersion) "--version is $ExpectVersion" }
    $d = (& $exe --dry-run 2>&1 | Out-String)
    # exit 1 and a readable "game not found" message is the expected answer on a machine without the game
    Check (($LASTEXITCODE -le 1) -and $d.Trim() -ne "") "--dry-run runs and prints something (exit $LASTEXITCODE)"
}

# The SDL folder holds SDL2.dll only (#354). The first install above also ran [InstallDelete] with no folder yet.
$sdlDir = Join-Path $app "_internal\sdl2dll\dll"
$sdlFiles = @(Get-ChildItem -LiteralPath $sdlDir -File -ErrorAction SilentlyContinue | ForEach-Object Name)
Check ($sdlFiles.Count -eq 1 -and $sdlFiles[0] -eq 'SDL2.dll') "SDL folder holds SDL2.dll only ($($sdlFiles -join ', '))"
# What an update from 0.5.0 finds there: the old SDL2_image and SDL2_mixer DLLs (dummies), which Setup removes.
$oldSdl = @("SDL2_image.dll", "SDL2_mixer.dll") | ForEach-Object { Join-Path $sdlDir $_ }
New-Item -ItemType Directory -Force -Path $sdlDir | Out-Null
foreach ($f in $oldSdl) { Set-Content -LiteralPath $f -Value "old" }

# An update with the option unticked: the launcher turns the online features off once.
Install @("/ONLINE=no")
CheckSeed $false
Check (Test-Path $exe) "forza-launcher.exe still in $app after the second install"
foreach ($f in $oldSdl) { Check (-not (Test-Path -LiteralPath $f)) "$(Split-Path -Leaf $f) of an older version removed by the update" }
Check (Test-Path -LiteralPath (Join-Path $sdlDir "SDL2.dll")) "SDL2.dll in place after the update"

$unins = Join-Path $app "unins000.exe"
Check (Test-Path $unins) "uninstaller present"
Check (Test-Path (Join-Path $app "unins000.dat")) "uninstaller data present (a copy installed by Setup is never managed)"
if (Test-Path $unins) {
    $u = Start-Process $unins -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART" -Wait -PassThru
    Check ($u.ExitCode -eq 0) "uninstaller exit code 0 (was $($u.ExitCode))"
    # the uninstaller hands the removal to a temporary copy; give it a moment
    for ($i = 0; $i -lt 30 -and (Test-Path $app); $i++) { Start-Sleep -Seconds 1 }
}
Check (-not (Test-Path $exe)) "forza-launcher.exe removed"
Check (-not (Test-Path $seed)) "install_options.json removed"
Check (-not (Test-Path $start)) "Start menu shortcut removed"
Check (-not (Test-Path $desktop)) "desktop shortcut removed"
Check (-not (Test-Path $uninstKey)) "uninstall entry removed"

if ($failed.Count -gt 0) { Write-Host "`n$($failed.Count) check(s) failed"; exit 1 }
Write-Host "`nall checks passed"
exit 0
