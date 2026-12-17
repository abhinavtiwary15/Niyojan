<#
.SYNOPSIS
Unified local verification entry point for Niyojan (contracts, frontend, backend, DynamoDB Local, Playwright).
.PARAMETER RequireDb
Fail (instead of skipping) if DynamoDB Local is unreachable or any DB integration test is skipped.
.PARAMETER SkipBrowser
Skip Playwright browser E2E tests.
#>
[CmdletBinding()]
param(
    [switch]$RequireDb,
    [switch]$SkipBrowser
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

$Python = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    throw "Virtual environment Python not found at $Python. Create .venv and install backend\requirements-dev.txt first."
}

if ($RequireDb) {
    $env:NIYOJAN_REQUIRE_DB = "1"
    if (-not $env:DYNAMODB_LOCAL_ENDPOINT) {
        $env:DYNAMODB_LOCAL_ENDPOINT = "http://127.0.0.1:8000"
    }
    Write-Host "==> NIYOJAN_REQUIRE_DB=1 (endpoint: $env:DYNAMODB_LOCAL_ENDPOINT)" -ForegroundColor Cyan
}

Write-Host "==> [1/4] Contracts: generate, lint OpenAPI, validate fixtures" -ForegroundColor Cyan
Push-Location (Join-Path $RepoRoot "contracts")
try {
    npm run check
    if ($LASTEXITCODE -ne 0) { throw "contracts npm run check failed" }
}
finally {
    Pop-Location
}

if (Test-Path (Join-Path $RepoRoot ".git")) {
    git diff --exit-code -- contracts/generated/api.ts
    if ($LASTEXITCODE -ne 0) {
        throw "Generated type drift detected in contracts/generated/api.ts"
    }
}

Write-Host "==> [2/4] Frontend: typecheck, lint, unit tests, build" -ForegroundColor Cyan
Push-Location (Join-Path $RepoRoot "web")
try {
    npm run typecheck
    if ($LASTEXITCODE -ne 0) { throw "web typecheck failed" }
    npm run lint
    if ($LASTEXITCODE -ne 0) { throw "web lint failed" }
    node --test src/i18n/messages.test.ts src/features/export/exportReport.test.ts src/features/export/exportLoader.test.ts
    if ($LASTEXITCODE -ne 0) { throw "web node --test failed" }
    npm run build
    if ($LASTEXITCODE -ne 0) { throw "web build failed" }
}
finally {
    Pop-Location
}

Write-Host "==> [3/4] Backend, contract, and integration pytest suite" -ForegroundColor Cyan
if ($RequireDb) {
    & $Python -m pytest tests/integration/test_dynamodb_local.py -v
    if ($LASTEXITCODE -ne 0) { throw "DynamoDB Local integration tests failed" }
}

if ($SkipBrowser) {
    & $Python -m pytest -m "not browser" -v
} else {
    & $Python -m pytest -v
}
if ($LASTEXITCODE -ne 0) { throw "pytest failed" }

Write-Host "==> [4/4] Infra template YAML validation" -ForegroundColor Cyan
& $Python -c "import yaml
class CFNLoader(yaml.SafeLoader): pass
for t in ['Ref','Sub','GetAtt','If','Not','Equals','And','Or','Join','Select','Split','FindInMap','Base64','GetAZs','ImportValue']:
    CFNLoader.add_constructor('!' + t, lambda l, n: l.construct_scalar(n) if isinstance(n, yaml.ScalarNode) else l.construct_sequence(n) if isinstance(n, yaml.SequenceNode) else l.construct_mapping(n))
yaml.load(open('infra/template.yaml', encoding='utf-8'), Loader=CFNLoader)
print('infra/template.yaml YAML OK')"
if ($LASTEXITCODE -ne 0) { throw "infra/template.yaml validation failed" }

Write-Host "==> Verification complete." -ForegroundColor Green
