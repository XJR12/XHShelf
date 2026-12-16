@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PY=%APPDATA%\uv\tools\agent-reach\Scripts\python.exe"
if not exist "%PY%" (
    echo 找不到 Agent Reach 的 Python 环境，请查看 README.md 的安装步骤。
    exit /b 2
)
"%PY%" -u "%~dp0..\src\xhs.py" %*
exit /b %errorlevel%
