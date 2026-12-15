; SPC 科研控制台 · Windows 安装程序（Inno Setup 6）
; 由 build_installer.py 调用，一般不需要手动运行。手动编译：
;   "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" /DAppVersion=0.2.0 /DSourceDir=<PyInstaller 输出的 SPC-Console 文件夹> ^
;       /DOutputDir=<输出文件夹> /DOutputName=SPC-Console-0.2.0-Windows-x64-Setup /DIconFile=<spc-console.ico> installer_windows.iss
; 本文件须保存为带 BOM 的 UTF-8（Inno Setup 据此正确读中文）。
; 安装到当前用户自己的文件夹（不需要管理员权限）；个人数据在 %USERPROFILE%\.spc-lab，卸载时保留。

#ifndef AppVersion
  #define AppVersion "0.2.0"
#endif
#ifndef SourceDir
  #define SourceDir "build-pyi\dist\SPC-Console"
#endif
#ifndef OutputDir
  #define OutputDir "build-pyi\release"
#endif
#ifndef OutputName
  #define OutputName "SPC-Console-Setup"
#endif
#define AppName "SPC 科研控制台"
#define ExeName "spc-console.exe"

[Setup]
; AppId 固定不变，以后的新版本会覆盖安装旧版本
AppId={{6C1F3B9E-5A47-4E0B-9C3D-2F8B1E7A4D10}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=SPC Research Studio
AppPublisherURL=https://github.com/xxxxasy/spc-research-studio
DefaultDirName={localappdata}\Programs\SPC-Console
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename={#OutputName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName={#AppName}
UninstallDisplayIcon={app}\{#ExeName}
CloseApplications=yes
#ifdef IconFile
SetupIconFile={#IconFile}
#endif
; 可选：代码签名（需要你自己购买的证书，见 BUILD.md）。在 Inno Setup 里配置 SignTool 后取消下一行的注释：
; SignTool=mysign

[Languages]
; 有简体中文语言文件时用中文安装界面，否则用英文
#if FileExists(AddBackslash(CompilerPath) + "Languages\ChineseSimplified.isl")
Name: "chinesesimp"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
#endif
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#ExeName}"; WorkingDir: "{app}"
Name: "{group}\卸载 {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#ExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#ExeName}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
