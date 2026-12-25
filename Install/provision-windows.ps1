# Afterglow Host — Windows Per-User Dependency Provisioner
# Runs during Afterglow-Setup-x64.exe installation or manual repair.
# Provisions an isolated Python environment, installs locked dependencies and
# Playwright Chromium, verifies FFmpeg codecs, and runs C.companion preflight.
param(
    [Parameter(Mandatory=$true)][string]$InstallDir,
    [switch]$Repair
)

$ErrorActionPreference = "Stop"
Set-Location $InstallDir

$LogDir = Join-Path $env:LOCALAPPDATA "Afterglow\logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$LogFile = Join-Path $LogDir "install-provision.log"

function Write-Step([string]$Msg) {
    $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $Msg"
    Write-Output $line
    Add-Content -Path $LogFile -Value $line
}

function Find-Python310Plus {
    $bundled = Join-Path $InstallDir "python-runtime\python.exe"
    if (Test-Path $bundled) { return $bundled }
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        foreach ($cmd in @("py", "python", "python3")) {
            $found = Get-Command $cmd -ErrorAction SilentlyContinue
            if (-not $found) { continue }
            if ($found.Source -like "*\Microsoft\WindowsApps\*") { continue }
            $args = if ($cmd -eq "py") { @("-3", "-c", "import sys; print(sys.executable) if sys.version_info >= (3,10) else sys.exit(1)") }
                    else { @("-c", "import sys; print(sys.executable) if sys.version_info >= (3,10) else sys.exit(1)") }
            try {
                $out = & $found.Source @args 2>$null
                if ($LASTEXITCODE -eq 0 -and $out -and (Test-Path $out.Trim())) {
                    return $out.Trim()
                }
            } catch {
                continue
            }
        }
    } finally {
        $ErrorActionPreference = $prevPref
    }
    return $null
}

Write-Step "Starting Afterglow Windows provisioning in $InstallDir (Repair=$Repair)"

$PyExe = Find-Python310Plus
if (-not $PyExe) {
    Write-Step "ERROR: Python 3.10+ not found. Stage a managed CPython 3.11 runtime in python-runtime\ before building the installer, or install Python 3.10+."
    exit 1
}
Write-Step "Using Python runtime: $PyExe"

$VenvDir = Join-Path $InstallDir ".venv"
$VenvPy = Join-Path $VenvDir "Scripts\python.exe"
if ($Repair -and (Test-Path $VenvDir)) {
    Write-Step "Repair requested: recreating isolated .venv"
    Remove-Item -Recurse -Force $VenvDir
}
if (-not (Test-Path $VenvPy)) {
    Write-Step "Creating isolated Python environment..."
    & $PyExe -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) { throw "Failed to create .venv" }
}

Write-Step "Installing locked Python dependencies..."
& $VenvPy -m pip install --disable-pip-version-check --upgrade pip | Out-Null
& $VenvPy -m pip install --disable-pip-version-check -r (Join-Path $InstallDir "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed" }

Write-Step "Installing matching Playwright Chromium revision..."
& $VenvPy -m playwright install chromium
if ($LASTEXITCODE -ne 0) { throw "Playwright Chromium install failed" }

Write-Step "Running Afterglow capability preflight (Python, imports, Chromium, Keyring, FFmpeg codecs)..."
$prevPref = $ErrorActionPreference
$ErrorActionPreference = "Continue"
try {
    $pf = & $VenvPy -m C.companion preflight 2>&1
    $pfCode = $LASTEXITCODE
} finally {
    $ErrorActionPreference = $prevPref
}
$pf | ForEach-Object { Add-Content -Path $LogFile -Value $_ }
if ($pfCode -ne 0) {
    Write-Step "ERROR: Preflight reported missing capabilities (see $LogFile). Install FFmpeg with H.264/AAC/VP8/Opus or bundle bin\ffmpeg.exe."
    exit 2
}
Write-Step "Provisioning complete — all capability checks passed."
exit 0
