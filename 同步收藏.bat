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
set "AI="
if not exist "%~dp0data\private\collection-links.json" (
    echo 请先运行「保存收藏链接.bat」，再分批采集详情。
    pause
    exit /b 2
)
if "%XHSHELF_AUTO_SUMMARY%"=="1" (
    echo 已选择向配置的模型发送本批新入库的图文材料。
    set "AI=--summarize"
)
set "BATCH=--batch 5"
if "%XHSHELF_ALL_VISIBLE%"=="1" (
    set "BATCH="
    echo 处理上次清单内所有未入库图文。遇登录、验证或限流时暂停。
) else (
    echo 只读本地清单，跳过视频和已有笔记，本次最多新增 5 篇。
)
call "%~dp0scripts\xhs.cmd" sync --profile "%PROFILE_FILE%" --from-list --new-only --skip-videos %BATCH% --export %AI%
set "RESULT=%ERRORLEVEL%"
if "%RESULT%"=="1" echo 目录或笔记覆盖未核实，请查看采集结果。
if "%RESULT%"=="2" echo 已暂停，请查看上方提示。
if exist "%~dp0data\精读书架.html" echo 离线阅读：data\精读书架.html
pause
exit /b %RESULT%
