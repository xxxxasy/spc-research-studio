# 桌面版与在线演示站：打包说明（开发者用）

日常使用看 [README.md](README.md)。这里记录桌面版的结构、独立安装包的制作（GitHub Actions 自动打包）、配置文件、签名公证，以及在线演示站。

## 1. 总体结构：一套代码，四种打开方式

```
spc_lab（计算引擎，Python + numpy）
  └─ spc_lab/studio/server.py（本机网页服务，只监听 127.0.0.1）
        └─ spc_lab/studio/static（网页界面，原生 JS）
打开方式：
  A. 浏览器：spc-lab/启动控制台.command / 启动控制台-Windows.bat（现有）
  B. 桌面程序：desktop/app.py（本文件夹）→ 独立窗口（pywebview）或默认浏览器
  C. 独立安装包：desktop/build_installer.py（PyInstaller，自带 Python）→ .dmg / Setup.exe
  D. 在线演示站：deploy/（Pyodide 纯静态网站，或 Hugging Face 容器）+ 演示模式
```

界面和计算只写一份，桌面版只是“换一个外壳”。任何功能改进同时惠及各种方式。

## 2. 桌面启动器 `app.py` 的工作方式

0. 读取配置文件 `~/.spc-lab/config.json`（见 4.1 节；没有就写一份默认的）。
1. 读取 `~/.spc-lab/desktop.json`（上次的端口和进程号）。如果那个端口或默认端口 8765 上已经有控制台在应答
   （首页能打开且服务名是 `SPCConsole`），就直接打开它，不再启动第二份。
2. 否则调用 `spc_lab.studio.server.make_server()`，按“上次端口 → 8765 → 随机空闲端口”的顺序绑定 127.0.0.1，
   载入示例数据，在后台线程里 `serve_forever()`，轮询首页直到应答（最多 15 秒）。
   固定端口的好处：浏览器里按网址保存的界面设置下次还在。
3. 如果能 `import webview`（pywebview），打开标题为“SPC 科研控制台”的独立窗口（1360×880，最小 960×640），
   窗口关闭即关闭服务并退出；否则用默认浏览器打开，进程留在后台，直到收到 Ctrl+C / SIGTERM
   （`app.py --stop` 就是按状态文件里的进程号发送 SIGTERM）。
4. 日志：`~/.spc-lab/desktop.log`（超过 2 MB 自动换新，保留 3 份旧的 desktop.log.1…3）。没有终端时（.app、pythonw）标准输出也写进日志，
   出错时用系统对话框（macOS 的 osascript、Windows 的 MessageBox）提示。
5. 设置 `SPC_LAB_HOME`（默认 `~/.spc-lab`）作为个人目录；工作目录切到 `spc-lab/`，与现有启动脚本一致。

不需要改动 `server.py`：它已有的 `make_server(port)` 足够启动器使用。

命令行选项：`--browser`（不用独立窗口）、`--server-only`（只开服务，调试用）、`--port N`、`--new`（不复用已运行的）、`--stop`、
`--control-window`（浏览器 + “正在运行 / 退出”小窗口，打包版默认）、`--self-test --report 结果.json`（自检后退出，CI 用；别名 `--check`）。

## 3. Mac：`build_mac_app.sh` 做的 .app

- 只用系统自带工具：bash 3.2、`iconutil`（转 .icns）、`plutil`（检查 Info.plist）、`codesign --sign -`（本机签名，失败不影响使用）。
- `.app/Contents/MacOS/spc-console` 是 `mac_launcher.sh` 的副本：
  - 找仓库：环境变量 `SPC_LAB_REPO` → 制作时写入的 `Contents/Resources/repo_path.txt` → .app 仍在 `desktop/dist/` 时按相对位置找；
  - 找 Python（要求 3.10+ 且有 numpy）：`spc-lab/.venv` → conda 的 `research` 环境 → Homebrew / python.org 的 python3；
    不调用 `/usr/bin/python3`（通常是 3.9，没装开发者工具时还会弹安装提示）；
  - 有 pywebview：前台运行（窗口关了程序就退出）；没有：后台启动后 .app 立即退出，这样再次双击图标会重新打开浏览器页面。
- 图标：`make_icon.py` 用 numpy 画 10 个尺寸的 PNG（编码只用 zlib/struct），再用 `iconutil` 转成 `AppIcon.icns`。
- 局限：.app 依赖这个仓库和它的 `.venv`，挪动仓库后要重做；不能直接发给别人用（见第 4 节）。

## 4. 自带 Python 的独立安装包（PyInstaller，GitHub Actions 自动制作）

目的是让没有装 Python 的人也能下载即用。PyInstaller 只能给当前系统、当前芯片打包，所以由 GitHub 的免费机器各打一份：

| 机器（`.github/workflows/build-desktop.yml`） | 产物 |
| --- | --- |
| `macos-15`（Apple 芯片） | `SPC-Console-<版本>-macOS-arm64.dmg` |
| `macos-15-intel`（Intel 芯片） | `SPC-Console-<版本>-macOS-x86_64.dmg` |
| `windows-latest`（64 位） | `SPC-Console-<版本>-Windows-x64-Setup.exe`（Inno Setup 安装程序）、`…-portable.zip`（免安装） |

（GitHub 已停用 `macos-13`，`macos-14` 也在 2026 年 11 月停用，所以用 `macos-15` 和 `macos-15-intel`；
Intel 机器 GitHub 只提供到 2027 年秋。numpy 没有 universal2 安装包，所以 Apple 芯片和 Intel 各打一份。）

**什么时候运行**：推送到 `main` 或 `claude/…` 分支且改动了 `desktop/`、`spc-lab/`、`datasets/`、`docs/knowledge/` 时；
推送 `v1.2.3` 这样的标签时；或在 Actions 页手动点 **Run workflow**。做好的文件在那次运行页面最下方的 **Artifacts** 里
（要登录 GitHub，保留 30 天）。推送 `v` 标签时还会自动做一个 Release 草稿，见第 7 节。

**系统要求**：Mac 版 `Info.plist` 里写的最低系统是 macOS 14.0（`pyinstaller.spec` 的 `LSMinimumSystemVersion`）。
原因：CI 机器是 macOS 15，pip 装的 numpy 2.5.x 是 `macosx_14_0` 轮子（用苹果 Accelerate），在 macOS 11–13 上载入就失败。
如果以后要支持旧系统，需要单独给 Intel 版装支持旧系统的 numpy 并在旧系统真机上实测，再把这一行改回去。

**每台机器上的步骤**：装固定版本的 numpy 和 PyInstaller → `python -m spc_lab.studio --check` →
`tests/test_packaging.py` → `python desktop/build_installer.py --require-setup`（画图标 → PyInstaller → 运行打包好的程序
`--self-test`，自检不过就不出安装包 → 做 .dmg / Setup.exe / zip，写 SHA256SUMS.txt）→ 从外面再启动一次打包好的程序，
用 curl 访问 `/api/presets` → 上传。

**在自己电脑上打包**（一般不需要）：

```bash
python3 -m venv ~/spc-build && ~/spc-build/bin/pip install numpy pyinstaller
~/spc-build/bin/python desktop/build_installer.py          # Mac 上得到 .dmg；Windows 上得到 Setup.exe（需装 Inno Setup 6）和 zip
python3 desktop/build_installer.py --dry-run --platform windows   # 只看会执行哪些步骤
```

**相关文件**：`pyinstaller.spec`（打包内容：Python、numpy、tkinter、`spc_lab`、网页文件、`datasets/data`、
`datasets/download.py`、`docs/knowledge/papers`；不含 scipy、matplotlib、pywebview）、`build_installer.py`、
`installer_windows.iss`（Inno Setup 脚本；装到当前用户的文件夹，不需要管理员权限；有中文语言文件就用中文界面）。

**打包版怎么找资源**：`spc_lab/studio/resources.py` 统一查找资源（环境变量 `SPC_LAB_RESOURCES` → 打包后的 `sys._MEIPASS`
→ 源码仓库根目录），`samples.py` 等都通过它找 `datasets/`，打包前后同一套代码。

**打包版的行为**（`app.py` 在 `sys.frozen` 时）：双击后在本机启动服务（端口按配置文件，默认 8765，被占用就换空闲端口），
打开默认浏览器，并显示一个小窗口“SPC 科研控制台正在运行 [在浏览器中打开] [退出]”（tkinter）。
Mac 上程序留在程序坞：点程序坞图标重新打开页面，程序坞菜单的“退出”或 Command-Q 关闭控制台；
Windows 上关掉小窗口或点“退出”即关闭。已经在运行时再双击，只会重新打开页面，不会启动第二份。
没有图形界面时（例如 CI）退回到“只开浏览器、后台运行”。

### 4.1 配置文件 `~/.spc-lab/config.json`

桌面版（打包版和 `app.py`）启动时读取；不存在时自动写一份默认的。Mac 和 Windows 都放在个人文件夹的 `.spc-lab` 里
（Windows 是 `C:\Users\你的用户名\.spc-lab`，和源码版一致，方便两种版本共用数据）。可用环境变量 `SPC_LAB_CONFIG` 指定别的位置。

| 字段 | 默认 | 说明 |
| --- | --- | --- |
| `port` | `8765` | 本机端口；`0` 表示每次随机。固定端口能让网页里保存的界面设置下次还在 |
| `open_browser` | `true` | 启动后是否自动打开浏览器（不打开时点小窗口的按钮打开） |
| `data_dir` | `""` | 个人数据文件夹（研究笔记本、数据集库、日志等）；空 = `~/.spc-lab`。环境变量 `SPC_LAB_HOME` 优先 |
| `language` | `"zh"` | 小窗口和提示用的语言：`zh` / `en`（页面语言在页面右上角切换，浏览器会记住） |
| `ai` | `{"provider": "", "model": "", "base_url": ""}` | AI 服务的默认值（`anthropic` 或 `openai`、模型名、接口地址）。只在你还没在“AI 助手”页保存过设置时使用；**不写密钥** |

写错了也不要紧：读不了或格式不对的字段会用默认值，原因写在 `desktop.log` 里。以后可以在控制台里加一个“设置”页来改这些。

### 另一条路：Tauri

Tauri 用系统自带的网页引擎做窗口，外壳只有几 MB，界面可以原样复用；但 Python 计算部分要作为“附带程序（sidecar）”
另外打包（仍需 PyInstaller 之类），并且要装 Rust 工具链。适合以后需要自动更新、系统托盘、更像原生软件时再考虑。
Electron 也可行，但体积大（150 MB 以上），对本项目收益不大。

## 5. 签名与公证（可选，需要付费证书）

现在的安装包**没有付费签名**，可以正常使用，只是第一次打开时系统会拦一下（用户说明见 [README.md](README.md)）：

- **Mac**：PyInstaller 已做本机（ad-hoc）签名，Apple 芯片可以运行。下载后第一次打开会提示“无法验证开发者”，
  在“系统设置 → 隐私与安全性”里点“仍要打开”（macOS 15 起不能再用“右键 → 打开”绕过）。
  要让别人双击即用，需要 **Apple 开发者账号（每年 99 美元）**：用 Developer ID 证书签名（设置环境变量
  `SPC_MAC_SIGN_IDENTITY` 后 `build_installer.py` 会用 `codesign --options runtime --timestamp` 签名），
  再 `xcrun notarytool submit … --wait` 公证、`xcrun stapler staple` 装订。workflow 末尾有注释掉的示例步骤。
- **Windows**：未签名的程序会出现 SmartScreen“Windows 已保护你的电脑”，点“更多信息 → 仍要运行”。
  **代码签名证书**（OV / EV，每年几百美元起，也可以用微软的 Trusted Signing 服务）能消除或减少这个提示；
  在 `installer_windows.iss` 里配置 `SignTool` 即可给安装程序签名。
- 仓库和 workflow 里**没有**任何证书或密码。要用时把证书放进仓库 Settings → Secrets，再取消 workflow 里相应步骤的注释。

## 6. 在线演示站（已实现，默认不发布）

见 [deploy/README.md](../deploy/README.md)。两种方式：

- **GitHub Pages（纯静态）**：`deploy/demo/build_demo.py` 生成静态网站，Pyodide 在访客浏览器里运行 `spc_lab`（含 numpy），
  `/api` 请求由 `demo-shim.js` 转给后台线程，`demo.dispatch()` 直接调用 `server.ROUTES`。`.github/workflows/pages-demo.yml`
  **只能手动运行**，需要先在 Settings → Pages 里把 Source 设为 GitHub Actions。
- **Hugging Face Spaces（服务器）**：`deploy/huggingface/`，Docker 方式，运行真正的网页服务（演示模式、允许外网域名、
  拒绝跨站请求、数据定时清空）。

演示模式（`SPC_LAB_DEMO=1`，`spc_lab/studio/demo.py`）：AI、联网查文献、Zotero、Obsidian、替访客下载数据集一律拒绝并给出提示，
不保存密钥；计算规模和上传大小设上限；`GET /api/demo/status` 返回开关和横幅文字。本机版不受影响。

## 7. 发布新版本（GitHub Release）

版本号只写在一个地方：`spc-lab/spc_lab/__init__.py` 的 `__version__`。`pyproject.toml`、PyInstaller 的 `Info.plist`
（`CFBundleShortVersionString`）、Inno Setup 的版本、安装包文件名、应用里“帮助 → 检查更新”显示的当前版本都从这里读；
`python desktop/release_tools.py version` 可以打印出来。

发布步骤（每一步都由维护者自己决定、自己操作，CI 不会自己打标签）：

1. 把 `__version__` 改成新版本（例如 `0.3.0`），在根目录 `CHANGELOG.md` 最上面写一节 `## [0.3.0] — 日期`，用大白话写这一版改了什么。
2. 合并到 `main`，等测试和安装包构建都通过。
3. 打标签并推送：`git tag v0.3.0 && git push origin v0.3.0`。标签必须正好是 `v` + `__version__`，否则构建一开始就停下。
4. 三个平台打包成功后，`release` 任务会创建一个 **Release 草稿**：附三个平台的安装包、一份总的 `SHA256SUMS.txt`
   （先逐个核对构建时记下的校验和），说明文字取自 `CHANGELOG.md` 里这个版本的一节，后面自动加上“下载哪个文件、系统要求、
   第一次怎么打开、怎么校验、怎么更新不丢数据”。
5. 到仓库的 **Releases** 页面看一遍草稿，没问题再点 **Publish release**。发布以后，所有人不用登录就能下载，文件不会过期，
   应用里的“检查更新”也能看到这个版本。标签里带 `-`（例如 `v0.4.0-beta.1`）的会标成预发布版。

本机检查：`python desktop/release_tools.py check-tag v0.3.0`（标签和版本号是否一致）、
`python desktop/release_tools.py notes v0.3.0`（看发布说明会是什么样）。
