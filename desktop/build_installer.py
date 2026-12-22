"""制作自带 Python 的独立安装包（只用 Python 标准库；需要事先 pip install pyinstaller numpy）。

    python desktop/build_installer.py              # 完整流程：图标 → PyInstaller → 自检 → 安装包
    python desktop/build_installer.py --dry-run    # 只打印会执行哪些步骤
    python desktop/build_installer.py --skip-build # 已有 PyInstaller 输出时，只做自检和安装包

在 Mac 上得到：   SPC-Console-<版本>-macOS-<arm64|x86_64>.dmg（里面是“SPC 科研控制台.app”和“应用程序”快捷方式）
在 Windows 上得到：SPC-Console-<版本>-Windows-x64-Setup.exe（Inno Setup 安装程序，需要装 Inno Setup 6）
                  SPC-Console-<版本>-Windows-x64-portable.zip（免安装，解压后双击 spc-console.exe）
都放在 desktop/build-pyi/release/，同时写一份 SHA256SUMS.txt。

PyInstaller 只能为当前系统和芯片打包，所以 Mac（Apple 芯片、Intel）和 Windows 各打一份；
GitHub Actions 的 .github/workflows/build-desktop.yml 会在三种免费机器上自动做这件事。
签名和公证是可选的（需要付费证书），见 BUILD.md 第 5 节：设置环境变量 SPC_MAC_SIGN_IDENTITY 时才会用它签名。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Dict, List, Optional

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SPEC = HERE / "pyinstaller.spec"
ISS = HERE / "installer_windows.iss"
BUILD = HERE / "build-pyi"
APP_NAME = "SPC 科研控制台"
FOLDER = "SPC-Console"
EXE_NAME = "spc-console"

README_MAC = """SPC 科研控制台（Mac 版）

系统要求：macOS 14（Sonoma）或更新版本。macOS 13 及更早的系统打不开这个版本（自带的 numpy 需要 macOS 14）。

安装：把左边的“SPC 科研控制台”拖到右边的“应用程序”文件夹。

第一次打开（这个版本没有苹果的付费签名，系统会拦一下，只需要做一次）：
1. 在“应用程序”里双击“SPC 科研控制台”。如果提示“无法打开”或“无法验证开发者”，点“完成”（或“取消”）。
2. 打开“系统设置”→ 左边点“隐私与安全性”→ 往下拉，看到“已阻止打开‘SPC 科研控制台’”，点旁边的“仍要打开”，
   输入开机密码，再点一次“仍要打开”。
   （macOS 14 上也可以：按住 Control 键点按程序 → 打开 → 打开；macOS 15 起这一招不再管用，请用上面的办法。）
3. 以后直接双击即可。

打开后：浏览器会自动打开控制台页面，同时出现一个小窗口“SPC 科研控制台正在运行”。
关掉浏览器标签页没关系，点小窗口的“在浏览器中打开”或程序坞里的图标就能回来；点“退出”才会关闭控制台。
你的数据保存在个人文件夹的 .spc-lab 里（访达菜单“前往 → 前往文件夹”，输入 ~/.spc-lab）。
配置文件：~/.spc-lab/config.json（端口、是否自动打开浏览器等），说明见程序主页。

如果提示“已损坏，无法打开”：多半是下载不完整。把程序和 .dmg 都删掉，重新下载（核对下载页上的 SHA256 校验值），
再按上面第 2 步“仍要打开”。不要用终端命令去掉系统的安全检查。还是打不开，请联系提供这个软件的人。
"""

README_WIN = """SPC 科研控制台（Windows 版）

安装版：双击 SPC-Console-...-Setup.exe，一路“下一步”即可（不需要管理员权限）。装好后在开始菜单或桌面找“SPC 科研控制台”。
免安装版：把 zip 解压到任意文件夹（例如“文档”），双击里面的 spc-console.exe。

第一次运行时，如果出现蓝色的“Windows 已保护你的电脑”：点“更多信息”，再点“仍要运行”。
（这个版本没有购买代码签名证书，所以 Windows 不认识发布者；只需要确认一次。）

打开后：浏览器会自动打开控制台页面，同时出现一个小窗口“SPC 科研控制台正在运行”。
点“在浏览器中打开”可以重新打开页面；点“退出”或关掉小窗口才会关闭控制台。
你的数据保存在 C:\\Users\\你的用户名\\.spc-lab 里；配置文件是其中的 config.json。卸载程序不会删除这些数据。
"""


# ---------------------------------------------------------------------------- 基本信息
def target_os(override: Optional[str] = None) -> str:
    if override:
        return override
    return {"darwin": "mac", "win32": "windows"}.get(sys.platform, "linux")


def arch_label(os_name: str, machine: Optional[str] = None) -> str:
    m = (machine or platform.machine() or "").lower()
    if os_name == "windows":
        return "x64" if m in ("amd64", "x86_64", "") else m
    return {"aarch64": "arm64", "arm64": "arm64", "x86_64": "x86_64", "amd64": "x86_64"}.get(m, m or "unknown")


def read_version() -> str:
    """版本号只有一个来源：spc_lab/__init__.py 的 __version__（应用里的“关于 / 检查更新”、Info.plist、安装包文件名都用它）。

    环境变量 SPC_VERSION 只给本机调试用。推送 v 标签时（GitHub Actions 的 GITHUB_REF_NAME），标签必须正好是
    v + __version__，否则报错停下，免得安装包写着新版本、程序里却还是旧版本。
    """
    env = os.environ.get("SPC_VERSION", "").strip()
    if env:
        return env
    m = re.search(r'^__version__\s*=\s*"([^"]+)"', (REPO / "spc-lab" / "spc_lab" / "__init__.py").read_text(encoding="utf-8"), re.M)
    version = m.group(1) if m else "0.0.0"
    ref = os.environ.get("GITHUB_REF_NAME", "")
    if os.environ.get("GITHUB_REF_TYPE") == "tag" and ref.startswith("v") and ref[1:] != version:
        raise SystemExit(f"标签 {ref} 和 spc_lab/__init__.py 里的版本号 {version} 不一致：先改 __version__ 再打标签")
    return version


def artifact_names(version: str, os_name: str, arch: str) -> Dict[str, str]:
    base = f"SPC-Console-{version}"
    if os_name == "mac":
        return {"dmg": f"{base}-macOS-{arch}.dmg"}
    if os_name == "windows":
        return {"setup": f"{base}-Windows-{arch}-Setup.exe", "portable": f"{base}-Windows-{arch}-portable.zip"}
    return {"portable": f"{base}-Linux-{arch}.zip"}


def built_app(dist: Path, os_name: str) -> Path:
    return dist / f"{APP_NAME}.app" if os_name == "mac" else dist / FOLDER


def built_exe(dist: Path, os_name: str) -> Path:
    if os_name == "mac":
        return built_app(dist, os_name) / "Contents" / "MacOS" / EXE_NAME
    return dist / FOLDER / (EXE_NAME + (".exe" if os_name == "windows" else ""))


def find_iscc() -> Optional[str]:
    """Inno Setup 的编译器 ISCC.exe：环境变量 ISCC → PATH → 默认安装位置。"""
    cands = [os.environ.get("ISCC", ""), shutil.which("iscc") or "", shutil.which("ISCC") or ""]
    for pf in (os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), os.environ.get("ProgramFiles", r"C:\Program Files")):
        cands.append(str(Path(pf) / "Inno Setup 6" / "ISCC.exe"))
    for c in cands:
        if c and Path(c).is_file():
            return c
    return None


# ---------------------------------------------------------------------------- 各步骤
def check_build_env(os_name: str) -> List[str]:
    """打包前检查：numpy、PyInstaller，以及 Mac / Windows 上的 tkinter（“正在运行 / 退出”小窗口要用；
    没有它，打包版就没有退出按钮）。返回问题列表。"""
    problems = []
    for mod, hint in (("numpy", "pip install numpy"), ("PyInstaller", "pip install pyinstaller")):
        try:
            __import__(mod)
        except ImportError:
            problems.append(f"缺少 {mod}（{hint}）")
    if os_name in ("mac", "windows"):
        try:
            import tkinter
            tkinter.Tcl().eval("info patchlevel")
        except Exception as e:
            problems.append(f"这个 Python 的 tkinter 不能用（{type(e).__name__}: {e}）；请换用 python.org 或 "
                            "actions/setup-python 提供的 Python")
    return problems


def run(cmd: List[str], dry: bool, **kw) -> None:
    print("  $ " + " ".join(f'"{c}"' if " " in c else c for c in cmd), flush=True)
    if not dry:
        subprocess.run(cmd, check=True, **kw)


def make_icons(os_name: str, dry: bool) -> Dict[str, str]:
    icons = BUILD / "icons"
    out: Dict[str, str] = {}
    print("==> 图标", flush=True)
    if not dry:
        icons.mkdir(parents=True, exist_ok=True)
    try:
        if os_name == "mac":
            iconset = icons / "AppIcon.iconset"
            run([sys.executable, str(HERE / "make_icon.py"), "--iconset", str(iconset)], dry)
            if shutil.which("iconutil") or dry:
                run(["iconutil", "-c", "icns", str(iconset), "-o", str(icons / "AppIcon.icns")], dry)
                out["SPC_ICON_ICNS"] = str(icons / "AppIcon.icns")
        elif os_name == "windows":
            run([sys.executable, str(HERE / "make_icon.py"), "--ico", str(icons / "spc-console.ico")], dry)
            out["SPC_ICON_ICO"] = str(icons / "spc-console.ico")
    except (subprocess.CalledProcessError, OSError) as e:
        print(f"  提示：图标没有做成（{e}），程序将使用默认图标。")
    return out


def pyinstaller(dist: Path, env_extra: Dict[str, str], version: str, dry: bool) -> None:
    print("==> PyInstaller 打包", flush=True)
    env = dict(os.environ, SPC_VERSION=version, **env_extra)
    run([sys.executable, "-m", "PyInstaller", str(SPEC), "--noconfirm", "--clean",
         "--distpath", str(dist), "--workpath", str(BUILD / "work")], dry, env=env, cwd=str(HERE))


def self_test(dist: Path, os_name: str, dry: bool) -> None:
    """运行打包好的程序的自检（不打开浏览器）：算控制图、启动服务、访问接口；失败就停止制作。"""
    print("==> 自检打包好的程序", flush=True)
    exe = built_exe(dist, os_name)
    report = BUILD / "self-test.json"
    run([str(exe), "--self-test", "--report", str(report)], dry, timeout=300)
    if dry:
        return
    data = json.loads(report.read_text(encoding="utf-8"))
    for s in data.get("steps", []):
        print(f"  {'✓' if s['ok'] else '✗'} {s['name']} {s.get('detail') or ''}".rstrip()[:300])
    if not data.get("ok"):
        raise SystemExit("自检没有通过，安装包不发布。详情见 " + str(report))


def zip_folder(src: Path, dest: Path, top: str, extra: Optional[Dict[str, str]] = None) -> Path:
    """把文件夹打成 zip（文件名按 UTF-8 记录，Windows 自带解压也不会乱码）；extra：额外写入的 {文件名: 文字}。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for f in sorted(src.rglob("*")):
            if f.is_file():
                z.write(f, f"{top}/{f.relative_to(src).as_posix()}")
        for name, text in (extra or {}).items():
            z.writestr(f"{top}/{name}", text.replace("\n", "\r\n").encode("utf-8-sig"))
    return dest


def mac_sign(app: Path, dry: bool) -> None:
    """可选：用你自己的 Developer ID 证书签名（需要苹果开发者账号）。没有设置 SPC_MAC_SIGN_IDENTITY 时跳过，
    PyInstaller 已经做了本机（ad-hoc）签名，Apple 芯片可以运行，第一次打开时按说明点“仍要打开”。"""
    ident = os.environ.get("SPC_MAC_SIGN_IDENTITY", "").strip()
    if not ident:
        print("  （没有设置 SPC_MAC_SIGN_IDENTITY：不做付费签名和公证）")
        return
    run(["codesign", "--force", "--deep", "--options", "runtime", "--timestamp", "--sign", ident, str(app)], dry)


def notice_texts() -> Dict[str, str]:
    """第三方组件声明（摘要 + 打包时生成的许可全文），放在 .dmg / 免安装 zip 的最外层，用户不用打开程序也看得到。"""
    out: Dict[str, str] = {}
    for src, name in ((REPO / "THIRD_PARTY_NOTICES.md", "THIRD_PARTY_NOTICES.md"),
                      (HERE / "build-pyi" / "THIRD_PARTY_LICENSES.txt", "THIRD_PARTY_LICENSES.txt")):
        if src.is_file():
            out[name] = src.read_text(encoding="utf-8")
    return out


def copy_notices(stage: Path) -> None:
    for name, text in notice_texts().items():
        (stage / name).write_text(text, encoding="utf-8")


def package_mac(dist: Path, release: Path, names: Dict[str, str], dry: bool) -> List[Path]:
    print("==> 制作 .dmg", flush=True)
    app = built_app(dist, "mac")
    mac_sign(app, dry)
    stage = BUILD / "dmg"
    dmg = release / names["dmg"]
    if not dry:
        shutil.rmtree(stage, ignore_errors=True)
        stage.mkdir(parents=True)
        release.mkdir(parents=True, exist_ok=True)
    run(["ditto", str(app), str(stage / app.name)], dry)   # ditto 保留 .app 里的符号链接和签名
    if not dry:
        os.symlink("/Applications", stage / "应用程序 Applications")
        (stage / "先读我（第一次打开）.txt").write_text(README_MAC, encoding="utf-8")
        copy_notices(stage)
        if dmg.exists():
            dmg.unlink()
    cmd = ["hdiutil", "create", "-volname", APP_NAME, "-srcfolder", str(stage), "-fs", "HFS+",
           "-format", "UDZO", "-ov", str(dmg)]
    for attempt in range(3):   # GitHub 的 Mac 机器上 hdiutil 偶尔报“资源忙”，稍等重试
        try:
            run(cmd, dry)
            break
        except subprocess.CalledProcessError:
            if attempt == 2:
                raise
            import time
            time.sleep(10)
    run(["hdiutil", "verify", str(dmg)], dry)
    return [dmg]


def package_windows(dist: Path, release: Path, names: Dict[str, str], version: str, icons: Dict[str, str],
                    dry: bool, require_setup: bool) -> List[Path]:
    out: List[Path] = []
    folder = built_app(dist, "windows")
    print("==> 免安装 zip", flush=True)
    portable = release / names["portable"]
    print(f"  {portable.name}")
    if not dry:
        zip_folder(folder, portable, FOLDER, {"使用说明.txt": README_WIN, **notice_texts()})
    out.append(portable)
    print("==> Inno Setup 安装程序", flush=True)
    iscc = find_iscc()
    if iscc is None and not dry:
        msg = "没有找到 Inno Setup 6 的 ISCC.exe（可用 choco install innosetup 安装，或设置环境变量 ISCC）"
        if require_setup:
            raise SystemExit(msg)
        print("  提示：" + msg + "；这次只做了免安装 zip。")
        return out
    setup = release / names["setup"]
    cmd = [iscc or "ISCC.exe", f"/DAppVersion={version}", f"/DSourceDir={folder}", f"/DOutputDir={release}",
           f"/DOutputName={setup.stem}"]
    if icons.get("SPC_ICON_ICO"):
        cmd.append(f"/DIconFile={icons['SPC_ICON_ICO']}")
    cmd.append(str(ISS))
    run(cmd, dry)
    out.append(setup)
    return out


def write_sums(files: List[Path], release: Path) -> Path:
    lines = []
    for f in files:
        h = hashlib.sha256(f.read_bytes()).hexdigest()
        lines.append(f"{h}  {f.name}")
    p = release / "SHA256SUMS.txt"
    existing = p.read_text(encoding="utf-8").splitlines() if p.exists() else []
    keep = [ln for ln in existing if ln.split("  ", 1)[-1] not in {f.name for f in files}]
    p.write_text("\n".join(keep + lines) + "\n", encoding="utf-8")
    return p


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="制作 SPC 科研控制台的独立安装包")
    ap.add_argument("--dry-run", action="store_true", help="只打印步骤，不执行")
    ap.add_argument("--skip-build", action="store_true", help="跳过图标和 PyInstaller，直接用已有输出")
    ap.add_argument("--skip-test", action="store_true", help="不运行打包后的自检（不建议）")
    ap.add_argument("--require-setup", action="store_true", help="Windows：找不到 Inno Setup 时报错（CI 用）")
    ap.add_argument("--platform", choices=["mac", "windows", "linux"], help="（测试用）假装在这个系统上")
    args = ap.parse_args(argv)

    os_name = target_os(args.platform)
    arch = arch_label(os_name)
    version = read_version()
    names = artifact_names(version, os_name, arch)
    dist, release = BUILD / "dist", BUILD / "release"
    print(f"SPC 科研控制台 {version}：{os_name} / {arch} → {release}", flush=True)
    if os_name == "linux" and not args.dry_run:
        print("提示：Linux 版只做免安装 zip，没有正式测试。")

    if not args.dry_run and not args.skip_build:
        problems = check_build_env(os_name)
        if problems:
            raise SystemExit("打包环境不完整：\n  " + "\n  ".join(problems))
    icons: Dict[str, str] = {}
    if not args.skip_build:
        icons = make_icons(os_name, args.dry_run)
        pyinstaller(dist, icons, version, args.dry_run)
    else:
        for key, p in (("SPC_ICON_ICO", BUILD / "icons" / "spc-console.ico"),):
            if p.exists():
                icons[key] = str(p)
    if not args.skip_test:
        self_test(dist, os_name, args.dry_run)

    if os_name == "mac":
        files = package_mac(dist, release, names, args.dry_run)
    elif os_name == "windows":
        files = package_windows(dist, release, names, version, icons, args.dry_run, args.require_setup)
    else:
        files = [release / names["portable"]]
        if not args.dry_run:
            zip_folder(built_app(dist, os_name), files[0], FOLDER)
    if not args.dry_run:
        sums = write_sums(files, release)
        print("==> 完成：")
        for f in files + [sums]:
            print(f"  {f}  ({f.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
