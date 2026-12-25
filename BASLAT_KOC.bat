@echo off
chcp 65001 >nul
title NEURO-YKS 2027 OS
cd /d "%~dp0"
echo ============================================================
echo   NEURO-YKS 2027 OS baslatiliyor... (http://127.0.0.1:8727)
echo ============================================================
python "%~dp0app\server.py"
pause
