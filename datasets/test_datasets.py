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
                text_cols = {"site_name", "date"}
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
        for name in ("uci_secom", "tep_braatz", "qcc_pistonrings", "cwru_bearing"):
            self.assertIn(name, out)


if __name__ == "__main__":
    unittest.main()
