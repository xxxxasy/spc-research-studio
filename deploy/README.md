# 在线演示站：不用安装，浏览器打开就能用

这里有两种做法，任选其一。两种都**不需要你写代码**，只需要在网页上点几下。

| | A. GitHub Pages（推荐） | B. Hugging Face Spaces |
| --- | --- | --- |
| 计算在哪里进行 | **访客自己的浏览器里**（用 Pyodide，也就是“浏览器里的 Python”，自带 numpy） | Hugging Face 的服务器上 |
| 访客的数据 | 只在他自己的浏览器标签页里，刷新就清空，不会上传 | 每个访客注册登录后只看到自己的数据，按账号加密保存；Space 重启后清空 |
| 费用 | 免费 | 免费（免费机器较慢，一段时间没人用会休眠） |
| 第一次打开 | 要下载约 15 MB 的计算引擎，等 10–40 秒 | 很快（休眠后第一次要等一会儿） |
| 网址 | `https://xxxxasy.github.io/spc-research-studio/` | `https://huggingface.co/spaces/你的用户名/空间名` |

两种演示站都处于“演示模式”：

- 只带公开的示例数据（NIST 等，公共领域）；
- **AI 助手、联网查文献、Zotero、Obsidian、替你下载公开数据集** 都不能用，点到时会提示“请下载本机版”；
  演示站绝不保存任何人的 API 密钥；
- 计算规模比本机版小（模拟次数、序列长度设了上限，精度默认“快速”），上传文件上限 5 MB；
- 页面底部有一条横幅说明以上几点。

完整功能（大规模蒙特卡洛、AI、文献库）请用本机版：见 [desktop/README.md](../desktop/README.md)。

---

## A. GitHub Pages：两步打开，一步发布

> **先想清楚：** 打开 GitHub Pages 后，演示站就是一个**公开网站**，任何人知道网址都能访问
> （网址是 `https://xxxxasy.github.io/spc-research-studio/`）。网站里只有控制台的界面和公开示例数据，
> 不含你的个人数据、密钥或研究笔记；访客在里面做的计算只发生在他们自己的浏览器里。
> 仓库本身已经是公开的，所以这一步不会多公开任何代码。

**第一次（只做一次）：**

1. 打开仓库网页 → 上方的 **Settings（设置）** → 左边的 **Pages**。
2. 在 **Build and deployment → Source** 里选 **GitHub Actions**。不用点保存，选了就生效。

**每次想发布或更新演示站：**

3. 打开仓库上方的 **Actions** → 左边选 **在线演示站（GitHub Pages）** → 右边点 **Run workflow** → 再点绿色的 **Run workflow**。
   大约 2 分钟后变成绿色对勾，点进去能看到网址。

推送代码**不会**自动发布：只有你手动点第 3 步时才会更新网站。想关掉网站：回到 Settings → Pages，
把 Source 改成 None（或者在 Actions 里不再运行它，网站会保持上一次的内容）。

**在自己电脑上先看一眼（可选）：**

```bash
python3 deploy/demo/build_demo.py --out /tmp/spc-demo
cd /tmp/spc-demo && python3 -m http.server 8000
# 浏览器打开 http://127.0.0.1:8000/
```

（不能直接双击 `index.html`：浏览器不允许从本地文件启动后台计算线程。）

### 它是怎么工作的

- `build_demo.py` 把控制台原样的网页文件复制过来，把 `spc_lab` 程序包、`datasets/data` 示例数据和内置知识卡
  打成一个 zip，并在页面最前面插入 `demo-shim.js`。
- `demo-shim.js` 拦下页面里所有对 `/api/...` 的请求（包括上传文件），转给后台线程 `demo-worker.js`。
- `demo-worker.js` 从 jsDelivr 下载 Pyodide 和 numpy，把 zip 解到浏览器的内存里，用
  `spc_lab/studio/demo.py` 的 `dispatch()` 直接调用 `server.py` 里的同一批接口函数（不需要网页服务）。
  计算在后台线程里，页面不会卡住。
- Pyodide 版本默认 `v314.0.8`，运行 workflow 时可以在输入框里换。

---

## B. Hugging Face Spaces（服务器版，可选）

适合想让演示站第一次打开更快、或者不方便用 GitHub Pages 的情况。需要一个免费的 Hugging Face 账号。

1. 在自己电脑上运行（会生成一个文件夹，里面是 Space 需要的全部文件）：

   ```bash
   python3 deploy/huggingface/prepare_space.py --out ~/spc-space
   ```

2. 登录 https://huggingface.co → 右上角头像 → **New Space**：起个名字，**Space SDK** 选 **Docker**（模板选 Blank），
   可见性按需要选 Public 或 Private，点 **Create Space**。
3. 在新 Space 的 **Files** 页点 **Add file → Upload files**，把 `~/spc-space` 里的**全部文件和文件夹**拖进去，点 **Commit**。
4. 等几分钟构建完成，Space 页面就会显示控制台。

服务器版的设置（都在 `Dockerfile` 里，一般不用改）：

| 环境变量 | 作用 | 默认 |
| --- | --- | --- |
| `SPC_LAB_DEMO=1` | 开启演示模式（关掉 AI 等，见上） | 已开启 |
| `SPC_LAB_MULTIUSER=1` | 多用户：必须注册登录，每个账号只看到自己的数据，数据按账号加密（见使用手册第 9 节） | 已开启 |
| `SPC_LAB_INVITE` | 设置后注册要填这个邀请码（在 Space 的 Settings → Variables and secrets 里加成 Secret） | 不设（任何人可注册） |
| `SPC_LAB_DEMO_SHARED=1` | 只在关掉多用户（`SPC_LAB_MULTIUSER=0`）时起作用：横幅提醒“所有访客共用数据，请勿上传私密数据” | 已开启 |
| `SPC_LAB_DEMO_RESET_MIN` | 只在关掉多用户时起作用：每隔多少分钟清空所有访客的数据并重新放入示例数据 | 60 |
| `SPC_LAB_DEMO_HOSTS` | 只接受这些域名的访问（逗号分隔）；不设则接受任何域名 | 不设 |

服务器版运行的是 `huggingface/run_demo.py`：与本机版同一套网页服务，只是允许外网访问（仍拒绝跨站请求），
并开启演示模式和多用户登录。本机版的安全设置（只接受本机访问）没有任何改变。

隐私提醒：Space 的网址是 https，密码和数据在网络上是加密传输的；硬盘上的数据按账号加密。但访客**登录期间**，
他的数据在服务器内存里是明文，能控制这台服务器的人在技术上可以读取；免费 Space 重启后 `/tmp` 里的账号和数据会消失。
登录请用 Space 的独立网址（`https://用户名-空间名.hf.space`）：嵌在 huggingface.co 页面里时，浏览器往往不让保存登录 Cookie。

---

## 文件一览

| 文件 | 作用 |
| --- | --- |
| `demo/build_demo.py` | 生成纯静态演示站（只用 Python 标准库；生成接口清单时需要 numpy） |
| `demo/demo-shim.js` | 页面里的垫片：拦截 `/api` 请求、显示横幅和加载提示 |
| `demo/demo-worker.js` | 后台计算线程：Pyodide + numpy 运行控制台的 Python 代码 |
| `huggingface/prepare_space.py` | 整理 Hugging Face Space 需要的文件 |
| `huggingface/Dockerfile` | Space 的容器配置 |
| `huggingface/run_demo.py` | 服务器版演示站的入口 |
| `../.github/workflows/pages-demo.yml` | 手动运行的 GitHub Pages 发布流程 |
| `../spc-lab/spc_lab/studio/demo.py` | 演示模式：拒绝联网和读本机文件的功能、缩小计算规模、不开服务直接调用接口 |
