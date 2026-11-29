@echo off
chcp 65001 >nul
title 随身 AI
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\connect_phone.ps1"
if errorlevel 1 pause
