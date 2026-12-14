@echo off
rem 制作 Windows 桌面快捷方式“SPC 科研控制台”（双击运行本文件）。
rem 真正的工作在 build_windows.ps1 里完成：找到 Python、生成图标、在桌面和开始菜单放快捷方式。
rem 请先双击一次 spc-lab\启动控制台-Windows.bat，让它建好 spc-lab\.venv 并装好 numpy。
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_windows.ps1"
if errorlevel 1 (
  echo.
  echo 没有做成，请把上面的内容复制下来寻求帮助。
)
echo.
pause
