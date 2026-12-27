# SPC Research Console: quick start

The SPC Research Console is a statistical process control (SPC) application that runs on your own computer. In one browser page you can compare control charts by simulation, draw classical control charts, assess process capability, run tests and forecasts, monitor multivariate processes, explain alarms and export reports. All computation is done by the `spc-lab` Python engine, validated against the R `spc` package. Nothing is uploaded.

Switch the interface to English with the button at the top right. Your own data, column names and AI conversations are not translated.

## Installers (recommended)

- **Requirements**: macOS 14 (Sonoma) or later, Apple silicon or Intel (macOS 13 and older cannot open the app because the bundled numpy needs macOS 14); Windows 10/11 64-bit (not yet fully tested on real machines). No Python needed.
- **Download**: from the repository's **Releases** page once a version is published (no login, files do not expire, with `SHA256SUMS.txt`). Until then, from **Actions → 桌面安装包（Mac / Windows）** → latest green run → **Artifacts** (needs a GitHub login; files are kept for 30 days).
- **First launch**: the installers are not paid-signed. Mac: double-click once, then System Settings → Privacy & Security → Open Anyway. Windows: More info → Run anyway.
- The console opens in its own window (or your browser). Do not type `127.0.0.1:8765` yourself: the address carries a one-time token from the launcher, and without it you only see a "please open from the launcher" page.
- **Your data**: My datasets, custom statistics, local plugins, paper drafts and settings live in `~/.spc-lab` and survive closing and updating. Imported or generated datasets that you have not saved are temporary. Exports open a Save As dialog, or go to your Downloads folder if the dialog cannot open; the notice at the bottom right shows the path.
- **Updating**: save temporary datasets to My datasets, quit the old version, install the new one. See [CHANGELOG.md](../CHANGELOG.md).

## Run from source

You need Python 3.10 or newer.

- **macOS**: double-click `安装 SPC 科研控制台.command` ("Install SPC Research Console") in the repository root. It creates an isolated environment in `spc-lab/.venv`, installs numpy, runs a quick self-check, optionally puts a launcher on your Desktop, and opens the console. Afterwards, double-click `spc-lab/启动控制台.command` ("Start console"). If macOS says the developer cannot be verified, right-click the file in Finder and choose Open.
- **Windows**: double-click `spc-lab/启动控制台-Windows.bat` (not yet tested on Windows).
- **Command line**:

```bash
cd spc-lab
python3 -m venv .venv && . .venv/bin/activate
pip install -e .
spc-studio                 # same as: python -m spc_lab.studio
spc-studio --check         # quick self-check only
```

The console opens in your browser at an address with a one-time token (printed in the terminal, starting with <http://127.0.0.1:8765/>); if that port is busy it picks a free one and tells you.

## First steps

The **Tutorials** page in the console has follow-along tutorials using the built-in sample data. The dataset list is empty the first time you open the console: samples are loaded only when you ask for them. **Load sample data** on the **Data** page adds ten (three NIST measurement sets and seven simulated sets with fixed seeds); **Run example** on a page and the button under each tutorial load just the one they use. A five-minute start:

1. Open **Control charts** and click **Run example: X̄-R chart of the shaft diameter**. It loads the sample and draws the chart. For your own data, click **Import a file** on the **Data** page first.
2. Read the **Interpretation** above the chart: a one-line conclusion, criteria (✓ / ✗), findings, cautions and next steps. It is rule-based and works offline.
3. Click **+ Add to report**, open **Report & project**, click **Write draft by rules** and **Export Word**.

## Pages

| Page | What it does |
|---|---|
| Single path & ARL | Processes (i.i.d., AR(1), non-normal, multivariate), faults and a library of charts (EWMA, CUSUM, MEWMA, MCUSUM, T², PCA, machine-learning charts); single paths and Monte Carlo ARL with common ARL₀ calibration |
| Data | Import CSV / Excel, simulate data, select columns, drop missing rows, stack wide data, add subgroups |
| Control charts | I-MR, X̄-R, X̄-S, P, NP, U, C, Laney P′/U′, Z-MR, run chart, Pareto, with run rules |
| Statistical analysis | Normality tests, capability (Cp, Cpk, Pp, Ppk, Cpm, PPM, Box-Cox), 12 hypothesis tests |
| Multi-chart comparison & fault localization | ARL₀, ARL₁, detection rate, delay, false alarms and fault localisation, on simulated or labelled data |
| Forecasting models | Trend regression, ARIMA, Holt-Winters, grey GM(1,1), prediction intervals and residual charts |
| Optimal control chart design | Genetic algorithm, particle swarm, simulated annealing and grid search for EWMA / CUSUM parameters; economic X̄ design |
| Multivariate & measurement systems | Hotelling T², PCA (T² and SPE), gauge R&R, ANOVA with Tukey comparisons |
| Explainable alarms | Where a change began, what kind of change, which variable, and which past fault it resembles |
| One-click flows | Run several analyses in one go; save your own sequence and rerun it on new data |
| Diagrams | Flowcharts and research roadmaps from plain text, laid out automatically |
| AI assistant | With your own Claude or OpenAI key, the AI calls the console's 19 analysis functions; ✦ Ask AI on every page sends that page's latest result |
| Report & project | Rule-based Methods / Results / Discussion draft (optionally polished by AI), Word / PDF / HTML export, project save and restore |

## Privacy and AI

The console listens only on 127.0.0.1. Only when you configure an API key and ask the AI assistant are your question and result summaries sent to the provider you chose, billed to your account. The key stays in memory unless you tick "remember", which stores it in `~/.spc-lab/assistant.json` (readable only by your user).

## More

- Full manual (Chinese): [`docs/使用手册.md`](使用手册.md)
- Developer notes (Chinese): [`docs/开发者说明.md`](开发者说明.md)
- Engine, validation and tests: [`spc-lab/README.md`](../spc-lab/README.md)
- The repository has no open-source licence yet; until one is added, others have no permission to reuse the code.
