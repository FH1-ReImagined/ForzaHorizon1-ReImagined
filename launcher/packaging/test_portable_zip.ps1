# Checks the portable Windows zip of a release (#1012, #786) on a clean Windows machine: its name, that it
# unpacks into one folder, that this folder is the installer's payload (the same bytes as the files list
# published beside Setup) plus recomplauncher.json and portable.txt, that the launcher in it starts from a path
# with a space and a letter outside ASCII, and that its --prepare (with no game) answers as RecompLauncher
# expects: exit 2 and a "wrong-input game" line, every line in UTF-8 (exit 5 and the reason where the launcher
# refuses a data folder with such letters, #1040; a plain folder then shows the exit 2 answer). Used by the installer-test job of
# .github/workflows/release.yml and by hand on a Windows VM:
#   pwsh -File test_portable_zip.ps1 -Zip ForzaHorizon1-ReImagined-1.2.3-Windows-x64.zip `
#        -Setup ForzaHorizon1-ReImagined-Setup-1.2.3.exe -Files ForzaHorizon1-ReImagined-windows-files-1.2.3.json
# -Signature release or test (a signed build, #354): the zip's forza-launcher.exe passes verify_signature.ps1 in that
# mode and is signed with the same certificate as Setup.
# Needs PowerShell 7 (pwsh), as GitHub's Windows runners have.
param(
    [Parameter(Mandatory = $true)][string]$Zip,
    [Parameter(Mandatory = $true)][string]$Setup,
    [Parameter(Mandatory = $true)][string]$Files,
    [ValidateSet('none', 'test', 'release')][string]$Signature = 'none'
)
$ErrorActionPreference = "Stop"
$Zip = (Resolve-Path -LiteralPath $Zip).Path
$Setup = (Resolve-Path -LiteralPath $Setup).Path
$Files = (Resolve-Path -LiteralPath $Files).Path
$top = "ForzaHorizon1-ReImagined"
$failed = @()
function Check($ok, $what) {
    if ($ok) { Write-Host "ok    $what" } else { Write-Host "FAIL  $what"; $script:failed += $what }
}
# Runs a program with its output read as UTF-8 bytes, as RecompLauncher reads a setup step's output.
function Run([string]$exe, [string[]]$arguments, [hashtable]$environment = @{}) {
    $psi = [System.Diagnostics.ProcessStartInfo]::new($exe)
    foreach ($a in $arguments) { $psi.ArgumentList.Add($a) }
    foreach ($k in $environment.Keys) { $psi.Environment[$k] = $environment[$k] }
    $psi.UseShellExecute = $false
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = [System.Text.UTF8Encoding]::new($false)
    $psi.StandardErrorEncoding = [System.Text.UTF8Encoding]::new($false)
    $p = [System.Diagnostics.Process]::Start($psi)
    $p.StandardInput.Close()
    $err = $p.StandardError.ReadToEndAsync()
    $out = $p.StandardOutput.ReadToEndAsync()
    if (-not $p.WaitForExit(600000)) { $p.Kill($true); throw "$exe $($arguments -join ' ') did not end in 10 minutes" }
    $p.WaitForExit()
    return [pscustomobject]@{ Code = $p.ExitCode; Out = $out.Result; Err = $err.Result }
}

# The name: RecompLauncher's listing finds the file by it, and it carries Setup's version.
$zipName = Split-Path -Leaf $Zip
$version = if ($zipName -match '^ForzaHorizon1-ReImagined-(.+)-Windows-x64\.zip$') { $Matches[1] } else { '' }
Check ($version -ne '') "zip name $zipName is ForzaHorizon1-ReImagined-<version>-Windows-x64.zip"
Check ((Split-Path -Leaf $Setup) -eq "ForzaHorizon1-ReImagined-Setup-$version.exe") "Setup has the same version ($(Split-Path -Leaf $Setup))"

# Unpack where a path has a space and a letter outside ASCII (a player's user name can have both).
# (RUNNER_TEMP on GitHub: the user's temp folder there is an 8.3 short name, which the launcher may print long.)
$temp = if ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { [IO.Path]::GetTempPath() }
$baseName = "zip test " + [char]0x00C9 + "l" + [char]0x00E8 + "ve " + [guid]::NewGuid().ToString('N').Substring(0, 6)
$base = Join-Path $temp $baseName
New-Item -ItemType Directory -Force -Path $base | Out-Null
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::ExtractToDirectory($Zip, $base)
$tops = @(Get-ChildItem -LiteralPath $base -Force)
Check ($tops.Count -eq 1 -and $tops[0].Name -eq $top -and $tops[0].PSIsContainer) "one folder on top: $top ($($tops.Name -join ', '))"
$folder = Join-Path $base $top
$exe = Join-Path $folder "forza-launcher.exe"
Check (Test-Path -LiteralPath (Join-Path $folder "recomplauncher.json") -PathType Leaf) "recomplauncher.json at the top of the folder"
Check (Test-Path -LiteralPath (Join-Path $folder "portable.txt") -PathType Leaf) "portable.txt at the top of the folder"
Check (Test-Path -LiteralPath $exe -PathType Leaf) "forza-launcher.exe at the top of the folder"
$manifest = $null
try { $manifest = Get-Content -LiteralPath (Join-Path $folder "recomplauncher.json") -Raw -Encoding utf8 | ConvertFrom-Json } catch { }
Check ($null -ne $manifest -and $manifest.format -eq 1 -and $manifest.start.program[0] -eq 'forza-launcher.exe') "recomplauncher.json reads (format 1, starts forza-launcher.exe)"
$never = @(Get-ChildItem -LiteralPath $folder -Recurse -Force | Where-Object {
    $_.Name -in @('live_identity.txt', 'recompdata', 'install_options.json', 'unins000.exe', 'vc_redist.x64.exe') })
Check ($never.Count -eq 0) "no identity, data folder or Setup-only file in the zip ($($never.FullName -join ', '))"

# The installer's payload, the same bytes: every file of the files list Setup's release publishes, and no other
# file besides the two of RecompLauncher.
$list = Get-Content -LiteralPath $Files -Raw | ConvertFrom-Json
Check ((Get-FileHash -LiteralPath (Join-Path $folder "windows-build-manifest.json") -Algorithm SHA256).Hash -eq (Get-FileHash -LiteralPath $Files -Algorithm SHA256).Hash) "windows-build-manifest.json is the published files list"
$expected = @{}
foreach ($f in $list.files) { $expected[$f.path] = $f.sha256 }
$wrong = @()
foreach ($path in $expected.Keys) {
    $file = Join-Path $folder ($path -replace '/', '\')
    if (-not (Test-Path -LiteralPath $file -PathType Leaf) -or (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $expected[$path].ToUpperInvariant()) { $wrong += $path }
}
Check ($wrong.Count -eq 0) "all $($expected.Count) installer files are in the zip with the same SHA-256 ($(($wrong | Select-Object -First 5) -join ', '))"
$prefix = $folder.Length + 1
$extra = @(Get-ChildItem -LiteralPath $folder -Recurse -File -Force | ForEach-Object { $_.FullName.Substring($prefix).Replace('\', '/') } |
    Where-Object { -not $expected.ContainsKey($_) -and $_ -notin @('recomplauncher.json', 'portable.txt', 'windows-build-manifest.json') })
Check ($extra.Count -eq 0) "no other files in the zip ($(($extra | Select-Object -First 5) -join ', '))"

if ($Signature -ne 'none' -and (Test-Path -LiteralPath $exe)) {
    & (Join-Path $PSScriptRoot "verify_signature.ps1") -Mode $Signature $exe
    Check ($LASTEXITCODE -eq 0) "the zip's forza-launcher.exe is signed ($Signature)"
    $mine = (Get-AuthenticodeSignature -LiteralPath $exe).SignerCertificate
    $setupSigner = (Get-AuthenticodeSignature -LiteralPath $Setup).SignerCertificate
    Check ($null -ne $mine -and $null -ne $setupSigner -and $mine.Thumbprint -eq $setupSigner.Thumbprint) "the zip's launcher and Setup have the same signer ($($mine.Thumbprint))"
}

if (Test-Path -LiteralPath $exe) {
    $v = Run $exe @('--version')
    Write-Host "forza-launcher --version -> $($v.Out.Trim())"
    Check ($v.Code -eq 0 -and $v.Out.Trim() -eq $version) "--version from the unpacked folder prints $version (exit $($v.Code))"

    # --prepare with no game, through a pipe: exit 2 and a "wrong-input game" line, read as UTF-8. The data
    # folder's name has letters outside ASCII and outside the ANSI code page, so a line in any other encoding
    # shows as a replacement character here. A launcher that refuses such a data folder (#1040: where the build
    # tools cannot read its path) answers with exit 5 and that reason instead, also in UTF-8 and naming the
    # folder; the run in a plain folder then shows the exit 2 answer.
    $dataName = "data " + [char]0x00F1 + [char]0x0103 + [char]0x0437
    $data = Join-Path $base $dataName
    $plain = Join-Path ([System.IO.Path]::GetTempPath()) ("fh1-zip-plain-" + [guid]::NewGuid().ToString('N').Substring(0, 6))
    $runs = @(
        @{ What = "--prepare --data"; Args = @('--prepare', "--data=$data"); Env = @{}; Data = $data; Mark = $dataName },
        @{ What = "--prepare --data (a plain folder)"; Args = @('--prepare', "--data=$plain"); Env = @{}; Data = $plain; Mark = (Split-Path -Leaf $plain); Plain = $true },
        # as RecompLauncher runs it: the variables it sets, its arguments without a copy (keeps_copy), and the
        # data folder next to the launcher
        @{ What = "--prepare as RecompLauncher runs it"; Args = @('--prepare'); Data = (Join-Path $folder 'recompdata'); Mark = $baseName
           Env = @{ RECOMPLAUNCHER = '1'; RECOMPLAUNCHER_VERSION = 'test'; RECOMPLAUNCHER_DATA = (Join-Path $folder 'recompdata')
                    TEMP = (Join-Path $folder '.recomplauncher-tmp'); TMP = (Join-Path $folder '.recomplauncher-tmp') } }
    )
    foreach ($r in $runs) {
        if ($r.Env.TEMP) { New-Item -ItemType Directory -Force -Path $r.Env.TEMP | Out-Null }
        if ($r.Env.RECOMPLAUNCHER_DATA) { New-Item -ItemType Directory -Force -Path $r.Env.RECOMPLAUNCHER_DATA | Out-Null }
        $p = Run $exe $r.Args $r.Env
        $all = $p.Out + $p.Err
        Write-Host "--- $($r.What): exit $($p.Code)"
        Write-Host $all
        $lines = @($p.Out -split "`r?`n" | Where-Object { $_ -ne '' })
        $refused = (-not $r.Plain) -and $p.Code -eq 5 -and $all.Contains('cannot be used: its path has characters that the build tools cannot read')
        if ($refused) {
            Check $true "$($r.What) is refused for the letters in its path (exit 5, #1040)"
        } else {
            Check ($p.Code -eq 2) "$($r.What) with no game exits with 2 (was $($p.Code))"
            Check (@($lines | Where-Object { $_ -match '^wrong-input game \S' }).Count -eq 1) "$($r.What) prints one 'wrong-input game <reason>' line"
            Check ($lines.Count -ge 2 -and $lines[-2] -match '^wrong-input game ' -and $lines[-1] -eq ($lines[-2] -replace '^wrong-input game ', '')) "$($r.What) ends with the wrong-input line, then the reason"
        }
        Check (-not $all.Contains([char]0xFFFD)) "$($r.What) prints valid UTF-8 only"
        Check ($p.Out.Contains($r.Mark)) "$($r.What) names its data folder, letters outside ASCII included ($($r.Mark))"
        Check (-not (Test-Path -LiteralPath (Join-Path $r.Data 'prepared.json'))) "$($r.What) leaves no prepared.json"
    }
}

Remove-Item -LiteralPath $base -Recurse -Force -ErrorAction SilentlyContinue
if ($plain) { Remove-Item -LiteralPath $plain -Recurse -Force -ErrorAction SilentlyContinue }
if ($failed.Count -gt 0) { Write-Host "`n$($failed.Count) check(s) failed"; exit 1 }
Write-Host "`nall checks passed"
exit 0
