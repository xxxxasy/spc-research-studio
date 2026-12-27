# SPC 科研控制台（SPC Research Studio）

SPC 科研控制台是一个**装在自己电脑上用的统计过程控制（SPC）软件**，面向做质量控制研究和工程分析的人：
可以导入自己的数据（CSV / Excel）画经典控制图、做过程能力和假设检验，也可以用蒙特卡洛模拟把几张控制图校准到同一个
ARL₀ 再比较谁发现故障更快，并把结果整理成报告或论文初稿。每个结果下面都有一段按固定规则写的“智能解读”，不联网也能用。
所有计算都在你的电脑上完成，数据不会上传。

> 现在的版本是 0.3.0（见 [更新说明](CHANGELOG.md)）。软件还在开发中，安装包没有付费签名，Windows 版还没有在真机上完整实测过。

## 系统要求

| 电脑 | 要求 |
|---|---|
| Mac（Apple 芯片：M1、M2、M3、M4……） | macOS 14（Sonoma）或更新版本 |
| Mac（Intel 芯片） | macOS 14 或更新版本 |
| Windows | Windows 10 / 11，64 位（尚未在真机上完整实测） |

macOS 13 及更早的系统打不开安装包（安装包自带的 numpy 需要 macOS 14）。不用另外装 Python，安装包里都带好了。

## 下载

- **正式版（发布以后）**：在本仓库网页右侧的 **Releases** 里，打开最新版本，在 “Assets” 下载适合你电脑的文件：
  `…-macOS-arm64.dmg`（Apple 芯片 Mac）、`…-macOS-x86_64.dmg`（Intel 芯片 Mac）、`…-Windows-x64-Setup.exe`（Windows）。
  不用登录，文件不会过期；同一页的 `SHA256SUMS.txt` 可以核对文件没有损坏。
- **还没有正式版时**：在仓库网页上方点 **Actions** → 左边选“桌面安装包（Mac / Windows）”→ 点最近一次绿色对勾的运行 →
  页面最下方 **Artifacts** 里下载。这里**要登录 GitHub，文件只保留 30 天**，下载后先解压。

不知道 Mac 是哪种芯片：点屏幕左上角苹果图标 →“关于本机”，“芯片”写 Apple M… 就是 Apple 芯片，写 Intel 就是 Intel。
详细的安装说明（包括第一次打开时怎么放行）见 [desktop/README.md](desktop/README.md)。

## 三步出第一个结果

1. **安装并打开**。Mac：双击 `.dmg`，把“SPC 科研控制台”拖进“应用程序”。第一次打开会被系统拦一次：
   先双击一次，再到“系统设置 → 隐私与安全性”最下面点“仍要打开”。Windows：双击 `Setup.exe` 一路“下一步”，
   出现蓝色提示时点“更多信息 → 仍要运行”。打开后控制台显示在自己的窗口里（或你的浏览器里），**不需要自己输入网址**。
2. **选数据**。第一次打开时还没有数据。左侧点“数据中心 → 数据”：用自己的数据点“导入文件”，选 CSV 或 Excel；
   想先试一试，点“载入示例数据”（里面有“轴径，25 组 × 5 件”等 10 份）。
3. **画图看结果**。左侧点“质量控制图”，数据集选“轴径”，控制图选 X̄-R，点“画控制图”。上面是均值图、下面是极差图，
   超限的点标红；图下面的“智能解读”写着结论、判断依据和下一步建议。点“＋ 加入报告”可以收进报告，导出 Word 或 PDF。

控制台里“工具箱 → 教程”有九个跟着做的分步教程；右上角“帮助 → 使用指南”是完整的 [使用手册](docs/使用手册.md)。

## 数据存在哪里

- 控制台把要长期保留的东西都放在你个人文件夹下的 **`~/.spc-lab`**（Windows 是 `C:\Users\你的用户名\.spc-lab`）：
  **“我的数据集”**、自定义统计量和本机插件、论文初稿、研究笔记本、知识卡片和设置。关掉控制台、重启电脑、
  卸载或更新程序，这些都还在。
- **导入或生成后还没保存的数据集是临时的**：关掉控制台就没了。要留下来，在“数据中心”里点“保存到我的数据集”。
  各页屏幕上的计算结果也是临时的；需要时用“＋ 加入报告”、“一键导出本页全部图表和数据”或“保存项目”存下来。
- 导出和下载的文件：会弹出“存储为”对话框让你选位置；对话框打不开时存进“下载”文件夹。右下角的提示会写明文件存到了哪里，
  没存成也会说明原因。

## 隐私

- 控制台只在你的电脑上运行，网页服务只对本机开放，别的电脑连不上；不需要注册账号。
- 下面这些功能会联网，而且都要你自己打开或点按钮：**AI 助手**（用你自己的 API 密钥，问题和结果摘要发给你选的 AI 服务）、
  **文献检索和 DOI 核对**、**下载公开数据集**、**检查更新**（只读本仓库公开的发布信息，不会自动下载或安装）。
- 每个功能发什么、发给谁，见应用里“帮助 → 隐私与联网”，以及使用手册第 5 节。

## 更新到新版本（不丢数据）

1. 在**正在用的旧版本**里打开“数据中心”，把还没保存的临时数据集逐个点“保存到我的数据集”。
2. 退出旧版本（点小窗口的“退出”，或 Mac 上 Command-Q），不要同时开新旧两个版本。
3. 安装新版本：Mac 把新的“SPC 科研控制台”拖进“应用程序”并选“替换”；Windows 直接运行新的 `Setup.exe`。
4. 打开新版本，“我的数据集”、论文初稿、本机插件和设置都会自动出现（它们在 `~/.spc-lab` 里，不随程序一起删除）。

每个版本改了什么见 [CHANGELOG.md](CHANGELOG.md)。

## 能做什么（简表）

| 模块 | 主要功能 |
|---|---|
| ① 数据中心 | 导入 CSV / Excel、整理数据、数据体检、我的数据集、因果数据集（带根因标签的模拟数据） |
| ② 方法设计 | 经典控制图（I-MR、X̄-R、X̄-S、P、NP、U、C、Laney 等，判异规则）、定义自己的统计量、本机插件、控制图优化设计、文献知识库 |
| ③ 仿真实验 | 模拟与 ARL（含估计参数模式）、ARL₀ 校准与偏移扫描、多图对比与故障定位 |
| ④ 案例应用 | 真实数据集、统计分析（正态性、过程能力、假设检验）、多元与测量系统（T²、PCA、量具 R&R、方差分析）、可解释报警、预测 |
| ⑤ 项目导出 | 报告（Word / PDF）、论文初稿（LaTeX / Markdown / Word）、项目文件和整包导出 |

每一页的详细说明见 [docs/功能一览.md](docs/功能一览.md) 和 [使用手册](docs/使用手册.md)。

## 给开发者

- 从源码运行：`cd spc-lab && python -m spc_lab.studio`（需要 Python ≥ 3.10 和 numpy），浏览器会自动打开带一次性访问令牌的地址。
  Mac 上也可以双击 [`安装 SPC 科研控制台.command`](安装%20SPC%20科研控制台.command)。详见 [docs/功能一览.md](docs/功能一览.md)
  最后一节和 [开发者说明](docs/开发者说明.md)。
- 运行测试：`cd spc-lab && python -m unittest discover -s tests`（约 4 分钟）。
- 目录：[`spc-lab/`](spc-lab/) Python 引擎和控制台；[`desktop/`](desktop/) 安装包制作（[BUILD.md](desktop/BUILD.md)，第 7 节是发布步骤）；
  [`datasets/`](datasets/) 公开数据集目录；[`docs/`](docs/) 使用手册、英文简介 [quickstart-en.md](docs/quickstart-en.md)、
  [更新记录](docs/更新记录.md) 和 [SPC 研究规范](docs/研究规范/SKILL.md)。
- 不入库的内容：`spc-lab/runs/`、`spc-lab/config/models.json`、密钥与 `.env*`、个人研究偏好文件。

## 说明

- **许可证**：本仓库尚未选择开源许可证；在添加 LICENSE 之前，他人默认没有复用代码的授权。
- **引用**：TODO：作者确定署名和许可证后，在根目录加 `CITATION.cff`（GitHub 会据此显示“引用本仓库”）。
- 研究规则 `docs/研究规范/` 引用的 `user-profile.md`（个人研究偏好）未公开。
- 已知问题：2026-12-14 之前用旧“SPC 研习台”JavaScript 模拟器算出的“方差膨胀”结果，实际放大的是标准差
  （`x *= 1 + δ`，方差放大 (1+δ)²）；控制台引擎用 `sd_scale` 与 `variance_scale` 区分。旧代码可从 Git 历史（提交 `208446a`）取回。

## English (short)

SPC Research Studio is a local desktop app for statistical process control research: classical control charts, capability
and hypothesis tests, Monte Carlo ARL comparison with common ARL₀ calibration, and report / paper drafts. Requirements:
macOS 14 or later (Apple silicon or Intel) or Windows 10/11 64-bit (not yet fully tested on real machines). Download
installers from **Releases** once published (until then from the Actions build page, which needs a GitHub login and keeps
files for 30 days). Your saved datasets, plugins and paper drafts live in `~/.spc-lab` and survive updates; unsaved
temporary datasets do not. Everything runs locally; only the AI assistant, literature/DOI lookup, public-dataset download
and the update check use the network, and only when you start them. See [docs/quickstart-en.md](docs/quickstart-en.md).
