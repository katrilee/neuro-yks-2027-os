@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================
echo   NEURO-YKS 27 — Android APK Derleyici (Offline-First)
echo ============================================================
python app\build_apk.py
if errorlevel 1 (
  echo HATA: APK derlenemedi!
  pause
  exit /b 1
)
echo.
echo Hazir: NEURO-YKS-27.apk (bu klasorde)
echo Telefonuna USB/WhatsApp/Drive ile atip kurabilirsin.
echo Ayni Wi-Fi aginda PC sunucusu aciksa otomatik esitlenir.
pause
