@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
echo 请在专用浏览器中自行登录小红书。这个窗口不会启动采集。
set "REACH=%USERPROFILE%\.local\bin\agent-reach.exe"
if not exist "%REACH%" set "REACH=agent-reach"
"%REACH%" login xiaohongshu
if errorlevel 1 echo 请先按 README.md 检查安装和渠道配置。
pause
