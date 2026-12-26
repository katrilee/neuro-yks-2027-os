param(
    [string]$Changelog = "Hata düzeltmeleri ve iyileştirmeler.",
    [string]$VersionName = "",
    [switch]$NoBump,
    [switch]$DeployCloud,
    [switch]$UploadGitHub
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

$versionFile = Join-Path $repoRoot "mobile_apk\app\version.properties"
$props = @{}
Get-Content $versionFile -Encoding UTF8 | ForEach-Object {
    if ($_ -match "^\s*([^#=]+?)\s*=\s*(.+?)\s*$") {
        $props[$matches[1]] = $matches[2]
    }
}

$curCode = [int]$props["VERSION_CODE"]
$curName = $props["VERSION_NAME"]
$releaseRepo = $props["GITHUB_RELEASE_REPO"]

if (-not $NoBump) {
    $nextCode = $curCode + 1
    if ([string]::IsNullOrWhiteSpace($VersionName)) {
        if ($curName -match "^(\d+)\.(\d+)\.(\d+)$") {
            $nextName = "$($matches[1]).$($matches[2]).$([int]$matches[3] + 1)"
        } else {
            $nextName = "1.2.$nextCode"
        }
    } else {
        $nextName = $VersionName.Trim().TrimStart("v", "V")
    }
} else {
    $nextCode = $curCode
    $nextName = if ([string]::IsNullOrWhiteSpace($VersionName)) { $curName } else { $VersionName.Trim().TrimStart("v", "V") }
}

Write-Host "==> Hedef surum: v$nextName (versionCode=$nextCode)" -ForegroundColor Cyan

$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$versionText = @(
    "VERSION_CODE=$nextCode"
    "VERSION_NAME=$nextName"
    "GITHUB_RELEASE_REPO=$releaseRepo"
) -join "`n"
[System.IO.File]::WriteAllText($versionFile, $versionText + "`n", $utf8NoBom)

Write-Host "==> Unit testler calistiriliyor..." -ForegroundColor Cyan
python "$repoRoot\tests\test_mobile_sync.py"
if ($LASTEXITCODE -ne 0) { throw "test_mobile_sync.py basarisiz!" }

Write-Host "==> Imzali NEURO-YKS-27.apk derleniyor..." -ForegroundColor Cyan
python "$repoRoot\app\build_apk.py"
if ($LASTEXITCODE -ne 0) { throw "build_apk.py basarisiz!" }

$apkSrc = Join-Path $repoRoot "NEURO-YKS-27.apk"
$sha256 = (Get-FileHash -Path $apkSrc -Algorithm SHA256).Hash.ToLowerInvariant()
Write-Host "==> APK Hazir : $apkSrc" -ForegroundColor Green
Write-Host "==> SHA-256   : $sha256" -ForegroundColor Green

if ($DeployCloud) {
    if (-not (Test-Path "$repoRoot\vault\cloud_sync.json") -or -not (Test-Path "$repoRoot\worker_api\wrangler.toml")) {
        throw "Once scripts/setup-cloud.ps1 calistir!"
    }
    Write-Host "==> Ozel Workers OTA linki ve D1 /api/sync/release guncelleniyor..." -ForegroundColor Cyan
    $prep = (python "$repoRoot\app\prepare_d1_and_link.py" --changelog $Changelog) | ConvertFrom-Json
    $cfg = Get-Content "$repoRoot\vault\cloud_sync.json" -Raw | ConvertFrom-Json
    cmd /c "npx --yes wrangler d1 execute $($cfg.d1_database) --remote --file=$($prep.sql_path)"
    if ($LASTEXITCODE -ne 0) { throw "D1 guncelleme basarisiz." }

    $stageDir = Join-Path $env:TEMP "neuro_yks_worker_stage"
    if (Test-Path $stageDir) { Remove-Item $stageDir -Recurse -Force }
    New-Item -ItemType Directory -Force -Path "$stageDir\src" | Out-Null
    Copy-Item "$repoRoot\worker_api\wrangler.toml" "$stageDir\wrangler.toml" -Force
    Copy-Item "$repoRoot\worker_api\src\*" "$stageDir\src\" -Force
    Copy-Item "$repoRoot\worker_api\public" "$stageDir\public" -Recurse -Force
    Push-Location $stageDir
    cmd /c "npx --yes wrangler deploy"
    $rc = $LASTEXITCODE
    Pop-Location
    if ($rc -ne 0) { throw "Worker deploy basarisiz." }
    Remove-Item "$($prep.sql_path)" -Force -ErrorAction SilentlyContinue
    Remove-Item "$stageDir\public" -Recurse -Force -ErrorAction SilentlyContinue
    Write-Host "==> OTA YAYIN TAMAM: $($prep.download_url)" -ForegroundColor Yellow
}

if ($UploadGitHub) {
    if ([string]::IsNullOrWhiteSpace($releaseRepo)) {
        throw "GITHUB_RELEASE_REPO bos. mobile_apk/app/version.properties icine 'kullanici/repo' yaz (PRIVATE repo onerilir!)."
    }
    $distDir = Join-Path $repoRoot "build\release_dist"
    New-Item -ItemType Directory -Force -Path $distDir | Out-Null
    $apkFileName = "NEURO-YKS-27-v$nextName.apk"
    $apkDst = Join-Path $distDir $apkFileName
    Copy-Item $apkSrc $apkDst -Force
    $tag = "v$nextName"
    $downloadUrl = "https://github.com/$releaseRepo/releases/download/$tag/$apkFileName"
    $metaPath = Join-Path $distDir "release-meta.json"
    $metaObj = [ordered]@{
        versionCode    = $nextCode
        versionName    = $nextName
        changelog      = $Changelog
        apkDownloadUrl = $downloadUrl
        sha256Hex      = $sha256
    }
    [System.IO.File]::WriteAllText($metaPath, ($metaObj | ConvertTo-Json -Depth 4) + "`n", $utf8NoBom)
    $notes = "$Changelog`n`nVERSION_CODE: $nextCode`nSHA256: $sha256"
    $ghExe = if (Test-Path "C:\Program Files\GitHub CLI\gh.exe") { "C:\Program Files\GitHub CLI\gh.exe" } else { "gh" }
    Write-Host "UYARI: Kisisel anahtar gomulu APK'yi YALNIZCA PRIVATE GitHub reposuna yukleyin!" -ForegroundColor Yellow
    & $ghExe release create $tag $apkDst $metaPath --repo $releaseRepo --title "NEURO-YKS 27 $tag" --notes $notes --latest
    if ($LASTEXITCODE -ne 0) { throw "gh release create basarisiz." }
}
