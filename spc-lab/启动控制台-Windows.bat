@echo off
rem SPC 科研控制台（Windows 双击运行）
rem 第一次会在 spc-lab\.venv 建一个独立的 Python 环境并装好 numpy，之后直接启动。
rem 需要 Python 3.10 或更新版本：https://www.python.org/downloads/windows/ （安装时勾选 Add python.exe to PATH）
chcp 65001 >nul
cd /d "%~dp0"

set "PYBASE="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PYBASE=py -3"
if not defined PYBASE (
  python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PYBASE=python"
)
if not defined PYBASE (
  echo 没有找到 Python 3.10 或更新的版本。请从 https://www.python.org/downloads/windows/ 安装后再双击本文件。
  goto fail
)

if not exist ".venv\Scripts\python.exe" (
  echo 首次运行：创建独立的 Python 环境……
  %PYBASE% -m venv .venv || goto fail
)
".venv\Scripts\python.exe" -c "import numpy" >nul 2>nul
if errorlevel 1 (
  echo 安装 numpy，首次需要一两分钟……
  ".venv\Scripts\python.exe" -m pip install "numpy>=1.26" || goto fail
)

echo 启动 SPC 科研控制台（只在本机运行，数据不会上传）
".venv\Scripts\python.exe" -m spc_lab.studio %*
if errorlevel 1 goto fail
goto end

:fail
echo.
echo 控制台没能启动，请把上面的内容复制下来寻求帮助。
pause
:end
