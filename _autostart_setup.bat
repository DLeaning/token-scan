@echo off
chcp 65001 >nul
copy /Y "F:\Tools\token-scan\token-scan.exe" "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\TokenScan.exe" >nul
if errorlevel 1 (echo 设置失败，请截图此窗口反馈) else (echo 已开启开机自启)
pause
