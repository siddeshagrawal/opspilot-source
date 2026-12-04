param([ValidateSet("demo", "live")][string]$Mode = "demo", [ValidateSet("dry_run", "github")][string]$ExecutionMode = "dry_run")
$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $projectRoot
try {
    & "$projectRoot\.venv\Scripts\python.exe" -m scripts.launch --mode $Mode --execution-mode $ExecutionMode
} finally {
    Pop-Location
}
