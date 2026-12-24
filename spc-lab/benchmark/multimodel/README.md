# 多模型对比任务集（CIE / JMS 论文的证据实验）

同一批 23 道 SPC 计算题，分别让各个模型“只靠对话”（A 臂）和“在控制台里调用平台功能”（B 臂；可选 C 臂 = B + `skills_zh.md` 的方法说明）作答，自动评分并记下 token 和花费。

| 文件 | 内容 |
|---|---|
| `tasks.json` | 23 道题：题目、答案字段、参考答案、相对容差 |
| `reference_answers.json` | 参考答案（与 tasks.json 里的相同） |
| `ref_answers.R` | 参考答案的 R 脚本（spc、qcc、MSQC、stats 独立算出，不用控制台的数字） |
| `datasets.json` | 题目用到的 7 份公开数据：官方下载地址、SHA-256、许可、引用；哪道题用哪份 |
| `models.json` | 模型 ID、官网单价（附网址和读取日期）、预算上限、试算参数 |
| `skills_zh.md` | C 臂附加的方法说明（默认不跑） |
| `MANIFEST.sha256` | 上面这些文件的哈希（测试会检查任务集和参考答案没有被改动） |

数据的许可是 GPL（R 包 qcc、MSQC、R 自带 datasets），按仓库 `datasets/README.md` 的规矩**不放进仓库**：`prepare-data` 从官方来源下载到结果文件夹并按哈希校验。

运行器：`python3 -m spc_lab.experiments.multimodel`（代码在 `spc_lab/experiments/multimodel/`，测试 `tests/test_multimodel.py`）。Mac 上可以直接双击 `spc-lab/运行多模型对比.command`。

```bash
python3 -m spc_lab.experiments.multimodel prepare-data        # 下载数据（一次）
python3 -m spc_lab.experiments.multimodel run --dry-run       # 只打印计划和花费估算，不发请求
python3 -m spc_lab.experiments.multimodel run --mock          # 假的 AI 服务走一遍（不联网、不花钱）
python3 -m spc_lab.experiments.multimodel run                 # 付费运行（输入 yes 确认；有预算上限；可断点续跑）
```

密钥只从环境变量（`ANTHROPIC_API_KEY`、`DEEPSEEK_API_KEY`）或控制台“AI 助手”页已保存的密钥读取，不写进任何文件，也不打印。
结果默认写在 `~/spc-multimodel-results/`（不在仓库里）。
