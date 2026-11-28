# openlive installer for Windows. Nothing needs to be installed first. In PowerShell:
#   irm https://raw.githubusercontent.com/xlydevs/openlive/main/install.ps1 | iex
# It installs uv (a single program that brings its own Python), then openlive, then mpv if it's missing,
# behind one progress bar. What each step prints is kept and shown only if something fails.
# Uninstall with: uv tool uninstall openlive

# "Continue": in Windows PowerShell 5, "Stop" turns any text a program writes to stderr into a fatal error
$ErrorActionPreference = "Continue"
$src = "https://github.com/xlydevs/openlive/archive/refs/heads/main.zip"

function Warn($msg) { Write-Host "==> $msg" -ForegroundColor Red }
function Have($name) { [bool](Get-Command $name -ErrorAction SilentlyContinue) }

$script:p = 0
$interactive = -not [Console]::IsOutputRedirected
$full = [string][char]0x2588; $empty = [string][char]0x2591  # block characters, kept out of the file as text

function Draw($label) {
    if (-not $interactive) { return }
    $n = [int][math]::Floor($script:p * 28 / 100)
    $line = "  " + ($full * $n) + ($empty * (28 - $n)) + (" {0,3}%  " -f $script:p) + $label
    [Console]::Write("`r" + $line.PadRight([Console]::WindowWidth - 1))
}

# Run a script block as a background job while the bar creeps towards $end (slower near it, since installers
# don't say how far along they are). The block returns its output, then its exit code last.
function Step($end, $slow, $label, [scriptblock]$block) {
    if (-not $interactive) { Write-Host "==> $label" }
    $job = Start-Job -ScriptBlock $block -ArgumentList $env:Path, $src
    $acc = 0
    while ($job.State -eq "Running") {
        $left = $end - 1 - $script:p
        if ($left -gt 0) { $acc += $left; if ($acc -ge $slow) { $script:p++; $acc = 0 } }
        Draw $label
        Start-Sleep -Milliseconds 200
    }
    $out = @(Receive-Job $job 2>&1)
    Remove-Job $job -Force
    $script:p = $end; Draw $label
    $code = if ($out.Count) { $out[-1] } else { 1 }
    $script:log = ($out | Select-Object -SkipLast 1 | Out-String)
    return ($code -eq 0)
}

function Fail($msg) {
    if ($interactive) { Write-Host "" }
    Write-Host (($script:log -split "`n" | Select-Object -Last 25) -join "`n")
    Warn $msg
}

# 1. uv
if (-not (Have "uv")) {
    $ok = Step 20 30 "Installing uv..." {
        param($path, $src)
        $env:Path = $path
        powershell -NoProfile -ExecutionPolicy ByPass -Command "irm https://astral.sh/uv/install.ps1 | iex" 2>&1 | Out-String
        $LASTEXITCODE
    }
    if (-not $ok) { Fail "Couldn't install uv."; return }
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
}

# 2. openlive
$mpvPaths = @(
    "$env:ProgramFiles\MPV Player\mpv.exe",
    "$env:ProgramFiles\WinGet\Links\mpv.exe",
    "$env:LOCALAPPDATA\Microsoft\WinGet\Links\mpv.exe",
    "$env:LOCALAPPDATA\Programs\mpv\mpv.exe",
    "$env:ProgramFiles\mpv\mpv.exe",
    "$env:USERPROFILE\scoop\shims\mpv.exe"
)
$hasMpv = (Have "mpv") -or [bool]($mpvPaths | Where-Object { Test-Path $_ })
$wingetMpv = (-not $hasMpv) -and (Have "winget")
$olEnd = if ($wingetMpv) { 60 } else { 100 }

$ok = Step $olEnd 60 "Installing openlive..." {
    param($path, $src)
    $env:Path = $path
    uv tool install --force --python 3.12 --refresh-package openlive --reinstall-package openlive "openlive @ $src" 2>&1 | Out-String
    $LASTEXITCODE
}
if (-not $ok) { Fail "openlive couldn't be installed (see the lines above)."; return }
try { uv tool update-shell *> $null } catch { }

# 3. mpv, the video player openlive sets up for rewind and chat
$mpvOk = $hasMpv
if ($wingetMpv) {
    $mpvOk = Step 100 150 "Installing mpv..." {
        param($path, $src)
        $env:Path = $path
        winget install --id shinchiro.mpv --exact --source winget --accept-package-agreements --accept-source-agreements 2>&1 | Out-String
        # "already installed" and "no newer version" mean mpv is there
        if (@(-1978335189, -1978335135) -contains $LASTEXITCODE) { 0 } else { $LASTEXITCODE }
    }
}

if ($interactive) { $script:p = 100; Draw "Done"; Write-Host "" }
if (-not $mpvOk) {
    if ($wingetMpv) { Warn "Couldn't install mpv. Try later: winget install --id shinchiro.mpv --exact" }
    else { Warn "openlive plays streams in mpv. Install it from https://mpv.io/installation/" }
}
Write-Host "==> openlive is installed. Open a new terminal and run: openlive  (just looking? openlive --demo)" -ForegroundColor Yellow
