@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
title 小红书笔记采集
set "LIST=%~dp0待采集.txt"
if "%~1"=="" if not exist "%LIST%" (
    >"%LIST%" echo # 在下方粘贴小红书笔记链接，每行一条。保存后再次双击「开始采集.bat」。
    echo 已生成待采集.txt。请先添加链接并保存，再双击本脚本。
    pause
    exit /b 0
)
if not "%~1"=="" set "LIST=%~f1"
echo 请把笔记链接放进「待采集.txt」并保存，也可以将其他 TXT 拖到这个脚本上。
echo 本次只处理文件里的笔记，不读取收藏夹，不调用 AI。
echo.
call "%~dp0scripts\xhs.cmd" links "%LIST%" --export
set "RESULT=%ERRORLEVEL%"
echo.
if "%RESULT%"=="0" echo 已完成。
if "%RESULT%"=="1" echo 部分内容未核实，请查看上面的提示。
if "%RESULT%"=="2" echo 本次未能全部处理，请按上面的提示操作。
pause
exit /b %RESULT%
