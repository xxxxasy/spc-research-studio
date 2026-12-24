# 真实浏览器验收测试（tests_e2e）

这里的用例启动**真实的控制台服务**，用**真实的 Chrome** 打开网页，像普通用户一样点按钮、选下拉框、上传文件、下载文件，
再检查屏幕上显示的数字和下载下来的文件。以前 `spc-lab/tests/test_panels.py` 用的是假页面（FAKE_DOM），
真实浏览器里的事件冒泡、样式、下载这类问题测不出来；这套测试补上这一块。

## 每个用例都会检查

- 页面上该出现的结果（表格、图、提示文字）出现了，关键数字和独立计算的值一致（测试里自己用 numpy 按教科书公式或文献值算，不调软件的函数）；
- 浏览器控制台没有 error / warning、页面没有未捕获的异常、没有 4xx / 5xx 网络请求（例外写在 `conftest.py` 的 `ALLOWED` 里，每条都写了原因）；
- 结束时截图（`截图/用例名--序号-步骤.png`），中途关键步骤也截。

## 5 条主流程

| 文件 | 内容 |
|---|---|
| `test_01_import.py` | 导入四份 CSV（正常、中文列名、缺失值、常数列）→ 原始预览 → 列概况和 numpy 对照 → 保存到我的数据集 → 刷新页面、重启服务后还在（中文、英文界面各一遍） |
| `test_02_control_charts.py` | I-MR、X̄-R、EWMA、CUSUM 的 CL / UCL / LCL 和教科书公式对照；换数据集后旧结果变灰、写“旧结果”、加入报告不可点（中文、英文界面各一遍） |
| `test_03_arl.py` | 三张图校准到同一 ARL₀ = 370：验证 ARL₀ 在通过带内，h 和文献值对照；偏移扫描出表出图 |
| `test_04_nn_causal.py` | 神经网络编辑器：模板、结构摘要（参数个数自己算）、训练并校准；因果数据集：生成带故障标签的数据，标签和 τ 对得上；多图对比带标签模式（含神经网络图） |
| `test_05_export.py` | 导出 Word / 网页报告、CSV、项目文件、zip，文件都能打开；在新窗口删掉数据后打开项目文件，数据集和报告都回来 |

## 在 GitHub 上跑（推荐，不用在自己电脑上装任何东西）

`.github/workflows/e2e.yml`：推送到 `main` 或 `claude/acceptance*`、每个 pull request、或在 Actions 页面手动
“Run workflow”时运行。结果推到分支 `claude/acceptance-results`（每次覆盖）：

- `RUN.txt`：运行编号、提交号；
- `summary.json`：每个用例的名字、状态（通过 / 有问题 / 没测）、耗时、错误、浏览器报错、截图名、没通过的检查项；
- `junit.xml`、`pytest.txt`（完整输出）、`server.log`（控制台服务日志，令牌已打码）、`screenshots/`、`downloads/`（下载的文件）。

取回结果：`git fetch origin claude/acceptance-results && git checkout FETCH_HEAD -- .`（在一个空目录里）。

## 在自己电脑上跑

需要 Python 3.10+、Google Chrome，以及 `pip install pytest playwright numpy`（不用 `playwright install`，用电脑上装的 Chrome）。
在仓库根目录：

```
python -m pytest tests_e2e -v
```

- 测试会自己启动一个控制台（随机端口、临时数据目录），**不会碰你正在用的控制台和 ~/.spc-lab**；
- `E2E_HEADED=1` 能看到浏览器窗口，`E2E_SLOWMO=300` 每步停 0.3 秒；
- 结果在 `tests_e2e/_out/`。

## 写新用例的约定

- 元素按可见文字、role、label 找（`get_by_role`、`get_by_label`、`get_by_text`），不绑颜色、版式、样式类；
  结果区可以用它的 id（`#ccOut` 这样的结果容器）限定范围；
- 用 `ui.check(条件, "哪里不对：显示了什么、应该是什么")` 做软检查：不满足时记下、继续往下测，用例结束时一起报；
- 期望值自己算（numpy、教科书公式、文献值），不调软件里的函数；
- 每个用例自己准备数据（数据集名称带用例名），不依赖别的用例留下的东西。
