@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

rem 选择 Python：优先 py 启动器 3.10（避免 PATH 里 MSYS2 Python 的证书/打包问题）
set "PY=py -3.10"
where py >nul 2>&1
if errorlevel 1 set "PY=D:\install\Python\Python310\python.exe"
echo [info] Python: %PY%

rem 确保 PyInstaller 已安装
%PY% -m PyInstaller --version >nul 2>&1
if errorlevel 1 echo [info] 未检测到 PyInstaller，开始安装...
if errorlevel 1 %PY% -m pip install pyinstaller

echo [1/3] 生成图标 icon.ico ...
%PY% make_icon.py

echo [2/3] PyInstaller 打包 ...
%PY% -m PyInstaller build.spec --clean --noconfirm
if errorlevel 1 goto fail

echo [3/3] 复制到根目录并清理中间产物 ...
%PY% -c "import shutil; shutil.rmtree('_internal', ignore_errors=True); shutil.copy2(r'dist\token-scan\token-scan.exe', 'token-scan.exe'); shutil.copytree(r'dist\token-scan\_internal', '_internal', dirs_exist_ok=True); print('copy ok')"
if errorlevel 1 goto fail
rmdir /S /Q build 2>nul
rmdir /S /Q dist 2>nul

echo.
echo [ok] 完成: %~dp0token-scan.exe
pause
exit /b 0

:fail
echo [error] 打包失败，请查看上方日志
pause
exit /b 1
