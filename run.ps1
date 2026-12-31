$ErrorActionPreference = "Stop"
$env:PYTHONHASHSEED = "0"
$env:PYTHONUTF8 = "1"
Push-Location -LiteralPath $PSScriptRoot
try {
    if (!(Test-Path run_suite.py)) { throw "Run python prepare.py ../study and cd ../study first" }
    & python -B run_suite.py @args
    $code = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $code
