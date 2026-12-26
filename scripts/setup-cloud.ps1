param(
    [string]$WorkerName = "neuro-yks-sync",
    [string]$DbName = "neuro-yks-db"
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

Write-Host "==> 1) Cloudflare giris kontrolu..." -ForegroundColor Cyan
$who = cmd /c "npx --yes wrangler whoami" 2>&1
if ($LASTEXITCODE -ne 0) {
    throw "Cloudflare girisi yok. Once 'cmd /c npx wrangler login' calistir."
}

Write-Host "==> 2) D1 veritabani olusturuluyor / bulunuyor ($DbName)..." -ForegroundColor Cyan
$createOut = (cmd /c "npx --yes wrangler d1 create $DbName" 2>&1) -join "`n"
$dbId = ""
if ($createOut -match 'database_id\s*=\s*"([0-9a-fA-F-]{36})"') {
    $dbId = $matches[1]
} else {
    $listOut = (cmd /c "npx --yes wrangler d1 list --json" 2>&1) -join "`n"
    $dbs = $listOut | ConvertFrom-Json
    $hit = $dbs | Where-Object { $_.name -eq $DbName } | Select-Object -First 1
    if ($hit) { $dbId = $hit.uuid }
}
if ([string]::IsNullOrWhiteSpace($dbId)) {
    throw "D1 database_id alinamadi. Cikti:`n$createOut"
}
Write-Host "    D1 ID: $dbId" -ForegroundColor Green

Write-Host "==> 3) D1 schema uygulaniyor..." -ForegroundColor Cyan
cmd /c "npx --yes wrangler d1 execute $DbName --remote --file=schema.sql"
if ($LASTEXITCODE -ne 0) { throw "schema.sql uygulanamadi." }

Write-Host "==> 4) worker_api/wrangler.toml hazirlaniyor (gitignore'da)..." -ForegroundColor Cyan
$workerDir = Join-Path $repoRoot "worker_api"
$tpl = Get-Content (Join-Path $workerDir "wrangler.template.toml") -Raw
$toml = $tpl.Replace("YOUR-WORKER-NAME", $WorkerName).Replace("YOUR-D1-NAME", $DbName).Replace("YOUR-D1-UUID", $dbId)
[System.IO.File]::WriteAllText((Join-Path $workerDir "wrangler.toml"), $toml, (New-Object System.Text.UTF8Encoding($false)))

# Stage Worker in pure-ASCII temp folder so paths with Turkish characters never break wrangler
$stageDir = Join-Path $env:TEMP "neuro_yks_worker_stage"
if (Test-Path $stageDir) { Remove-Item $stageDir -Recurse -Force }
New-Item -ItemType Directory -Force -Path "$stageDir\src" | Out-Null
Copy-Item "$workerDir\wrangler.toml" "$stageDir\wrangler.toml" -Force
Copy-Item "$workerDir\src\*" "$stageDir\src\" -Force

Write-Host "==> 5) Worker ilk yayin (workers.dev URL aliniyor)..." -ForegroundColor Cyan
Push-Location $stageDir
$deployOut = (cmd /c "npx --yes wrangler deploy" 2>&1) -join "`n"
Pop-Location
if ($LASTEXITCODE -ne 0) {
    throw "Worker deploy basarisiz:`n$deployOut"
}
if ($deployOut -match "(https://[a-zA-Z0-9.-]+\.workers\.dev)") {
    $syncUrl = $matches[1].TrimEnd("/")
} else {
    throw "Worker URL cikti icinde bulunamadi:`n$deployOut"
}
Write-Host "    Worker URL: $syncUrl" -ForegroundColor Green

Write-Host "==> 6) Rastgele anahtarlar uretiliyor (vault/cloud_sync.json — gitignored)..." -ForegroundColor Cyan
python "$repoRoot\app\cloud_sync.py" init --sync-url $syncUrl --d1-db $DbName --d1-id $dbId --worker-name $WorkerName
if ($LASTEXITCODE -ne 0) { throw "cloud_sync.py init basarisiz." }

Write-Host "==> 7) Worker secret'lari yukleniyor (ekrana yazdirilmaz)..." -ForegroundColor Cyan
python -c "
import json, subprocess, pathlib, os
cfg = json.loads(pathlib.Path(r'$repoRoot', 'vault', 'cloud_sync.json').read_text('utf-8'))
cwd = r'$stageDir'
for name, key in [('STUDENT_KEY', 'student_key'), ('ADMIN_KEY', 'admin_key')]:
    p = subprocess.run(['cmd', '/c', 'npx', '--yes', 'wrangler', 'secret', 'put', name], input=cfg[key], text=True, cwd=cwd, capture_output=True)
    if p.returncode != 0:
        raise RuntimeError(f'{name} yuklenemedi: {p.stderr[-200:]}')
    print(f'    {name}: OK')
"
if ($LASTEXITCODE -ne 0) { throw "Secret yukleme basarisiz." }

Write-Host "==> 8) Kisisel imzali APK derleniyor..." -ForegroundColor Cyan
python "$repoRoot\app\build_apk.py"
if ($LASTEXITCODE -ne 0) { throw "build_apk.py basarisiz." }

Write-Host "==> 9) D1 chunked seed ve ozel indirme linki hazirlaniyor..." -ForegroundColor Cyan
$prepJson = python "$repoRoot\app\prepare_d1_and_link.py"
if ($LASTEXITCODE -ne 0) { throw "prepare_d1_and_link.py basarisiz." }
$prep = $prepJson | ConvertFrom-Json

cmd /c "npx --yes wrangler d1 execute $DbName --remote --file=$($prep.sql_path)"
if ($LASTEXITCODE -ne 0) { throw "D1 seed yuklemesi basarisiz." }

if (Test-Path "$stageDir\public") { Remove-Item "$stageDir\public" -Recurse -Force }
Copy-Item "$workerDir\public" "$stageDir\public" -Recurse -Force
Push-Location $stageDir
cmd /c "npx --yes wrangler deploy"
$rc = $LASTEXITCODE
Pop-Location
if ($rc -ne 0) { throw "APK static asset deploy basarisiz." }

Remove-Item "$($prep.sql_path)" -Force -ErrorAction SilentlyContinue
Remove-Item "$stageDir\public" -Recurse -Force -ErrorAction SilentlyContinue

Write-Host ""
Write-Host "KURULUM TAMAMLANDI!" -ForegroundColor Green
Write-Host "Bulut Sync URL  : $syncUrl" -ForegroundColor Cyan
Write-Host "Ozel APK Linki  : $($prep.download_url)" -ForegroundColor Yellow
Write-Host "SHA-256         : $($prep.sha256)" -ForegroundColor Gray
Write-Host "NOT: Ozel APK linki kisisel erisim anahtari iceren APK'yi indirir; herkese acik paylasma!" -ForegroundColor Red
