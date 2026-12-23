# 制作 Windows 桌面快捷方式：SPC 科研控制台（由 build_windows.bat 调用）
# 1. 找到装好 numpy 的 Python（优先 spc-lab\.venv，用不弹黑窗口的 pythonw.exe）
# 2. 生成图标 dist\spc-console.ico
# 3. 写备用启动文件 dist\启动 SPC 科研控制台.bat 和 dist\停止 SPC 科研控制台.bat
# 4. 在桌面和开始菜单放快捷方式
$ErrorActionPreference = 'Stop'
$DesktopDir = $PSScriptRoot
$Repo = Split-Path $DesktopDir -Parent
$Lab = Join-Path $Repo 'spc-lab'
$App = Join-Path $DesktopDir 'app.py'
$Dist = Join-Path $DesktopDir 'dist'
New-Item -ItemType Directory -Force -Path $Dist | Out-Null

function Test-Python($exe) {
  if (-not $exe -or -not (Test-Path $exe)) { return $false }
  & $exe -c "import sys, numpy; sys.exit(0 if sys.version_info >= (3, 10) else 1)" 2>$null | Out-Null
  return ($LASTEXITCODE -eq 0)
}

$Python = $null
$Venv = Join-Path $Lab '.venv\Scripts\python.exe'
if (Test-Python $Venv) { $Python = $Venv }
if (-not $Python) {
  foreach ($name in @('python.exe', 'python3.exe')) {
    $cmd = Get-Command $name -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -notlike '*WindowsApps*' -and (Test-Python $cmd.Source)) { $Python = $cmd.Source; break }
  }
}
if (-not $Python) {
  Write-Host '还没有准备好 Python 环境。请先双击 spc-lab\启动控制台-Windows.bat（它会建好环境并装好 numpy），再运行本文件。'
  exit 1
}
$PythonW = Join-Path (Split-Path $Python -Parent) 'pythonw.exe'
if (-not (Test-Path $PythonW)) { $PythonW = $Python }
Write-Host "使用 Python：$Python"

$Icon = Join-Path $Dist 'spc-console.ico'
& $Python (Join-Path $DesktopDir 'make_icon.py') --ico $Icon | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Host '提示：图标生成失败，快捷方式将使用默认图标。'; $Icon = $PythonW }

# 备用启动文件（不想用快捷方式时可以直接双击它）
$Bat = Join-Path $Dist '启动 SPC 科研控制台.bat'
$BatText = "@echo off`r`nchcp 65001 >nul`r`nstart `"`" `"$PythonW`" `"$App`"`r`n"
[System.IO.File]::WriteAllText($Bat, $BatText, (New-Object System.Text.UTF8Encoding $false))
# 用浏览器打开时控制台在后台运行；双击这个文件可以关掉它
$StopBat = Join-Path $Dist '停止 SPC 科研控制台.bat'
$StopText = "@echo off`r`nchcp 65001 >nul`r`n`"$Python`" `"$App`" --stop`r`npause`r`n"
[System.IO.File]::WriteAllText($StopBat, $StopText, (New-Object System.Text.UTF8Encoding $false))

$Shell = New-Object -ComObject WScript.Shell
$Targets = @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))
foreach ($dir in $Targets) {
  if (-not $dir -or -not (Test-Path $dir)) { continue }
  $Link = $Shell.CreateShortcut((Join-Path $dir 'SPC 科研控制台.lnk'))
  $Link.TargetPath = $PythonW
  $Link.Arguments = "`"$App`""
  $Link.WorkingDirectory = $Lab
  $Link.IconLocation = "$Icon,0"
  $Link.Description = 'SPC 科研控制台（本机运行）'
  $Link.Save()
  Write-Host "已放好快捷方式：$(Join-Path $dir 'SPC 科研控制台.lnk')"
}
Write-Host ''
Write-Host '完成。以后双击桌面上的“SPC 科研控制台”即可打开。'
Write-Host '如果 Windows 弹出“Windows 已保护你的电脑”，点“更多信息”→“仍要运行”。'
Write-Host '挪动了仓库文件夹后，请重新运行 build_windows.bat。'
