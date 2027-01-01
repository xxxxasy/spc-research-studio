# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 配置：把 Python、numpy、控制台程序、网页文件、示例数据和内置知识卡打进一个“自带 Python 的独立程序”，
# 别人的电脑不用装 Python 也能双击使用。一般不直接运行本文件，而是用 build_installer.py（它会先画图标、
# 打包后自检，再做成 .dmg / Setup.exe / 便携 zip）：
#
#   python desktop/build_installer.py            # 在 Mac 上得到 .dmg，在 Windows 上得到 Setup.exe 和便携 zip
#
# 直接运行（调试用）：
#   cd desktop && python -m PyInstaller pyinstaller.spec --noconfirm --distpath build-pyi/dist --workpath build-pyi/work
#
# 输出：build-pyi/dist/SPC 科研控制台.app（macOS）或 build-pyi/dist/SPC-Console/spc-console.exe（Windows，单文件夹）。
# PyInstaller 只能为当前系统、当前芯片打包：Apple 芯片的 Mac 版在 Apple 芯片的 Mac 上打，Intel 版在 Intel Mac 上打，
# Windows 版在 Windows 上打（GitHub Actions 的免费机器都有，见 .github/workflows/build-desktop.yml）。
#
# 可选环境变量：SPC_VERSION（版本号）、SPC_ICON_ICNS（.icns 图标）、SPC_ICON_ICO（.ico 图标）
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

HERE = Path(SPECPATH)            # noqa: F821  PyInstaller 运行本文件时提供 SPECPATH
REPO = HERE.parent
LAB = REPO / "spc-lab"
NAME = "SPC 科研控制台"          # Mac 上 .app 的名字（程序坞、访达里显示的名字）
FOLDER = "SPC-Console"           # 单文件夹版本的文件夹名（用英文，解压到任何电脑都不会乱码）
EXE_NAME = "spc-console"


def _read_version() -> str:
    """版本号的唯一来源是 spc_lab/__init__.py 的 __version__（pyproject.toml 也从那里读）。"""
    import re
    m = re.search(r'^__version__\s*=\s*"([^"]+)"', (LAB / "spc_lab" / "__init__.py").read_text(encoding="utf-8"), re.M)
    return m.group(1) if m else "0.0.0"


VERSION = os.environ.get("SPC_VERSION") or _read_version()
ICON_ICNS = os.environ.get("SPC_ICON_ICNS", "")
ICON_ICO = os.environ.get("SPC_ICON_ICO", "")

# 资源文件：打包后放在 sys._MEIPASS 下同样的相对位置，spc_lab/studio/resources.py 会到那里找
datas = [
    (str(LAB / "spc_lab" / "studio" / "static"), "spc_lab/studio/static"),   # 网页界面
    (str(REPO / "datasets" / "data"), "datasets/data"),                       # 公开示例数据（NIST 等）
    (str(REPO / "datasets" / "download.py"), "datasets"),                     # 公开数据集目录（只读它的列表）
    (str(REPO / "docs" / "knowledge" / "papers"), "docs/knowledge/papers"),   # 内置文献知识卡
    (str(REPO / "docs" / "使用手册.md"), "docs"),                              # 使用指南页显示的使用手册
    (str(REPO / "docs" / "quickstart-en.md"), "docs"),                         # 英文界面的使用指南
    (str(LAB / "benchmark" / "reference_arl.json"), "benchmark"),             # ARL 参考值
]
# 第三方组件的版权与许可文本：按打包机器上实际安装的包生成（见 third_party.py），和摘要一起放进程序
try:
    sys.path.insert(0, str(HERE))
    import third_party
    _tpl = third_party.write(HERE / "build-pyi" / "THIRD_PARTY_LICENSES.txt")
    datas += [(str(_tpl), "."), (str(REPO / "THIRD_PARTY_NOTICES.md"), ".")]
except Exception as _e:   # 生成失败时照常打包，但在输出里说清楚（发布前要补上）
    print("!! 第三方许可文本没有生成：", _e)
datas = [(src, dst) for src, dst in datas if Path(src).exists()]

# 界面用不到的命令行工具不打进安装包（减少体积和可被调用的代码）：编排器、llm 适配器（含调用外部命令行的那个）、
# 沙箱的命令行入口 sandbox/run.py。控制台里的代码统计量走 sandbox/codestat.py，照常打包。
UNUSED_IN_APP = ("spc_lab.orchestrator", "spc_lab.llm", "spc_lab.sandbox.run")
hiddenimports = collect_submodules("spc_lab", filter=lambda n: not any(n == u or n.startswith(u + ".") for u in UNUSED_IN_APP)) \
    + ["spc_lab.studio.__main__"]
# “用代码处理数据”的子进程里按名单导入这些标准库模块（importlib 动态导入，PyInstaller 自己找不到）
hiddenimports += ["statistics", "datetime", "re", "json", "random", "itertools", "collections", "functools", "bisect",
                  "heapq", "decimal", "fractions", "string", "operator", "cmath", "textwrap"]
# 设置密码后加密个人数据用 cryptography（AES-256-GCM）；securestore.py 是在 try 里导入的，显式列出更稳妥
try:
    hiddenimports += ["cryptography.hazmat.primitives.ciphers.aead"] + collect_submodules("cryptography.hazmat.bindings")
except Exception:   # 打包环境没装 cryptography 时照常打包（程序会显示“此环境缺少加密组件，数据未加密”）
    pass
# 独立窗口用 pywebview：Mac 走系统自带的 WebKit（pyobjc），Windows 走系统自带的 Edge WebView2（pythonnet）。
# 打包环境没装 pywebview 时照常打包，程序会改用浏览器打开。
try:
    import webview as _wv  # noqa: F401
    hiddenimports += collect_submodules("webview", filter=lambda n: (
        not n.startswith("webview.platforms.") or
        (sys.platform == "darwin" and n.endswith(".cocoa")) or
        (sys.platform == "win32" and (n.endswith(".winforms") or n.endswith(".edgechromium")))))
    if sys.platform == "win32":
        hiddenimports += ["clr", "clr_loader", "pythonnet"]
except Exception:
    pass

a = Analysis(  # noqa: F821
    [str(HERE / "app.py")],
    pathex=[str(LAB)],
    datas=datas,
    hiddenimports=hiddenimports,
    # 控制台只需要 numpy；pywebview 打开独立窗口；tkinter 是窗口打不开时的“正在运行 / 退出”小窗口，要保留。
    # scipy 是可选的（控制台本身不用），不打进去可以让程序小很多。
    excludes=[*UNUSED_IN_APP, "matplotlib", "scipy", "pandas", "IPython", "pytest", "PyQt5", "PyQt6", "PySide2", "PySide6", "qtpy", "gi", "cefpython3"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=EXE_NAME,
    console=False,               # 不弹黑色命令行窗口
    icon=ICON_ICO if (sys.platform == "win32" and ICON_ICO and Path(ICON_ICO).exists()) else None,
)
coll = COLLECT(exe, a.binaries, a.datas, name=FOLDER)  # noqa: F821

if sys.platform == "darwin":
    app = BUNDLE(  # noqa: F821
        coll,
        name=f"{NAME}.app",
        icon=ICON_ICNS if (ICON_ICNS and Path(ICON_ICNS).exists()) else None,
        bundle_identifier="io.github.spc-research-studio.console",
        version=VERSION,
        info_plist={
            "CFBundleName": NAME,
            "CFBundleDisplayName": NAME,
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "LSMinimumSystemVersion": "14.0",   # 打包用的 numpy 2.5.x（macosx_14_0 轮子）要求 macOS 14；更早的系统打不开
            "NSHighResolutionCapable": True,
            "LSApplicationCategoryType": "public.app-category.education",
            "NSHumanReadableCopyright": "开源软件，只在本机运行",
        },
    )
