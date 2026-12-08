@echo off
rem Works from Command Prompt, PowerShell and Git Bash:  servers up | servers down | servers status
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0servers.ps1" %*
