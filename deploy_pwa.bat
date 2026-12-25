@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [1/2] NEURO-YKS 2027 statik PWA paketi hazirlaniyor...
python app\build_pwa.py
if errorlevel 1 (
  echo HATA: PWA derlenemedi!
  pause
  exit /b 1
)
echo.
echo [2/2] Cloudflare Pages uzerine yukleniyor (ilk seferde tarayicida ucretsiz giris acilir)...
npx --yes wrangler pages deploy dist_pwa --project-name neuro-yks-2027
echo.
echo Tamamlandi! Yukaridaki https://*.pages.dev linkini telefon/tablette acip "Ana Ekrana Ekle" diyebilirsin.
pause
