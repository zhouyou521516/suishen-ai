@echo off
chcp 65001 >nul
title 随身 AI - Wi-Fi 连接手机
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\connect_phone.ps1" -Mode wifi
pause
