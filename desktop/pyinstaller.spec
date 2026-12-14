# -*- mode: python ; coding: utf-8 -*-
# 可选：用 PyInstaller 打包成“自带 Python 的独立程序”（别人的电脑不用装 Python 也能用）。
# 目前只是准备好的配置，还没有正式使用；步骤和注意事项见 desktop/BUILD.md。
#
#   python -m pip install pyinstaller pywebview      # 在单独的打包环境里装，不影响日常使用的环境
#   cd desktop && python -m PyInstaller pyinstaller.spec --noconfirm --distpath pyinstaller-dist --workpath pyinstaller-build
#
# 输出：pyinstaller-dist/SPC 科研控制台.app（macOS）或 pyinstaller-dist/SPC 科研控制台/（Windows，里面有 .exe）。
# （输出目录与 build_mac_app.sh 的 dist/ 分开，免得互相覆盖。）
# 注意：PyInstaller 只能为当前系统打包，Mac 版要在 Mac 上打，Windows 版要在 Windows 上打。
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

HERE = Path(SPECPATH)            # noqa: F821  PyInstaller 运行本文件时提供 SPECPATH
REPO = HERE.parent
LAB = REPO / "spc-lab"
NAME = "SPC 科研控制台"
ICON_MAC = HERE / "dist" / f"{NAME}.app" / "Contents" / "Resources" / "AppIcon.icns"  # 先运行 build_mac_app.sh 生成
ICON_WIN = HERE / "dist" / "spc-console.ico"  # 先运行 build_windows.bat，或 make_icon.py --ico 生成

datas = [
    (str(LAB / "spc_lab" / "studio" / "static"), "spc_lab/studio/static"),
    # 示例数据：samples.py 目前按“源码目录往上三级/datasets/data”找文件，打包后路径不同，
    # 正式打包前需要让 samples.py 在打包模式下改从 sys._MEIPASS/datasets/data 读取（见 BUILD.md）
    (str(REPO / "datasets" / "data"), "datasets/data"),
    (str(LAB / "config"), "config"),
]

a = Analysis(  # noqa: F821
    [str(HERE / "app.py")],
    pathex=[str(LAB)],
    datas=datas,
    hiddenimports=collect_submodules("spc_lab"),
    # 控制台只需要 numpy；scipy、各家 AI 接口包按需加入，不加可以让程序小很多
    excludes=["tkinter", "matplotlib", "scipy", "pandas", "IPython"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="spc-console",
    console=False,               # 不弹黑色命令行窗口
    icon=str(ICON_WIN) if sys.platform == "win32" and ICON_WIN.exists() else None,
)
coll = COLLECT(exe, a.binaries, a.datas, name=NAME)  # noqa: F821

if sys.platform == "darwin":
    app = BUNDLE(  # noqa: F821
        coll,
        name=f"{NAME}.app",
        icon=str(ICON_MAC) if ICON_MAC.exists() else None,
        bundle_identifier="local.spc-lab.console",
        info_plist={
            "CFBundleDisplayName": NAME,
            "LSMinimumSystemVersion": "10.15",
            "NSHighResolutionCapable": True,
        },
    )
