$ErrorActionPreference = "Stop"
$env:PYTHONHASHSEED = "0"
$env:PYTHONUTF8 = "1"
Push-Location -LiteralPath $PSScriptRoot
try {
    & python -B run_suite.py @args
    $code = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $code
