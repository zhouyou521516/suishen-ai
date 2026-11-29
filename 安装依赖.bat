@echo off
chcp 65001 >nul
title 安装随身 AI 依赖
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\install_dependencies.ps1"
pause
