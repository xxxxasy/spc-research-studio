"""Smoke tests for the dataset catalog (standard library only).

Run from the repository root:

    python -m unittest datasets/test_datasets.py -v
or
    python datasets/test_datasets.py
"""

import csv
import hashlib
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")

# folder -> (csv file, rows without header, columns, original file, sha256 of original)
EXPECTED = {
    "nist_lithography": ("lithography.csv", 450, 7, "LITHOGRA.DAT",
                         "2381cc1939f40981667dad3f29a00d64229d9433f3695eb73cb1b8fa88d723b4"),
    "nist_wafer_defects": ("wafer_defects.csv", 25, 2, "MONITOR-6_3_3_1.DAT",
                           "dfa60fcb32fb9ffd1a42f181bed373b5dd5102d90c25b133089a5f36a425631a"),
    "nist_aerosol_particle_size": ("particle_size.csv", 559, 5, "NEGIZ4.DAT",
                                   "1a4811911eefbc3ce273f22fd65d14f89c899a695ab122766e03ec63936d15c7"),
    "nist_bj_series_f": ("series_f.csv", 70, 2, "F_SERIES.DAT",
                         "74cc73a31c9cbfaadfaedda41b2e39c434d64b6fe607eb9b43b34dcce4b17b7b"),
    "nist_gas_furnace": ("gas_furnace.csv", 296, 3, "GAS_FURNACE.DAT",
                         "68f91286295f1a76972eeeeb3df61b1fb85b6d635e14a5e87f7b000fb6a78eb7"),
    "nist_resistivity_gauge": ("resistivity_gauge.csv", 300, 9, "MPC61.DAT",
                               "9783ed26cdc06f611a0f3242c29d2ce7734d1eb49c25bfc3a49dcc8d009b45f0"),
    "nist_standard_resistor": ("standard_resistor.csv", 1000, 5, "DZIUBA1.DAT",
                               "ccec9e416d96a843e173f2d6f102658a95a023101a850f07bac574c906dd9b47"),
    "nist_heat_flow_meter": ("heat_flow_meter.csv", 195, 2, "ZARR13.DAT",
                             "2c4fac895d0691d9601d8427e7a9a2c756941438af375dbd36b0a63629110ed2"),
    "nist_filter_transmittance": ("filter_transmittance.csv", 50, 2, "MAVRO.DAT",
                                  "9728e314cfe20b0951fa2e5ee8d72cb595c21747189bfeb9efe346fcd1a78d06"),
    "nist_josephson_cryothermometry": ("cryothermometry.csv", 700, 2, "SOULEN.DAT",
                                       "e82672946aa2f86319d751f9ec513be3f446994929e4869a26bcebc31ab14678"),
    "nist_ceramic_strength": ("ceramic_strength.csv", 480, 16, "JAHANMI2.DAT",
                              "906986f31920abba463c684ba54fb893ac36d94335f77e610631f41f72c82aec"),
    # NAB: the CSV itself is the unmodified original
    "nab_machine_temperature": ("machine_temperature_system_failure.csv", 22695, 2, "machine_temperature_system_failure.csv",
                                "92bf5b87fc7f9bba8ca0b7ec63ccaac8cb4a1371a258e8c29a10ae9c018d82a4"),
}


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    return rows[0], rows[1:]


class CommittedData(unittest.TestCase):
    def test_csv_shapes_and_numbers(self):
        for folder, (name, nrows, ncols, _orig, _sha) in EXPECTED.items():
            with self.subTest(folder=folder):
                header, rows = read_csv(os.path.join(DATA, folder, name))
                self.assertEqual(len(header), ncols)
                self.assertEqual(len(rows), nrows)
                for r in rows:
                    self.assertEqual(len(r), ncols)
                # every column except text columns must parse as a number
                text_cols = {"site_name", "date", "timestamp"}
                for j, col in enumerate(header):
                    if col in text_cols:
                        continue
                    for r in rows:
                        float(r[j])

    def test_originals_unchanged(self):
        for folder, (_name, _n, _c, orig, sha) in EXPECTED.items():
            with self.subTest(folder=folder):
                with open(os.path.join(DATA, folder, orig), "rb") as f:
                    self.assertEqual(hashlib.sha256(f.read()).hexdigest(), sha)
                self.assertTrue(os.path.exists(os.path.join(DATA, folder, "SOURCE.txt")))

    def test_known_values(self):
        # Checks against numbers printed in the NIST/SEMATECH e-Handbook.
        _, rows = read_csv(os.path.join(DATA, "nist_wafer_defects", "wafer_defects.csv"))
        self.assertEqual(sum(int(r[1]) for r in rows), 400)  # c-bar = 16 on page pmc331
        _, rows = read_csv(os.path.join(DATA, "nist_lithography", "lithography.csv"))
        mean = sum(float(r[4]) for r in rows) / len(rows)
        self.assertAlmostEqual(mean, 2.53228, places=5)  # page pmc612
        # EDA case studies (chapter 1.4): sample means printed in the handbook
        # (pages eda4283, eda4263, eda4243, eda42a3)
        for folder, col, want, places in (("nist_heat_flow_meter", 1, 9.261460, 5), ("nist_filter_transmittance", 1, 2.001857, 5),
                                          ("nist_josephson_cryothermometry", 1, 2898.562, 2)):
            _, rows = read_csv(os.path.join(DATA, folder, EXPECTED[folder][0]))
            self.assertAlmostEqual(sum(float(r[col]) for r in rows) / len(rows), want, places=places, msg=folder)
        _, rows = read_csv(os.path.join(DATA, "nist_ceramic_strength", "ceramic_strength.csv"))
        for batch, want in (("1", 688.9987), ("2", 611.1559)):  # batch means on page eda42a3
            v = [float(r[4]) for r in rows if r[13] == batch]
            self.assertEqual(len(v), 240)
            self.assertAlmostEqual(sum(v) / len(v), want, places=3)

    def test_licenses_kept_with_data(self):
        self.assertTrue(os.path.exists(os.path.join(DATA, "nab_machine_temperature", "LICENSE.txt")))  # MIT notice
        with open(os.path.join(DATA, "nab_machine_temperature", "anomaly_windows.csv"), encoding="utf-8") as f:
            self.assertEqual(len(list(csv.reader(f))), 5)

    def test_committed_size_budget(self):
        total = 0
        for root, _dirs, files in os.walk(DATA):
            for fn in files:
                size = os.path.getsize(os.path.join(root, fn))
                self.assertLessEqual(size, 2 * 1024 * 1024, fn)
                total += size
        self.assertLessEqual(total, 10 * 1024 * 1024)


class DownloadScript(unittest.TestCase):
    def test_list_runs(self):
        out = subprocess.run(
            [sys.executable, "-I", os.path.join(HERE, "download.py"), "--list"],
            capture_output=True, text=True, timeout=60, check=True,
        ).stdout
        for name in EXPECTED:
            self.assertIn(name, out)
        for name in ("uci_secom", "tep_braatz", "qcc_pistonrings", "cwru_bearing", "skab", "nasa_cmapss"):
            self.assertIn(name, out)


def _load_script():
    import importlib.util
    spec = importlib.util.spec_from_file_location("_dl_under_test", os.path.join(HERE, "download.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_dl_under_test"] = mod
    spec.loader.exec_module(mod)
    return mod


class CatalogFields(unittest.TestCase):
    def test_every_entry_documented(self):
        mod = _load_script()
        for d in mod.CATALOG:
            with self.subTest(d.name):
                self.assertTrue(d.title_zh and d.use_zh)
                self.assertTrue(d.license and d.attribution and d.approx_size)
                self.assertTrue(d.source_page.startswith("https://") and d.link.startswith("https://"))
                if d.in_repo:
                    self.assertTrue(os.path.isdir(os.path.join(DATA, d.name)))
                    self.assertTrue(os.path.exists(os.path.join(DATA, d.name, "SOURCE.txt")))
                if d.app_download:  # only where the license allows copying and the files are small
                    self.assertFalse(d.manual_note or d.in_repo)
                    self.assertTrue("GPL" in d.license or "CC BY" in d.license)
                    known = [f.size for f in d.files if f.size]
                    self.assertLessEqual(sum(known), 5 * 1024 * 1024)
        self.assertGreaterEqual(len(mod.SITES), 8)

    def test_catalog_json_in_sync(self):
        import json
        mod = _load_script()
        with open(os.path.join(DATA, "catalog.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), json.loads(json.dumps(mod.catalog_json())),
                             "run: python3 datasets/download.py --write-json")


class Converters(unittest.TestCase):
    """The UCI converters on tiny files in the original layout (no network)."""

    def setUp(self):
        import tempfile
        self.mod = _load_script()
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, name, text):
        os.makedirs(os.path.join(self.tmp, os.path.dirname(name)), exist_ok=True)
        with open(os.path.join(self.tmp, name), "w", encoding="latin-1") as f:
            f.write(text)

    def test_synthetic_control(self):
        self.write("synthetic_control.data", "".join(" ".join(str(30 + i + j) for j in range(60)) + "\n" for i in range(600)))
        out = self.mod.convert_uci_synthetic_control(self.tmp)
        header, rows = read_csv(out[0])
        self.assertEqual(header[:3], ["series", "pattern", "x1"])
        self.assertEqual(len(header), 62)
        self.assertEqual((rows[0][1], rows[150][1], rows[599][1]), ("normal", "cyclic", "downward_shift"))

    def test_steel_plates(self):
        cols = self.mod._STEEL_COLUMNS
        line = "\t".join(["1"] * 27 + ["0", "0", "1", "0", "0", "0", "0"]) + "\n"
        self.write("Faults.NNA", line * 3)
        self.write("Faults27x7_var", "\n".join(cols) + "\n")
        header, rows = read_csv(self.mod.convert_uci_steel_plates(self.tmp)[0])
        self.assertEqual(header[-1], "fault")
        self.assertEqual(rows[0][-1], "K_Scatch")
        self.write("Faults.NNA", "1\t2\n")
        with self.assertRaises(RuntimeError):
            self.mod.convert_uci_steel_plates(self.tmp)

    def test_secom_split_under_column_limit(self):
        self.write("sub/secom.data", "".join(" ".join("NaN" if j == 3 else str(j) for j in range(590)) + "\n" for _ in range(4)))
        self.write("sub/secom_labels.data", '-1 "19/07/2008 11:55:00"\n1 "19/07/2008 12:32:00"\n-1 "=cmd()"\n-1 "19/07/2008 13:17:00"\n')
        out = self.mod.convert_uci_secom(os.path.join(self.tmp))
        self.assertEqual(len(out), 2)
        h1, r1 = read_csv(out[0])
        h2, r2 = read_csv(out[1])
        self.assertLessEqual(len(h1), 500)
        self.assertEqual(len(h1) + len(h2) - 6, 590)
        self.assertEqual(r1[1][1:3], ["19/07/2008 12:32:00", "1"])
        self.assertEqual(r1[2][1], "")          # odd text in the label file is dropped
        self.assertEqual(r1[0][3 + 3], "")      # NaN -> empty (missing)

    def test_rejects_non_numbers(self):
        self.write("synthetic_control.data", "1 2 =HYPERLINK(1)\n")
        with self.assertRaises(ValueError):
            self.mod.convert_uci_synthetic_control(self.tmp)


if __name__ == "__main__":
    unittest.main()
