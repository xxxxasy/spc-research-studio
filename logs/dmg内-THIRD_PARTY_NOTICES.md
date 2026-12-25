# 第三方组件声明 / Third-party notices

SPC 科研控制台的桌面安装包（macOS 的 .dmg、Windows 的 Setup.exe 和免安装 zip）里带有下面这些别人写的软件。
它们的许可都允许再分发，但要求随程序附上版权和许可文本。**完整的许可原文**在安装包里的
`THIRD_PARTY_LICENSES.txt`（.dmg 和 zip 的最外层各有一份，程序的资源文件夹里也有一份）：它在打包时由
`desktop/third_party.py` 按打包机器上实际安装的包自动生成，版本号和许可以那个文件为准。

The desktop installers bundle the software listed below. Full license texts are in `THIRD_PARTY_LICENSES.txt`,
generated at build time by `desktop/third_party.py` from the packages actually installed on the build machine;
that file is authoritative for versions and licenses.

本仓库自己的源代码目前**没有**选定开源许可证（见 README）；这份文件只说明第三方组件。
This file covers third-party components only; the project's own code has no license chosen yet (see README).

## 各平台都有 / All platforms

| 组件 Component | 用途 Purpose | 许可 License |
|---|---|---|
| Python（CPython 运行时及标准库，含 tkinter） | 程序本身运行在它上面 | PSF License Agreement (PSF-2.0)；Python 自带的 OpenSSL、zlib、libffi、expat、Tcl/Tk 等的说明见 Python 的 LICENSE（已收进 THIRD_PARTY_LICENSES.txt） |
| numpy | 全部数值计算 | BSD-3-Clause（另含 0BSD、MIT、Zlib、CC0-1.0 部分；随轮子附带的数学库如 OpenBLAS 等以其 LICENSE.txt 为准） |
| cryptography | 设置登录密码后加密个人数据 | Apache-2.0 OR BSD-3-Clause（轮子里静态链接的 OpenSSL 为 Apache-2.0） |
| cffi | cryptography 的依赖 | 以 THIRD_PARTY_LICENSES.txt 为准（本机核对的 2.1.1 版为 MIT-0） |
| pycparser | cffi 的依赖 | BSD-3-Clause |
| pywebview | 独立程序窗口 | BSD-3-Clause |
| bottle、proxy_tools、typing_extensions | pywebview 的依赖 | MIT、MIT、PSF-2.0 |
| PyInstaller 引导程序 bootloader | 启动打包好的程序 | GPL-2.0-or-later，附引导程序例外（打包出的程序不受 GPL 约束） |

## 只在 macOS / macOS only

| 组件 | 用途 | 许可 |
|---|---|---|
| PyObjC（pyobjc-core 及 Cocoa、WebKit 等框架包装） | pywebview 调用系统自带的 WebKit | MIT |

## 只在 Windows / Windows only

| 组件 | 用途 | 许可 |
|---|---|---|
| pythonnet、clr_loader | pywebview 调用系统自带的 Edge WebView2 | MIT |
| Microsoft WebView2 SDK 组件（pywebview 包里自带的 DLL） | 同上 | 微软的再分发条款：以 pywebview 包里随附的文件为准（third_party.py 会把包里找到的许可文件一并收进 THIRD_PARTY_LICENSES.txt；发布前请核对其中有这一项） |

系统自带、不随安装包分发的组件（macOS 的 WebKit、Windows 的 Edge WebView2 运行时）不在此列。
Components provided by the operating system (WebKit on macOS, the Edge WebView2 runtime on Windows) are not redistributed.
