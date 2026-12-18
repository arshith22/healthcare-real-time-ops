$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$py = $null
foreach ($candidate in @("python3.15", "py", "python3", "python")) {
    $cmd = Get-Command $candidate -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -notlike "*WindowsApps*") {
        $py = $cmd.Source
        break
    }
}

if (-not $py) {
    $fallback = Join-Path $env:USERPROFILE ".local\bin\python3.15.exe"
    if (Test-Path $fallback) { $py = $fallback }
}

if (-not $py) {
    Write-Error "Python 3.10+ was not found in PATH."
    exit 1
}

& $py app.py --open @args
