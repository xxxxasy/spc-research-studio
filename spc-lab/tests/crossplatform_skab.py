"""跨平台一致性：水泵（SKAB）33 次试验里孤立森林、自编码器的结果（GitHub Actions 的 ml-repro 工作流在各平台上运行）。

数据当场从 SKAB 作者的 GitHub 仓库下载，按 SHA-256 核对是论文用的同一份；两个温度取一阶差分、其余原值，去掉第 1 行
（与论文案例相同）。请求与论文表 7 的“多图对比 → 带标签的实际数据”相同（目标 ARL₀ = 200，种子 20261212，
第一阶段 399 行，正态模拟校准），图的排列与论文的复核脚本相同（孤立森林在第 4 个位置，自编码器在第 5 个）。
输出每次试验的控制限、误报、故障前误报、检出、延迟和报警位置的摘要，最后一行是 RESULT_JSON。

用法：python tests/crossplatform_skab.py [并行进程数] [输出 JSON 文件]
"""
import csv
import hashlib
import io
import json
import os
import platform
import sys
import tempfile
import time
import urllib.request
from collections import OrderedDict

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("SPC_LAB_HOME", tempfile.mkdtemp(prefix="spc-xp-"))
# SPC_LAB_SRC 可指向另一份 spc-lab 目录（例如修改前的版本），用同一个脚本比较前后
sys.path.insert(0, os.environ.get("SPC_LAB_SRC") or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

SHA = {
    "valve1/0": "16af3f71313a23dd33d9b7b8065d836d05c3f9257588881cc7fbe07c076d9dc8",
    "valve1/1": "fe4493bf805baef4e6dfb864094275d8cc2ea80a16b3735e2752b18b6aefd812",
    "valve1/2": "90492413469261886c8896c327241448df5da73fd7739cabfec8dd82de3c0ce4",
    "valve1/3": "cb6afea108eddfd8447307e405f86bbb764b8d8e9130d7849a46e1303e19b8b2",
    "valve1/4": "983aed9dc09991a57911091373c580e1b86d06aa983cd51678f108fd8d709654",
    "valve1/5": "78974991ec87b7f9b9b6b2944f4b525468a9beb36c59b06cd7650d9a15eca14a",
    "valve1/6": "97469c0e0c9c0e0ee5d30794f1f36c6785df5816a112a8b16c59637e8c894685",
    "valve1/7": "ca2c9c6d6fa302c642acec6fbedac495bd12fececeee0a755d45a54e340e0f30",
    "valve1/8": "0c4afb92248b5b35b4c9d734a91ed8318346901f04579074903730569e60416c",
    "valve1/9": "2aa1ae1b2ff505caecda24802b877dc686924bbbeeb7e7db4faa261efb5ed5bd",
    "valve1/10": "ee16be8e4b870c779491e3d1dc9e0ecbfaf29eb013e032abff7a33f2cbbfe2ad",
    "valve1/11": "89660fae4ed5c918db014409bbbc29f498fd99c7e956fab2620d18dea700a973",
    "valve1/12": "90adfa9bc86d4556e6a4ce734436fd5685af79c189cd9828f8df75a7f468ce07",
    "valve1/13": "d6cb6a97437215d3066a87e1fcc5fa4e68017629c043c5315920e3cf1060841c",
    "valve1/14": "5f0bb9bc33c5e6c259263e32e25915c4d24c82b0a94554d48808626da05c1d71",
    "valve1/15": "75cc86ab25d7091eee024739fa06d048753480d5d7d1507077231cab4f1b7a7e",
    "valve2/0": "a6670e7a68c7c6ba62c649bd9d350633e80db624578e9529f2b736ced5e32bde",
    "valve2/1": "b35d27f664eb0851ab73e5eb06633404c7eeaf532edff7e40c68eb9379f2012b",
    "valve2/2": "2c3005cf28b88db715b7f4694e826ff252cba4dbb1eba679b040961f80477e60",
    "valve2/3": "86927555d5c523e587d41500bd5dee4e2468289ec1b988ac17755aeae697d7f8",
    "other/1": "3beaf861bdfe9b4f4eff8e7567c1dd3f506fbd0ce667fc9399d04bd2dc70623d",
    "other/3": "f3c19a89f74f62a475c246b9263f161f7a734dd88304de803939cebaa55c7ebd",
    "other/4": "56ca23f4eb61d1347d079eb9a35c60a59b8b64e160c00dd0c2ec69e0df0b2a4b",
    "other/5": "7347b326df3a92c0810c69add0e5621939af7a1c1cb4755081d088e72d36920f",
    "other/6": "eb8f05622a62c855040ea358b87be35fb1a4a3720ba0610569bab384db4b6e04",
    "other/7": "1bee14f49bfc817ba2c335fb427baa71153d8f8ab52e72652f15f74e4b77daec",
    "other/8": "12c138ed99c198e0a7ece886fe01bfd16bbdde206fad6c5d74322b6b9d6488d0",
    "other/9": "11c4514b0bc706acff637fea6707ad9258ac878fe9dff3d0b11d2b618d94d8ea",
    "other/10": "72683644f6f17689f619076a66a9ec02cbc0502bd669924c4c33951d1bdad9b0",
    "other/11": "98a2fff3b6516205ae2e12f2dd30d7f08465fe4321a1bd5cf823396985ecb37b",
    "other/12": "b0882efbcf2669223ae78bee61c9f10074a9b2375f0e86b8957ae5ce4aad1e72",
    "other/13": "b3f1da02064d11234836a9fa1a2536bb0d3b6c6998ab60b0b71869b98e94d860",
    "other/14": "c7f361e55397cc9efd4a76b6876111eda79b650d10aeb007342ca5972152eaef"
}
RAW = ["Accelerometer1RMS", "Accelerometer2RMS", "Current", "Pressure", "Temperature", "Thermocouple", "Voltage",
       "Volume Flow RateRMS"]
NAMES = ["Acc1", "Acc2", "Current", "Pressure", "dTemp", "dThermo", "Voltage", "Flow"]
CHARTS = [
    {"type": "library", "method": "hotelling_t2", "params": {}, "residual": False},
    {"type": "library", "method": "mewma", "params": {}, "residual": False},
    {"type": "library", "method": "mcusum", "params": {}, "residual": False},
    {"type": "library", "method": "isolation_forest",
     "params": {"n_trees": 100, "subsample": 256, "n_train": 500, "smooth": 1, "seed": 1}, "residual": False},
    {"type": "library", "method": "autoencoder",
     "params": {"bottleneck": 0, "epochs": 1500, "lr": 0.01, "weight_decay": 0.0001, "n_train": 500, "smooth": 1,
                "seed": 1}, "residual": False},
]
URL = "https://raw.githubusercontent.com/waico/SKAB/master/data/{}.csv"


def load(run):
    b = None
    for k in range(4):
        try:
            b = urllib.request.urlopen(URL.format(run), timeout=60).read()
            break
        except OSError:
            time.sleep(5 * (k + 1))
    if b is None:
        raise RuntimeError("下载失败：" + run)
    if hashlib.sha256(b).hexdigest() != SHA[run]:
        raise RuntimeError("SKAB 文件和论文用的不是同一份：" + run)
    rows = list(csv.DictReader(io.StringIO(b.decode("utf-8")), delimiter=";"))
    X = np.array([[float(r[c]) for c in RAW] for r in rows])
    lab = np.array([float(r["anomaly"]) for r in rows])
    Y = np.column_stack([np.diff(X[:, j]) if j in (4, 5) else X[1:, j] for j in range(8)])
    return Y, lab[1:]


def one(run):
    from spc_lab.charts.ml import _TRAINED
    from spc_lab.studio import compare
    from spc_lab.studio.store import STORE
    _TRAINED.clear()
    Y, lab = load(run)
    cols = OrderedDict((n, Y[:, j]) for j, n in enumerate(NAMES))
    cols["anomaly"] = lab
    ds = STORE.add("SKAB " + run, cols, "imported").id
    t = time.time()
    r = compare.labeled({"mode": "labeled", "dataset": ds, "columns": NAMES, "label": "anomaly",
                         "calibration": "simulated", "target_arl0": 200, "seed": 20261212, "phase1": 399,
                         "charts": CHARTS})
    f0 = int(np.argmax(lab == 1))
    out = {"run": run, "data_sha": hashlib.sha256(np.ascontiguousarray(Y).tobytes()).hexdigest()[:16],
           "seconds": round(time.time() - t, 1)}
    for row, st in zip(r["results"], r["stats"]):
        if row["name"].startswith(("isolation_forest", "autoencoder")):
            key = "iforest" if row["name"].startswith("isolation") else "ae"
            al = st["alarms"]
            out[key] = {"h": row["h"], "fa": row["false_alarms"], "pre": sum(1 for i in al if 399 <= i < f0),
                        "det": row["segments_detected"], "delay": row["median_delay"], "n_alarms": len(al),
                        "alarms_sha": hashlib.sha256(json.dumps(al).encode()).hexdigest()[:16]}
    print(json.dumps(out, ensure_ascii=False), flush=True)
    return out


def main():
    nproc = int(sys.argv[1]) if len(sys.argv) > 1 else (os.cpu_count() or 1)
    runs = list(SHA)
    if nproc > 1:
        from multiprocessing import get_context
        with get_context("spawn").Pool(nproc) as pool:
            res = pool.map(one, runs, chunksize=1)
    else:
        res = [one(r) for r in runs]
    tot = {}
    for k in ("iforest", "ae"):
        d = [x[k]["delay"] for x in res if x[k]["delay"] is not None]
        tot[k] = {"fa": sum(x[k]["fa"] for x in res), "pre": sum(x[k]["pre"] for x in res),
                  "det": sum(x[k]["det"] for x in res), "median_delay": float(np.median(d)) if d else None}
    import spc_lab
    summary = {"code": os.path.abspath(os.path.dirname(spc_lab.__file__)), "platform": platform.platform(), "machine": platform.machine(), "python": platform.python_version(),
               "numpy": np.__version__, "totals": tot, "runs": res}
    print("TOTALS", json.dumps(tot, ensure_ascii=False))
    print("RESULT_JSON " + json.dumps(summary, ensure_ascii=False, separators=(",", ":")))
    if len(sys.argv) > 2:
        with open(sys.argv[2], "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
