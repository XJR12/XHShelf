@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
title XHShelf
set "PROFILE_FILE=%~dp0data\private\profile.txt"
if not exist "%PROFILE_FILE%" (
    echo 请先按 docs\usage.md 设置 data\private\profile.txt。不会读取登录账号的收藏。
    pause
    exit /b 2
)
echo 只更新收藏链接清单，不打开笔记详情，不调用模型。
call "%~dp0scripts\xhs.cmd" sync --profile "%PROFILE_FILE%" --all-visible --list-only
set "RESULT=%ERRORLEVEL%"
if "%RESULT%"=="0" echo 可见链接已保存。需要采集详情时请运行「同步收藏.bat」。
if "%RESULT%"=="1" echo 可见链接已保存，数量未核实。请勿分享带参数的私人清单。
if "%RESULT%"=="2" echo 已暂停，请查看上方提示。
pause
exit /b %RESULT%
