#!/usr/bin/env python3
"""Download public SPC research datasets that are NOT stored in this repository.

Usage (run from the repository root):

    python datasets/download.py --list          # list every dataset in the catalog
    python datasets/download.py NAME            # download NAME into datasets/downloads/NAME/
    python datasets/download.py NAME --yes      # same, without the confirmation question

Only the Python 3.10+ standard library is used.

Safety notes
------------
* Downloaded files are treated as untrusted data. This script never executes,
  imports or unpickles anything it downloads. It only writes bytes to disk,
  checks SHA-256 hashes, extracts zip files with path checks, and (for the qcc
  ``.rda`` files) parses R's plain data format into CSV.
* Every file whose SHA-256 was recorded when the catalog was written is
  verified; a mismatch deletes the file and stops with an error.
* Some sources could not be reached when the catalog was written
  (2026-12-12), so their hashes are unknown (``sha256=None``). For those the
  script prints the hash it computed so you can record it.
* You are responsible for following each dataset's license / terms of use.
"""

from __future__ import annotations

import argparse
import bz2
import csv
import gzip
import hashlib
import io
import lzma
import os
import shutil
import struct
import sys
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass, field

HERE = os.path.dirname(os.path.abspath(__file__))
DOWNLOAD_ROOT = os.path.join(HERE, "downloads")
IN_REPO_ROOT = os.path.join(HERE, "data")

USER_AGENT = "spc-research-studio-dataset-downloader/1.0 (+python-urllib)"
CHUNK = 1 << 16
# Hard limits so a bad or hostile server cannot fill the disk.
MAX_UNZIPPED_BYTES = 3 * 1024**3  # 3 GiB per archive
MAX_RDA_BYTES = 50 * 1024**2  # 50 MiB decompressed for .rda files


@dataclass
class RemoteFile:
    url: str
    filename: str
    sha256: str | None = None  # None = not verified when the catalog was written
    size: int | None = None  # bytes, if known
    unzip: bool = False  # extract after download (safe extraction)
    rda_to_csv: bool = False  # convert an R .rda data frame to CSV


@dataclass
class Dataset:
    name: str
    title: str
    kind: str
    source_page: str
    license: str
    license_url: str
    attribution: str
    approx_size: str
    in_repo: bool = False
    files: list[RemoteFile] = field(default_factory=list)
    manual_note: str = ""  # set when the files cannot be fetched automatically
    notes: str = ""
    # ---- fields used by the console's "public dataset catalog" (spc-lab, data page) ----
    title_zh: str = ""  # short Chinese title
    use_zh: str = ""  # one line: what SPC research it suits
    link: str = ""  # official page where a person can download it by hand (defaults to source_page)
    app_download: bool = False  # the console may download it ("下载到我的电脑"): license allows, files small
    convert: str = ""  # post-processing that writes a CSV the console can load (see CONVERTERS)


GH_DATAPLOT = "https://raw.githubusercontent.com/usnistgov/dataplot/master/lib/data/"
GH_QCC = "https://raw.githubusercontent.com/luca-scr/qcc/master/data/"
GH_TEP = "https://raw.githubusercontent.com/camaramm/tennessee-eastman-profBraatz/master/"
NIST_LICENSE = "NIST-PD (public domain in the US, 17 U.S.C. 105); see Dataplot LICENSE.txt and https://www.nist.gov/open/license"
NIST_ATTR = "Source: National Institute of Standards and Technology (NIST), NIST/SEMATECH e-Handbook of Statistical Methods / Dataplot."
QCC_LICENSE = "GPL (>= 2) (license of the R package qcc; data originally from D.C. Montgomery, Introduction to Statistical Quality Control)"
QCC_ATTR = "Scrucca, L. qcc: Quality Control Charts (R package). Data from Montgomery, D.C., Introduction to Statistical Quality Control."
UCI_LICENSE = "CC BY 4.0 (Creative Commons Attribution 4.0 International)"
UCI_LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"


def _nist(name, title, kind, filename, sha, size, page, notes=""):
    return Dataset(
        name=name, title=title, kind=kind, source_page=page,
        license=NIST_LICENSE, license_url="https://www.nist.gov/open/license",
        attribution=NIST_ATTR, approx_size=f"{size / 1024:.0f} KB", in_repo=True,
        files=[RemoteFile(GH_DATAPLOT + filename, filename, sha, size)], notes=notes,
    )


_TEP_FILES = [
    ("d00.dat", "4c3c0b11eefacf93e5d2529e2866d7a625e37aa9153d0f95fae17a6c9e560deb", 416049),
    ("d00_te.dat", "57d56da4199e3d73582855d810be1d13d931386fd728bf1694798c7b0a03678c", 799680),
    ("d01.dat", "b0da22ac7561d82b0ba0b48bf87d2b3a8655cb23a3dc37330dd03cdd126c387c", 399840),
    ("d01_te.dat", "e7e6992fb39664e739fccbc001a1c5d5f7cb21829544f734ca3f282c26f680e5", 799680),
    ("d02.dat", "af1a46ba3a5482be3e7b143606f22ae509138544af2a2d0eb7389459257f8179", 399840),
    ("d02_te.dat", "a34bd9c3693fa96bd3ee533fb7fbe29a9d226a4e3250b585ef1308e1136dbfb0", 799680),
    ("d03.dat", "df39c57bdac7ea476ee236c289e0f59b0cbf868adfbbbaf213f692d8cd96e52a", 399840),
    ("d03_te.dat", "b7bf6f2ed7cff0a5577898b009edd252b9bdf6ee9ff7dbeacf9af9aa4c6abace", 799680),
    ("d04.dat", "346702fce33d9707f0b4ec5b8f533ccb08be60313607d5156d7e237b80a87b3f", 399840),
    ("d04_te.dat", "1ccb488dd5feac11aad54623451168abef066229e685872597897800363916f9", 799680),
    ("d05.dat", "3a47bfce4010ce0c634ae828409cce657ecd03bf0c4d59f8dd4a3d4f792f493f", 399840),
    ("d05_te.dat", "1def7258a2865aeead699d52c8cf926fbf34c1467aaf298121987ab858fd0888", 799680),
    ("d06.dat", "ff0882a44bb74f5d2d1a864425ac7e5ae82420391c7060232cefc08ad5bf7331", 399840),
    ("d06_te.dat", "8a3adc7121eaa9b9300c27f9c57a8ab356315401cb964310a4a8244dd34bf79d", 799680),
    ("d07.dat", "e3fd272ed53f899ab0c8278c7eede55418b01a2339b5fcff14a87fefaa3d181d", 399840),
    ("d07_te.dat", "e01b7c81daf9fccc4495cbde5658296918276b3c078044893f6e945dd91d3446", 799680),
    ("d08.dat", "4817735e339449bec909d1cbe77e421acc79c7357b8c6b5bb82c6e5788b72449", 399840),
    ("d08_te.dat", "c0637f02f23b79890b43cfee9604818ad6d7f81532223d76acf1da0d6e2a2cc1", 799680),
    ("d09.dat", "cb9146da760cdd52cad575d745413a5cfb4b447af2db9fb6a424cf6881ff0fcd", 399840),
    ("d09_te.dat", "513df6c3a4fd48e0eaddb0002cd8cdab3a78a5c83c47883bb52d2dc6c2472428", 799680),
    ("d10.dat", "e08697b5d074aea2345434bc4d26296f5dbdbb7efbf37a1bbee292b2ce765e8f", 399840),
    ("d10_te.dat", "3a278be79d8d111fc60be3cfb4f961c28e2dc632f17eb519886aa0f95864ffc6", 799680),
    ("d11.dat", "8294734d6f6e8f6b8643b9dc72f38ce40afd868d30dee9368a0d26b963a0af9f", 399840),
    ("d11_te.dat", "6d60a4c932d918e1ab26ae5d16320936a665f3aad3f05482d23f5c4550b9f29a", 799680),
    ("d12.dat", "62fcb3c71c0eda8eaaaf707f35296e60b17baaf9a9aef588687532cf4c560d38", 399840),
    ("d12_te.dat", "2180fcecb01d1b110b429ba2969d6b18dcc625599e3640e54f69afa32dccbe50", 799680),
    ("d13.dat", "f755d4ab6dc1d30e36c2e4604eeb0baff4b91032f487398b97fb1220eda861dd", 399840),
    ("d13_te.dat", "2e34e0c427d6e41d77d6cae76550b7e95004f9f13bc093278ecf5c282a1c9f03", 799680),
    ("d14.dat", "29fda7d5cae58cb7240e569e2d2d436371d077d282187d9205c7dc01df8755af", 399840),
    ("d14_te.dat", "e8976d056c0769cebbcec3bcba89d2468040ccae7acbea55ebc3b2e56b217396", 799680),
    ("d15.dat", "4c82fe0864cce2521e91a2c3e59d8630627c5e633cffe83f5e34ebc9901b5bca", 399840),
    ("d15_te.dat", "a7242b956837bec8ca7f224d01805247f2aea6ea868eaa064e068b5c0761b1e5", 799680),
    ("d16.dat", "ca1dfc5e31292052e83dcf6b4f60a73da197eb8a47e65d908ed7ac3cbcccb007", 399840),
    ("d16_te.dat", "8381d7371aac49b498e7bf93149b77a0a6bbeffe73520881dcbe8ae96277244d", 799680),
    ("d17.dat", "596aad6421a64d257bfa098cd5c4664d46dc49d88d1bad86cbc9518e6cd69e42", 399840),
    ("d17_te.dat", "27d2d72052064e3cbb7a45df8073f15bb83b77403f532616e73c8869b043e7c9", 799680),
    ("d18.dat", "b4d182c070036104cf150bc33f7aa879805f19943eb298bc05bdc8647dc70291", 399840),
    ("d18_te.dat", "1db5b93a7daa58ed1b641845b58ad818546ced7f3de866c086da18a7ebef5041", 799680),
    ("d19.dat", "ee3d2a50285cb3ba5e52ec05ea7cb39dc2b574bec592af9d44c192be132aeea6", 399840),
    ("d19_te.dat", "c24dd77f787f89347273addc8a453d79f0b99edd64d43be11a5e0907bd515c5f", 799680),
    ("d20.dat", "acdfe6c256fa6de74a811d6c7df1b710a9f0ed60f48242be92f3fa30db3df6b3", 399840),
    ("d20_te.dat", "e54035eda95311f13dd095f87607d97a89b7541afa2a3f68af098f33a5e2e6e5", 799680),
    ("d21.dat", "f34a9fefffef04ef1f49b3fb74e3def0010cda27a8577d814dd50604e2f8dc09", 399840),
    ("d21_te.dat", "b6823aa09638cd59cb168bc24f991b6d4d557d8aea62b0b2a87ee67c21ba5a83", 799680),
]

CATALOG: list[Dataset] = [
    # ---------------- In the repository (NIST, public domain) ----------------
    _nist("nist_lithography", "NIST/SEMATECH lithography line width (cassette/wafer/site)",
          "univariate continuous, rational subgroups (Xbar-R/S, variance components)",
          "LITHOGRA.DAT", "2381cc1939f40981667dad3f29a00d64229d9433f3695eb73cb1b8fa88d723b4", 24864,
          "https://itl.nist.gov/div898/handbook/pmc/section6/pmc61.htm"),
    _nist("nist_wafer_defects", "NIST wafer defect counts (25 wafers x 100 chips)",
          "count / attribute (c chart)",
          "MONITOR-6_3_3_1.DAT", "dfa60fcb32fb9ffd1a42f181bed373b5dd5102d90c25b133089a5f36a425631a", 778,
          "https://itl.nist.gov/div898/handbook/pmc/section3/pmc331.htm"),
    _nist("nist_aerosol_particle_size", "NIST aerosol mini-spray dryer particle size (Negiz)",
          "autocorrelated time series (ARIMA residual charts, EWMA)",
          "NEGIZ4.DAT", "1a4811911eefbc3ce273f22fd65d14f89c899a695ab122766e03ec63936d15c7", 46855,
          "https://itl.nist.gov/div898/handbook/pmc/section6/pmc62.htm"),
    _nist("nist_bj_series_f", "Box-Jenkins Series F: 70 batch chemical process yields",
          "autocorrelated time series (negative lag-1 autocorrelation)",
          "F_SERIES.DAT", "74cc73a31c9cbfaadfaedda41b2e39c434d64b6fe607eb9b43b34dcce4b17b7b", 754,
          "https://itl.nist.gov/div898/handbook/pmc/section4/pmc449.htm",
          notes="Values originally published in Box & Jenkins (1970); NIST redistributes them."),
    _nist("nist_gas_furnace", "Box-Jenkins Series J: gas furnace input gas rate and output CO2",
          "bivariate time series (input-output, transfer function)",
          "GAS_FURNACE.DAT", "68f91286295f1a76972eeeeb3df61b1fb85b6d635e14a5e87f7b000fb6a78eb7", 5858,
          "https://itl.nist.gov/div898/handbook/pmc/section4/pmc451.htm",
          notes="Values originally published in Box, Jenkins & Reinsel (1994); NIST redistributes them."),
    _nist("nist_resistivity_gauge", "NIST resistivity gauge study (5 probes, 5 wafers, 2 runs)",
          "measurement system analysis, nested/crossed factors",
          "MPC61.DAT", "9783ed26cdc06f611a0f3242c29d2ce7734d1eb49c25bfc3a49dcc8d009b45f0", 22806,
          "https://itl.nist.gov/div898/handbook/mpc/section6/mpc61.htm"),
    _nist("nist_standard_resistor", "NIST standard resistor, 1000 measurements 1980-1985 (Dziuba)",
          "long univariate series with drift (I-MR, trend, CUSUM)",
          "DZIUBA1.DAT", "ccec9e416d96a843e173f2d6f102658a95a023101a850f07bac574c906dd9b47", 20044,
          "https://itl.nist.gov/div898/handbook/datasets.htm"),
    # ---------------- qcc (GPL) - download only ----------------
    Dataset(
        name="qcc_pistonrings", title="Piston ring inside diameters (Montgomery), 40 samples x 5",
        kind="univariate continuous, subgroups n=5 (Xbar-R/S, Phase I/II via 'trial')",
        source_page="https://github.com/luca-scr/qcc", license=QCC_LICENSE,
        license_url="https://www.gnu.org/licenses/old-licenses/gpl-2.0.html", attribution=QCC_ATTR,
        approx_size="1 KB (.rda)",
        files=[RemoteFile(GH_QCC + "pistonrings.rda", "pistonrings.rda",
                          "196f38622408b4d883632af0ec6f4dd5b3aa095a3ade8fafad094bfceef0ae86", 898, rda_to_csv=True)]),
    Dataset(
        name="qcc_orangejuice", title="Orange juice can nonconforming counts (Montgomery)",
        kind="attribute (p / np chart, Phase I/II via 'trial')",
        source_page="https://github.com/luca-scr/qcc", license=QCC_LICENSE,
        license_url="https://www.gnu.org/licenses/old-licenses/gpl-2.0.html", attribution=QCC_ATTR,
        approx_size="1 KB (.rda)",
        files=[RemoteFile(GH_QCC + "orangejuice.rda", "orangejuice.rda",
                          "7b7b4165e79fca242cd7dd94bc41933d6ac84543e4c5bbb4a958f0de0f8f55f0", 332, rda_to_csv=True)]),
    Dataset(
        name="qcc_circuit", title="Circuit board nonconformities (Montgomery)",
        kind="count (c chart)",
        source_page="https://github.com/luca-scr/qcc", license=QCC_LICENSE,
        license_url="https://www.gnu.org/licenses/old-licenses/gpl-2.0.html", attribution=QCC_ATTR,
        approx_size="1 KB (.rda)",
        files=[RemoteFile(GH_QCC + "circuit.rda", "circuit.rda",
                          "3a48c478c658e1df5b57826e75235aeb7a7a0c5871ed39f315ed1d7bae38c602", 306, rda_to_csv=True)]),
    Dataset(
        name="qcc_pcmanufact", title="Personal computer manufacturing nonconformities (Montgomery)",
        kind="count per unit (u chart)",
        source_page="https://github.com/luca-scr/qcc", license=QCC_LICENSE,
        license_url="https://www.gnu.org/licenses/old-licenses/gpl-2.0.html", attribution=QCC_ATTR,
        approx_size="1 KB (.rda)",
        files=[RemoteFile(GH_QCC + "pcmanufact.rda", "pcmanufact.rda",
                          "83b276646cb24a456a1440c1cd054603af4c50f06d387d29866cd52545e7c87d", 192, rda_to_csv=True)]),
    # ---------------- UCI (CC BY 4.0) - download only ----------------
    Dataset(
        name="uci_synthetic_control", title="Synthetic Control Chart Time Series (Alcock 1999)",
        kind="control chart pattern recognition (6 labeled patterns)",
        source_page="https://archive.ics.uci.edu/dataset/139/synthetic+control+chart+time+series",
        license=UCI_LICENSE, license_url=UCI_LICENSE_URL,
        attribution="Alcock, R. (1999). Synthetic Control Chart Time Series [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C59G75",
        approx_size="348 KB zip",
        files=[RemoteFile("https://archive.ics.uci.edu/static/public/139/synthetic+control+chart+time+series.zip",
                          "synthetic_control_chart_time_series.zip", None, None, unzip=True)]),
    Dataset(
        name="uci_secom", title="SECOM semiconductor manufacturing (590 sensors, pass/fail)",
        kind="high-dimensional multivariate, labeled failures, timestamps, missing values",
        source_page="https://archive.ics.uci.edu/dataset/179/secom",
        license=UCI_LICENSE, license_url=UCI_LICENSE_URL,
        attribution="McCann, M. & Johnston, A. (2008). SECOM [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C54305",
        approx_size="1.9 MB zip (5.1 MB unzipped)",
        files=[RemoteFile("https://archive.ics.uci.edu/static/public/179/secom.zip", "secom.zip", None, None, unzip=True)]),
    Dataset(
        name="uci_hydraulic", title="Condition monitoring of hydraulic systems (Helwig et al.)",
        kind="multivariate multi-rate sensor cycles, 4 labeled component conditions",
        source_page="https://archive.ics.uci.edu/dataset/447/condition+monitoring+of+hydraulic+systems",
        license=UCI_LICENSE, license_url=UCI_LICENSE_URL,
        attribution="Helwig, N., Pignanelli, E., & Schuetze, A. (2015). Condition monitoring of hydraulic systems [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5CW21",
        approx_size="73 MB zip (~1 GB unzipped)",
        files=[RemoteFile("https://archive.ics.uci.edu/static/public/447/condition+monitoring+of+hydraulic+systems.zip",
                          "condition_monitoring_of_hydraulic_systems.zip", None, None, unzip=True)]),
    Dataset(
        name="uci_steel_plates", title="Steel Plates Faults (7 fault classes, 27 features)",
        kind="multivariate, labeled defect types (classification / diagnosis)",
        source_page="https://archive.ics.uci.edu/dataset/198/steel+plates+faults",
        license=UCI_LICENSE, license_url=UCI_LICENSE_URL,
        attribution="Buscema, M., Terzi, S., & Tastle, W. (2010). Steel Plates Faults [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5J88N",
        approx_size="99 KB zip",
        files=[RemoteFile("https://archive.ics.uci.edu/static/public/198/steel+plates+faults.zip",
                          "steel_plates_faults.zip", None, None, unzip=True)]),
    # ---------------- Tennessee Eastman ----------------
    Dataset(
        name="tep_braatz", title="Tennessee Eastman Process, Braatz group data (d00-d21, train/test)",
        kind="multivariate process (52 variables), 21 labeled faults",
        source_page="https://github.com/camaramm/tennessee-eastman-profBraatz",
        license="Not clearly stated for the data files (third-party GitHub mirror of the Braatz group files; the Fortran code carries a University of Illinois permissive license)",
        license_url="https://github.com/camaramm/tennessee-eastman-profBraatz",
        attribution="Downs & Vogel (1993) Computers & Chemical Engineering 17:245-255; Chiang, Russell & Braatz (2001) Fault Detection and Diagnosis in Industrial Systems, Springer.",
        approx_size="26 MB (44 text files)",
        files=[RemoteFile(GH_TEP + f, f, h, s) for f, h, s in _TEP_FILES],
        notes="d00.dat is stored transposed (52 rows x 500 columns); all other files are samples x 52."),
    Dataset(
        name="tep_rieth", title="Additional Tennessee Eastman simulation data (Rieth et al. 2017)",
        kind="multivariate process, 20 faults x 500 runs, large",
        source_page="https://doi.org/10.7910/DVN/6C3JR1",
        license="Not verified (Harvard Dataverse page could not be read on 2026-12-12)",
        license_url="https://doi.org/10.7910/DVN/6C3JR1",
        attribution="Rieth, C. A., Amsel, B. D., Tran, R., & Cook, M. B. (2017). Additional Tennessee Eastman Process Simulation Data for Anomaly Detection Evaluation. Harvard Dataverse. doi:10.7910/DVN/6C3JR1",
        approx_size="several GB (R .RData files)",
        manual_note="Open the DOI page in a browser, read the terms shown there, and download the files manually into datasets/downloads/tep_rieth/."),
    # ---------------- Bearings ----------------
    Dataset(
        name="cwru_bearing", title="CWRU Bearing Data Center: normal + 0.007 in. faults at 0 HP (12k drive end)",
        kind="vibration signals, labeled bearing faults (inner race / ball / outer race)",
        source_page="https://engineering.case.edu/bearingdatacenter",
        license="No license or terms of use stated on the data pages (checked 2026-12-12); page footer: (c) Case Western Reserve University",
        license_url="https://engineering.case.edu/bearingdatacenter",
        attribution="Case Western Reserve University Bearing Data Center, https://engineering.case.edu/bearingdatacenter",
        approx_size="about 4-6 MB per .mat file",
        files=[
            RemoteFile("https://engineering.case.edu/sites/default/files/97.mat", "97_normal_0hp.mat"),
            RemoteFile("https://engineering.case.edu/sites/default/files/105.mat", "105_IR007_0hp.mat"),
            RemoteFile("https://engineering.case.edu/sites/default/files/118.mat", "118_B007_0hp.mat"),
            RemoteFile("https://engineering.case.edu/sites/default/files/130.mat", "130_OR007at6_0hp.mat"),
        ],
        notes="MATLAB .mat files; read them with scipy.io.loadmat (scipy is not part of the standard library)."),
]

GH_NAB = "https://raw.githubusercontent.com/numenta/NAB/master/"
GH_SKAB = "https://raw.githubusercontent.com/waico/SKAB/master/data/"
NASA_PCOE = "https://www.nasa.gov/content/prognostics-center-of-excellence-data-set-repository"
NASA_TERMS = ("No explicit license on NASA's repository page (checked 2026-12-15); it says users employ the data at "
              "their own risk and asks publications to acknowledge the repository and the data donors")

CATALOG += [
    # ---------------- In the repository (added 2026-12-15) ----------------
    _nist("nist_heat_flow_meter", "NIST heat flow meter calibration factor (Zarr), 195 observations",
          "univariate series, in-control calibration (I-MR baseline, randomness checks)",
          "ZARR13.DAT", "2c4fac895d0691d9601d8427e7a9a2c756941438af375dbd36b0a63629110ed2", 2280,
          "https://www.itl.nist.gov/div898/handbook/eda/section4/eda4281.htm"),
    _nist("nist_filter_transmittance", "NIST filter transmittance (Mavrodineanu), 50 observations",
          "short univariate series with autocorrelation / drift",
          "MAVRO.DAT", "9728e314cfe20b0951fa2e5ee8d72cb595c21747189bfeb9efe346fcd1a78d06", 1388,
          "https://www.itl.nist.gov/div898/handbook/eda/section4/eda4261.htm"),
    _nist("nist_josephson_cryothermometry", "NIST Josephson junction cryothermometry voltage counts (Soulen), 700 observations",
          "discrete-valued (integer) univariate series",
          "SOULEN.DAT", "e82672946aa2f86319d751f9ec513be3f446994929e4869a26bcebc31ab14678", 4525,
          "https://www.itl.nist.gov/div898/handbook/eda/section4/eda4241.htm"),
    _nist("nist_ceramic_strength", "NIST ceramic strength: machining factors, 8 labs, 2 batches (Jahanmir), longitudinal half",
          "designed experiment with nuisance factors (ANOVA, lab/batch effects)",
          "JAHANMI2.DAT", "906986f31920abba463c684ba54fb893ac36d94335f77e610631f41f72c82aec", 33063,
          "https://www.itl.nist.gov/div898/handbook/eda/section4/eda42a1.htm"),
    Dataset(
        name="nab_machine_temperature",
        title="NAB realKnownCause: industrial machine temperature with a catastrophic failure (5-min samples)",
        kind="univariate sensor series, 22695 points, 4 labeled anomaly windows",
        source_page="https://github.com/numenta/NAB",
        license="MIT (license of the Numenta Anomaly Benchmark repository; keep LICENSE.txt with copies)",
        license_url="https://github.com/numenta/NAB/blob/master/LICENSE.txt",
        attribution="Ahmad, S., Lavin, A., Purdy, S., & Agha, Z. (2017). Unsupervised real-time anomaly detection for streaming data. Neurocomputing 262:134-147. Data: Numenta Anomaly Benchmark, https://github.com/numenta/NAB",
        approx_size="715 KB", in_repo=True,
        files=[RemoteFile(GH_NAB + "data/realKnownCause/machine_temperature_system_failure.csv",
                          "machine_temperature_system_failure.csv",
                          "92bf5b87fc7f9bba8ca0b7ec63ccaac8cb4a1371a258e8c29a10ae9c018d82a4", 732223)],
        notes="Anomaly windows (from NAB labels/combined_windows.json) are in datasets/data/nab_machine_temperature/anomaly_windows.csv."),
    # ---------------- Download only ----------------
    Dataset(
        name="skab", title="Skoltech Anomaly Benchmark (SKAB): water-circulation testbed, 8 sensors, labeled anomalies",
        kind="multivariate sensor series (1 s), anomaly and changepoint labels",
        source_page="https://github.com/waico/SKAB",
        license="GPL-3.0 (license of the SKAB repository)",
        license_url="https://github.com/waico/SKAB/blob/master/LICENSE",
        attribution="Katser, I. D., & Kozitsin, V. O. (2020). Skoltech Anomaly Benchmark (SKAB). Kaggle. https://doi.org/10.34740/KAGGLE/DSV/1693952",
        approx_size="1.2 MB (5 of the 35 CSV files)",
        files=[
            RemoteFile(GH_SKAB + "anomaly-free/anomaly-free.csv", "anomaly-free.csv",
                       "7641a8742957100ef424dd97adfb3eeab27d4d180645fe2b3c49b7f7146ae9a6", 814703),
            RemoteFile(GH_SKAB + "valve1/0.csv", "valve1_0.csv",
                       "16af3f71313a23dd33d9b7b8065d836d05c3f9257588881cc7fbe07c076d9dc8", 110346),
            RemoteFile(GH_SKAB + "valve1/1.csv", "valve1_1.csv",
                       "fe4493bf805baef4e6dfb864094275d8cc2ea80a16b3735e2752b18b6aefd812", 110330),
            RemoteFile(GH_SKAB + "valve2/0.csv", "valve2_0.csv",
                       "a6670e7a68c7c6ba62c649bd9d350633e80db624578e9529f2b736ced5e32bde", 109156),
            RemoteFile(GH_SKAB + "other/13.csv", "other_13.csv",
                       "b3f1da02064d11234836a9fa1a2536bb0d3b6c6998ab60b0b71869b98e94d860", 87634),
        ],
        notes="Semicolon-separated CSV. anomaly-free.csv has no label columns; the others end with 'anomaly' and 'changepoint' (0/1). The full set (35 files) is in the repository."),
    Dataset(
        name="uci_gas_drift", title="Gas Sensor Array Drift (Vergara 2012), 16 sensors over 36 months",
        kind="multivariate features, 13910 samples in 10 time batches, slow sensor drift",
        source_page="https://archive.ics.uci.edu/dataset/224/gas+sensor+array+drift+dataset",
        license=UCI_LICENSE, license_url=UCI_LICENSE_URL,
        attribution="Vergara, A. (2012). Gas Sensor Array Drift Dataset [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5RP6W",
        approx_size="9.5 MB zip",
        files=[RemoteFile("https://archive.ics.uci.edu/static/public/224/gas+sensor+array+drift+dataset.zip",
                          "gas_sensor_array_drift_dataset.zip", None, None, unzip=True)],
        notes="Files are in a sparse 'label feature:value' text format, not CSV; convert before loading into the console."),
    Dataset(
        name="nasa_cmapss", title="NASA C-MAPSS turbofan engine degradation simulation (run-to-failure)",
        kind="multivariate degradation trajectories (21 sensors, 3 settings), 4 sub-datasets FD001-FD004",
        source_page=NASA_PCOE, license=NASA_TERMS, license_url=NASA_PCOE,
        attribution="Saxena, A., Goebel, K., Simon, D., & Eklund, N. (2008). Damage propagation modeling for aircraft engine run-to-failure simulation. PHM 2008. Data: NASA Prognostics Center of Excellence Data Set Repository.",
        approx_size="zip, size not verified (tens of MB)",
        manual_note="Open the link in a browser and download the zip into datasets/downloads/nasa_cmapss/.",
        notes="Text files, space separated, no header: unit, cycle, 3 operating settings, 21 sensors."),
    Dataset(
        name="nasa_ims_bearing", title="NASA / IMS bearing run-to-failure vibration data (Univ. of Cincinnati)",
        kind="vibration snapshots, 3 run-to-failure tests",
        source_page=NASA_PCOE, license=NASA_TERMS, license_url=NASA_PCOE,
        attribution="Qiu, H., Lee, J., Lin, J., & Yu, G. (2006). Wavelet filter-based weak signature detection method and its application on rolling element bearing prognostics. Journal of Sound and Vibration 289:1066-1090. Data: NASA Prognostics Center of Excellence Data Set Repository.",
        approx_size="large zip, size not verified (GB scale unpacked)",
        manual_note="Open the link in a browser and download the zip into datasets/downloads/nasa_ims_bearing/.",
        notes="Thousands of small text files, one per 1-second snapshot."),
    Dataset(
        name="tep_dtu_reinartz", title="Extended Tennessee Eastman reference data (Reinartz et al. 2021, DTU)",
        kind="multivariate process, 28 faults, 6 operating modes",
        source_page="https://data.dtu.dk/articles/dataset/Tennessee_Eastman_Reference_Data_for_Fault-Detection_and_Decision_Support_Systems/13385936",
        license="Not verified (the license was not readable on the page on 2026-12-15; check it in a browser)",
        license_url="https://data.dtu.dk/articles/dataset/Tennessee_Eastman_Reference_Data_for_Fault-Detection_and_Decision_Support_Systems/13385936",
        attribution="Reinartz, C., Kulahci, M., & Ravn, O. (2021). An extended Tennessee Eastman simulation dataset for fault-detection and decision support systems. Computers & Chemical Engineering (2021).",
        approx_size="large, size not verified",
        manual_note="Open the page in a browser, read the license shown there and download into datasets/downloads/tep_dtu_reinartz/."),
]

# Direct download links shown in the console for datasets that are only listed (big or no clear license).
_LINKS = {
    "nasa_cmapss": "https://phm-datasets.s3.amazonaws.com/NASA/6.+Turbofan+Engine+Degradation+Simulation+Data+Set.zip",
    "nasa_ims_bearing": "https://phm-datasets.s3.amazonaws.com/NASA/4.+Bearings.zip",
    "tep_rieth": "https://doi.org/10.7910/DVN/6C3JR1",
    "cwru_bearing": "https://engineering.case.edu/bearingdatacenter/download-data-file",
    "uci_hydraulic": "https://archive.ics.uci.edu/static/public/447/condition+monitoring+of+hydraulic+systems.zip",
    "uci_gas_drift": "https://archive.ics.uci.edu/static/public/224/gas+sensor+array+drift+dataset.zip",
    "uci_secom": "https://archive.ics.uci.edu/static/public/179/secom.zip",
    "uci_steel_plates": "https://archive.ics.uci.edu/static/public/198/steel+plates+faults.zip",
    "uci_synthetic_control": "https://archive.ics.uci.edu/static/public/139/synthetic+control+chart+time+series.zip",
    "tep_braatz": "https://github.com/camaramm/tennessee-eastman-profBraatz",
    "skab": "https://github.com/waico/SKAB",
}

# Chinese title and "what to study with it" for the console.
_ZH = {
    "nist_lithography": ("光刻线宽（NIST 实测）", "合理子组怎么分、Xbar-R/S 图、批次/晶圆/位置的方差分量"),
    "nist_wafer_defects": ("晶圆缺陷数（NIST 实测）", "C 图、泊松假设、过度离散"),
    "nist_aerosol_particle_size": ("喷雾干燥颗粒尺寸（NIST 实测）", "自相关数据的控制图：ARIMA 残差图、EWMA，普通 I-MR 图为何误报"),
    "nist_bj_series_f": ("Box-Jenkins 批次产率 Series F", "负自相关、小样本时间序列建模后再监控"),
    "nist_gas_furnace": ("燃气炉输入与输出 Series J", "输入-输出关系、传递函数、带滞后的双变量/因果监控"),
    "nist_resistivity_gauge": ("电阻率量具研究（NIST 实测）", "测量系统分析、多因素方差分量、检查标准的控制图"),
    "nist_standard_resistor": ("标准电阻 5 年漂移（NIST 实测）", "缓慢漂移、I-MR 图、CUSUM、趋势检测"),
    "nist_heat_flow_meter": ("热流计校准系数（NIST 实测）", "受控过程的基准：I-MR 图、随机性检验、正态性、能力分析"),
    "nist_filter_transmittance": ("滤光片透射率（NIST 实测）", "短序列里的自相关和漂移，Shewhart 图的前提是否成立"),
    "nist_josephson_cryothermometry": ("约瑟夫森结低温计读数（NIST 实测）", "整数读数（离散化）的单变量序列、分布与自相关"),
    "nist_ceramic_strength": ("陶瓷强度：加工因素试验（NIST 实测）", "带实验室/批次干扰因素的析因试验，方差分析"),
    "nab_machine_temperature": ("工业机器温度，含灾难性故障（NAB）", "真实传感器序列上的早期报警：EWMA/CUSUM、残差控制图、检出延迟"),
    "qcc_pistonrings": ("活塞环内径（Montgomery）", "Xbar-R/S 图，第一/第二阶段"),
    "qcc_orangejuice": ("橙汁罐不合格数（Montgomery）", "P/NP 图，第一/第二阶段"),
    "qcc_circuit": ("电路板不合格点数（Montgomery）", "C 图"),
    "qcc_pcmanufact": ("电脑制造不合格点数（Montgomery）", "U 图"),
    "uci_synthetic_control": ("合成控制图模式（UCI）", "控制图模式识别：正常、周期、趋势、阶跃"),
    "uci_secom": ("半导体制造 SECOM（UCI）", "高维多元监控、变量选择、缺失值、可解释故障检测"),
    "uci_hydraulic": ("液压系统状态监测（UCI）", "多传感器、多采样率的状态监测与退化诊断"),
    "uci_steel_plates": ("钢板缺陷（UCI）", "缺陷分类与可解释诊断（不是按时间排序的过程数据）"),
    "uci_gas_drift": ("气体传感器阵列漂移（UCI）", "传感器缓慢漂移、批次间分布变化"),
    "tep_braatz": ("田纳西-伊斯曼过程 TEP（Braatz 组）", "多元 SPC 基准：PCA 的 T²/Q 图、故障诊断、贡献图"),
    "tep_rieth": ("大规模 TEP 仿真（Rieth 等）", "大样本异常检测、深度学习基准"),
    "tep_dtu_reinartz": ("扩展 TEP 数据（DTU，Reinartz 等）", "多工况、28 种故障的过程监控"),
    "cwru_bearing": ("凯斯西储大学轴承振动", "振动特征提取后的控制图、轴承故障诊断"),
    "skab": ("Skoltech 异常基准 SKAB", "多传感器异常检测与变点检测，带 0/1 标签"),
    "nasa_cmapss": ("NASA 涡扇发动机退化仿真 C-MAPSS", "退化监控、剩余寿命、多元控制图的早期报警"),
    "nasa_ims_bearing": ("NASA / IMS 轴承全寿命振动", "全寿命退化监控、振动特征控制图"),
}
# The console may download these itself (license allows copying, files small); "convert" writes a loadable CSV.
_APP = {
    "qcc_pistonrings": "", "qcc_orangejuice": "", "qcc_circuit": "", "qcc_pcmanufact": "", "skab": "",
    "uci_synthetic_control": "uci_synthetic_control", "uci_steel_plates": "uci_steel_plates", "uci_secom": "uci_secom",
}
for _d in CATALOG:
    _d.title_zh, _d.use_zh = _ZH.get(_d.name, ("", ""))
    _d.link = _LINKS.get(_d.name, _d.source_page)
    if _d.name in _APP:
        _d.app_download, _d.convert = True, _APP[_d.name]

# Websites that collect public datasets useful for SPC research (URLs opened on 2026-12-15).
SITES = [
    {"name": "UCI Machine Learning Repository", "url": "https://archive.ics.uci.edu/",
     "zh": "老牌机器学习数据库，每个数据集写明许可（多为 CC BY 4.0）；SECOM、钢板缺陷、液压系统、合成控制图模式都在这里。"},
    {"name": "NIST/SEMATECH e-Handbook 数据集", "url": "https://www.itl.nist.gov/div898/handbook/datasets.htm",
     "zh": "美国 NIST 统计手册里所有案例的数据，公有领域；控制图、量具、时间序列的教科书级实测数据。"},
    {"name": "NASA 预测中心（PCoE）数据仓库", "url": NASA_PCOE,
     "zh": "发动机、轴承、电池、铣削等全寿命退化数据，适合退化监控和剩余寿命研究；页面直接给出 zip 下载。"},
    {"name": "PHM Society 数据挑战赛", "url": "https://phmsociety.org/data-challenge/",
     "zh": "故障诊断与健康管理学会历年竞赛数据（如 2015 年工业设备故障数据），多数要在页面上下载。"},
    {"name": "Harvard Dataverse", "url": "https://dataverse.harvard.edu/",
     "zh": "论文配套数据仓库，可引用、有 DOI；例如 Rieth 等的大规模 TEP 仿真数据。"},
    {"name": "Zenodo", "url": "https://zenodo.org/",
     "zh": "CERN 和 OpenAIRE 运营的开放仓库，很多过程监控论文把数据和代码放在这里，每条记录写明许可。"},
    {"name": "Kaggle Datasets", "url": "https://www.kaggle.com/datasets",
     "zh": "社区上传的数据很多（含 SKAB、传感器、制造数据），许可因数据集而异，转载的要追溯原始出处。"},
    {"name": "OpenML", "url": "https://www.openml.org/",
     "zh": "开放的机器学习数据和实验平台，可按任务和特征筛选，适合找分类/异常检测基准。"},
    {"name": "Hugging Face Datasets", "url": "https://huggingface.co/datasets",
     "zh": "大量数据集的目录；原 Papers with Code 网站已于 2025 年 7 月停止服务，其数据集索引的存档放在 Hugging Face 上。"},
    {"name": "GitHub", "url": "https://github.com/",
     "zh": "很多基准直接放在 GitHub（如 NAB、SKAB、TEP 镜像），下载链接稳定；注意仓库的许可可能是 GPL 等。"},
]

BY_NAME = {d.name: d for d in CATALOG}


# --------------------------------------------------------------------------- #
# Download helpers
# --------------------------------------------------------------------------- #
def sha256_of(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def _urlopen(req, timeout: float):
    """Open with the console's certificate rules (system trust store / certifi, never unverified,
    no https -> http redirects) when the console package is importable; else Python's default context."""
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(HERE), "spc-lab"))
        from spc_lab.studio import netsafe   # noqa: WPS433 (optional)
    except Exception:  # noqa: BLE001 - standalone use of this script
        netsafe = None
    finally:
        if sys.path and sys.path[0].endswith("spc-lab"):
            sys.path.pop(0)
    if netsafe is not None:
        return netsafe.urlopen(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


def fetch(url: str, dest: str, max_bytes: int) -> None:
    """Stream ``url`` to ``dest`` (via a temp file in the same folder)."""
    if not url.startswith("https://"):
        raise ValueError(f"refusing non-https URL: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(dest), prefix=".part-")
    try:
        # 先接管临时文件句柄：联网失败时句柄也会关掉，Windows 上才能删掉临时文件
        with os.fdopen(fd, "wb") as out, _urlopen(req, timeout=60) as resp:
            total = 0
            while True:
                chunk = resp.read(CHUNK)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise RuntimeError(f"download larger than limit ({max_bytes} bytes): {url}")
                out.write(chunk)
        os.replace(tmp, dest)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def safe_extract_zip(zip_path: str, target_dir: str) -> list[str]:
    """Extract a zip without allowing absolute paths, '..', or symlinks."""
    target_real = os.path.realpath(target_dir)
    written = []
    with zipfile.ZipFile(zip_path) as zf:
        total = sum(i.file_size for i in zf.infolist())
        if total > MAX_UNZIPPED_BYTES:
            raise RuntimeError(f"archive would unpack to {total} bytes, above the limit")
        for info in zf.infolist():
            name = info.filename.replace("\\", "/")
            parts = [p for p in name.split("/") if p not in ("", ".")]
            if name.startswith("/") or (len(name) > 1 and name[1] == ":") or ".." in parts:
                raise RuntimeError(f"unsafe path in archive: {info.filename!r}")
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise RuntimeError(f"symlink in archive refused: {info.filename!r}")
            dest = os.path.realpath(os.path.join(target_dir, *parts)) if parts else target_real
            if dest != target_real and not dest.startswith(target_real + os.sep):
                raise RuntimeError(f"unsafe path in archive: {info.filename!r}")
            if info.is_dir():
                os.makedirs(dest, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with zf.open(info) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out, CHUNK)
            os.chmod(dest, 0o644)  # never keep executable bits from the archive
            written.append(dest)
    return written


# --------------------------------------------------------------------------- #
# Minimal reader for R's XDR serialization (.rda) - data frames only
# --------------------------------------------------------------------------- #
class RdaError(Exception):
    pass


class _RReader:
    NILVALUE, SYMSXP, LISTSXP, CHARSXP, LGLSXP = 254, 1, 2, 9, 10
    INTSXP, REALSXP, STRSXP, VECSXP, REFSXP = 13, 14, 16, 19, 255
    ALTREP = 238
    NA_INT = -(2**31)

    def __init__(self, data: bytes):
        self.b = data
        self.i = 0
        self.refs: list = []
        self.depth = 0

    def _take(self, n: int) -> bytes:
        if n < 0 or self.i + n > len(self.b):
            raise RdaError("truncated .rda data")
        out = self.b[self.i:self.i + n]
        self.i += n
        return out

    def int(self) -> int:
        return struct.unpack(">i", self._take(4))[0]

    def length(self) -> int:
        n = self.int()
        if n == -1:
            hi, lo = self.int(), self.int()
            n = (hi << 32) + lo
        if n < 0 or n > len(self.b):
            raise RdaError("implausible vector length")
        return n

    def header(self):
        v = self.int()
        if v not in (2, 3):
            raise RdaError(f"unsupported serialization version {v}")
        self.int()
        self.int()
        if v == 3:
            self._take(self.int())  # native encoding name

    def item(self):
        self.depth += 1
        if self.depth > 200:
            raise RdaError("structure nested too deeply")
        try:
            return self._item()
        finally:
            self.depth -= 1

    def _charsxp_body(self):
        n = self.int()
        return None if n == -1 else self._take(n).decode("utf-8", "replace")

    def _attrs(self, has_attr):
        return self.item() if has_attr else None

    def _item(self):
        flags = self.int()
        t = flags & 0xFF
        has_attr, has_tag = bool(flags & (1 << 9)), bool(flags & (1 << 10))
        if t in (self.NILVALUE, 242, 241, 253, 252, 251, 247):  # NULL / special envs
            return None
        if t == self.REFSXP:
            idx = flags >> 8
            if idx == 0:
                idx = self.int()
            if not 1 <= idx <= len(self.refs):
                raise RdaError("bad reference")
            return self.refs[idx - 1]
        if t == self.SYMSXP:
            sym = ("sym", self.item())
            self.refs.append(sym)
            return sym
        if t == self.CHARSXP:
            return self._charsxp_body()
        if t == self.LISTSXP:
            out = []
            while True:
                attr = self._attrs(has_attr)
                tag = self.item() if has_tag else None
                car = self.item()
                out.append((tag[1] if isinstance(tag, tuple) else tag, car))
                del attr
                nxt = self.int()
                t2 = nxt & 0xFF
                if t2 == self.NILVALUE:
                    return ("pairlist", out)
                if t2 != self.LISTSXP:
                    raise RdaError("unexpected pairlist tail")
                has_attr, has_tag = bool(nxt & (1 << 9)), bool(nxt & (1 << 10))
        if t in (self.LGLSXP, self.INTSXP):
            n = self.length()
            vals = list(struct.unpack(f">{n}i", self._take(4 * n)))
            vals = [None if v == self.NA_INT else v for v in vals]
            if t == self.LGLSXP:
                vals = [None if v is None else bool(v) for v in vals]
            return self._vec("lgl" if t == self.LGLSXP else "int", vals, has_attr)
        if t == self.REALSXP:
            n = self.length()
            vals = list(struct.unpack(f">{n}d", self._take(8 * n)))
            vals = [None if v != v else v for v in vals]
            return self._vec("real", vals, has_attr)
        if t == self.STRSXP:
            n = self.length()
            vals = []
            for _ in range(n):
                self.int()  # CHARSXP flags
                vals.append(self._charsxp_body())
            return self._vec("str", vals, has_attr)
        if t == self.VECSXP:
            n = self.length()
            vals = [self.item() for _ in range(n)]
            return self._vec("list", vals, has_attr)
        if t == self.ALTREP:
            info = self.item()
            state = self.item()
            attr = self.item()
            cls = info[1][0][1][1] if isinstance(info, tuple) and info[0] == "pairlist" else None
            if cls in ("compact_intseq", "compact_realseq") and state and state[0] == "real":
                n, start, step = state[1][:3]
                seq = [start + k * step for k in range(int(n))]
                if cls == "compact_intseq":
                    seq = [int(v) for v in seq]
                return {"type": "int" if cls == "compact_intseq" else "real", "values": seq,
                        "attrs": _attr_dict(attr)}
            raise RdaError(f"unsupported ALTREP class {cls!r}")
        raise RdaError(f"unsupported R object type {t}")

    def _vec(self, kind, vals, has_attr):
        attrs = _attr_dict(self.item()) if has_attr else {}
        return {"type": kind, "values": vals, "attrs": attrs}


def _attr_dict(pl) -> dict:
    if not (isinstance(pl, tuple) and pl[0] == "pairlist"):
        return {}
    return {k: v for k, v in pl[1]}


def rda_to_csv(rda_path: str, out_dir: str) -> list[str]:
    """Convert each data frame stored in an .rda file to <name>.csv."""
    raw = open(rda_path, "rb").read()
    if raw[:3] == b"BZh":
        raw = bz2.BZ2Decompressor().decompress(raw, MAX_RDA_BYTES)
    elif raw[:2] == b"\x1f\x8b":
        raw = gzip.GzipFile(fileobj=io.BytesIO(raw)).read(MAX_RDA_BYTES)
    elif raw[:6] == b"\xfd7zXZ\x00":
        raw = lzma.LZMADecompressor().decompress(raw, MAX_RDA_BYTES)
    if not raw.startswith(b"RDX2\nX\n") and not raw.startswith(b"RDX3\nX\n"):
        raise RdaError("not an XDR .rda file")
    r = _RReader(raw[7:])
    r.header()
    top = r.item()
    if not (isinstance(top, tuple) and top[0] == "pairlist"):
        raise RdaError("unexpected .rda layout")
    written = []
    for name, obj in top[1]:
        if not (isinstance(obj, dict) and obj["type"] == "list"):
            print(f"  skipped object {name!r}: not a data frame")
            continue
        names = obj["attrs"].get("names", {}).get("values", [])
        cols = []
        for col in obj["values"]:
            vals = col["values"]
            levels = col["attrs"].get("levels")
            if levels is not None and col["type"] == "int":
                lv = levels["values"]
                vals = [None if v is None else lv[v - 1] for v in vals]
            cols.append(vals)
        if not cols or len({len(c) for c in cols}) != 1:
            print(f"  skipped object {name!r}: columns of unequal length")
            continue
        safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in str(name))
        path = os.path.join(out_dir, f"{safe}.csv")
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(names)
            for row in zip(*cols):
                w.writerow(["NA" if v is None else (repr(v) if isinstance(v, float) else v) for v in row])
        written.append(path)
    return written


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def print_list() -> None:
    print(f"{'NAME':28} {'WHERE':12} {'SIZE':26} KIND")
    for d in CATALOG:
        where = "in repo" if d.in_repo else ("manual" if d.manual_note else "download")
        print(f"{d.name:28} {where:12} {d.approx_size:26} {d.kind}")
    print("\nIn-repo data lives in datasets/data/<NAME>/. Download one with: python datasets/download.py NAME")


# --------------------------------------------------------------------------- #
# Converters: turn a few UCI files into CSV files the console can load
# --------------------------------------------------------------------------- #
def _find(out_dir: str, name: str) -> str | None:
    for root, _dirs, files in os.walk(out_dir):
        for fn in files:
            if fn.lower() == name.lower():
                return os.path.join(root, fn)
    return None


def _write_csv(path: str, header: list, rows) -> str:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)
    return path


def _num(tok: str) -> str:
    float(tok)  # raises ValueError on anything that is not a number (also rejects text injected into the file)
    return tok


_SYNTH_CLASSES = ["normal", "cyclic", "increasing_trend", "decreasing_trend", "upward_shift", "downward_shift"]


def convert_uci_synthetic_control(out_dir: str) -> list[str]:
    """synthetic_control.data: 600 rows x 60 values -> wide CSV with series id and pattern label."""
    src = _find(out_dir, "synthetic_control.data")
    if not src:
        return []
    rows = []
    for line in open(src, encoding="latin-1"):
        vals = line.split()
        if not vals:
            continue
        i = len(rows)
        rows.append([i + 1, _SYNTH_CLASSES[min(i // 100, 5)]] + [_num(v) for v in vals])
    width = max(len(r) for r in rows) - 2
    return [_write_csv(os.path.join(out_dir, "synthetic_control.csv"),
                       ["series", "pattern"] + [f"x{j + 1}" for j in range(width)], rows)]


_STEEL_COLUMNS = [
    "X_Minimum", "X_Maximum", "Y_Minimum", "Y_Maximum", "Pixels_Areas", "X_Perimeter", "Y_Perimeter",
    "Sum_of_Luminosity", "Minimum_of_Luminosity", "Maximum_of_Luminosity", "Length_of_Conveyer",
    "TypeOfSteel_A300", "TypeOfSteel_A400", "Steel_Plate_Thickness", "Edges_Index", "Empty_Index", "Square_Index",
    "Outside_X_Index", "Edges_X_Index", "Edges_Y_Index", "Outside_Global_Index", "LogOfAreas", "Log_X_Index",
    "Log_Y_Index", "Orientation_Index", "Luminosity_Index", "SigmoidOfAreas",
    "Pastry", "Z_Scratch", "K_Scatch", "Stains", "Dirtiness", "Bumps", "Other_Faults",
]


def convert_uci_steel_plates(out_dir: str) -> list[str]:
    """Faults.NNA (tab separated, no header) -> CSV with column names and one 'fault' column."""
    src = _find(out_dir, "Faults.NNA")
    if not src:
        return []
    names = list(_STEEL_COLUMNS)
    var = _find(out_dir, "Faults27x7_var")
    if var:
        got = [ln.strip() for ln in open(var, encoding="latin-1") if ln.strip()]
        if len(got) == len(names) and all(g.replace("_", "").isalnum() for g in got):
            names = got
    classes = names[27:]
    rows = []
    for line in open(src, encoding="latin-1"):
        vals = line.split()
        if not vals:
            continue
        if len(vals) != len(names):
            raise RuntimeError("Faults.NNA has an unexpected number of columns")
        vals = [_num(v) for v in vals]
        hit = [c for c, v in zip(classes, vals[27:]) if float(v) == 1]
        rows.append(vals + [hit[0] if hit else ""])
    return [_write_csv(os.path.join(out_dir, "steel_plates_faults.csv"), names + ["fault"], rows)]


def convert_uci_secom(out_dir: str) -> list[str]:
    """secom.data (590 space separated values, NaN for missing) + secom_labels.data -> one CSV."""
    src, lab = _find(out_dir, "secom.data"), _find(out_dir, "secom_labels.data")
    if not src:
        return []
    labels = []
    if lab:
        for line in open(lab, encoding="latin-1"):
            parts = line.strip().split(" ", 1)
            if parts and parts[0]:
                y = _num(parts[0])
                stamp = parts[1].strip().strip('"') if len(parts) > 1 else ""
                if any(ch in stamp for ch in "=+@,\r\n") or len(stamp) > 30:
                    stamp = ""  # keep only plain timestamps
                labels.append((y, stamp))
    rows, width = [], 0
    for i, line in enumerate(open(src, encoding="latin-1")):
        vals = line.split()
        if not vals:
            continue
        vals = ["" if v.lower() == "nan" else _num(v) for v in vals]
        width = max(width, len(vals))
        y, stamp = labels[i] if i < len(labels) else ("", "")
        rows.append((i + 1, stamp, y, vals))
    # The console accepts at most 500 columns per dataset, so the 590 sensors are split into two CSV files.
    half = (width + 1) // 2
    out = []
    for part, (a, b) in enumerate(((0, half), (half, width)), start=1):
        out.append(_write_csv(
            os.path.join(out_dir, f"secom_part{part}.csv"),
            ["row", "timestamp", "pass_fail"] + [f"s{j + 1}" for j in range(a, b)],
            ([r, st, y] + (v + [""] * (width - len(v)))[a:b] for r, st, y, v in rows)))
    return out


CONVERTERS = {
    "uci_synthetic_control": convert_uci_synthetic_control,
    "uci_steel_plates": convert_uci_steel_plates,
    "uci_secom": convert_uci_secom,
}


def fetch_dataset(d: Dataset, out_dir: str, log=print) -> int:
    """Download every file of ``d`` into ``out_dir`` (verify, unzip, convert). Returns 0 on success.
    Used by the command line below and by the console's "下载到我的电脑" button."""
    os.makedirs(out_dir, exist_ok=True)
    for rf in d.files:
        dest = os.path.join(out_dir, rf.filename)
        if os.path.exists(dest) and rf.sha256 and sha256_of(dest) == rf.sha256:
            log(f"  already present and verified: {rf.filename}")
        else:
            log(f"  downloading {rf.url}")
            limit = (rf.size * 2 + 1024) if rf.size else MAX_UNZIPPED_BYTES
            fetch(rf.url, dest, limit)
            got = sha256_of(dest)
            if rf.sha256 is None:
                log(f"  WARNING: no recorded SHA-256 for this file; computed {got}")
                log("           record it in download.py if you trust this copy.")
            elif got != rf.sha256:
                os.remove(dest)
                log(f"  ERROR: SHA-256 mismatch for {rf.filename}\n    expected {rf.sha256}\n    got      {got}")
                log("  The file was deleted. The source may have changed; check it before trusting it.")
                return 2
            else:
                log(f"  SHA-256 verified: {rf.filename}")
        if rf.unzip:
            files = safe_extract_zip(dest, out_dir)
            log(f"  extracted {len(files)} file(s)")
            for inner in list(files):  # UCI zips sometimes contain another zip
                if inner.lower().endswith(".zip"):
                    sub = os.path.splitext(inner)[0]
                    os.makedirs(sub, exist_ok=True)
                    log(f"  extracted {len(safe_extract_zip(inner, sub))} file(s) from {os.path.basename(inner)}")
        if rf.rda_to_csv:
            for p in rda_to_csv(dest, out_dir):
                log(f"  wrote {os.path.basename(p)}")
    conv = CONVERTERS.get(d.convert)
    if conv:
        for p in conv(out_dir):
            log(f"  wrote {os.path.basename(p)}")
    return 0


def download(d: Dataset, assume_yes: bool) -> int:
    print(f"Dataset : {d.title}")
    print(f"Source  : {d.source_page}")
    print(f"License : {d.license}")
    print(f"          {d.license_url}")
    print(f"Cite    : {d.attribution}")
    print("NOTE: you are responsible for following this license / terms of use.")
    if d.notes:
        print(f"Notes   : {d.notes}")
    if d.in_repo:
        print(f"\nThis dataset is already in the repository: {os.path.join(IN_REPO_ROOT, d.name)}")
        print("Downloading it again only re-fetches the original file to check provenance.")
    if d.manual_note:
        print(f"\nThis dataset cannot be downloaded automatically. {d.manual_note}")
        if d.link and d.link != d.source_page:
            print(f"Download link: {d.link}")
        return 0
    if not assume_yes:
        ans = input("\nContinue with the download? [y/N] ").strip().lower()
        if ans not in ("y", "yes"):
            print("Cancelled.")
            return 1
    out_dir = os.path.join(DOWNLOAD_ROOT, d.name)
    code = fetch_dataset(d, out_dir)
    if code == 0:
        print(f"\nDone. Files are in {out_dir}")
    return code


def catalog_json() -> dict:
    """The catalog as plain data (written to data/catalog.json so the console works without this script)."""
    keep = ("name", "title", "title_zh", "use_zh", "kind", "source_page", "link", "license", "license_url",
            "attribution", "approx_size", "in_repo", "manual_note", "notes", "app_download", "convert")
    out = []
    for d in CATALOG:
        item = {k: getattr(d, k) for k in keep}
        item["files"] = [{"url": f.url, "filename": f.filename, "sha256": f.sha256, "size": f.size} for f in d.files]
        out.append(item)
    return {"checked": "2026-12-15", "datasets": out, "sites": SITES}


CATALOG_JSON = os.path.join(IN_REPO_ROOT, "catalog.json")


def write_catalog_json() -> str:
    import json
    with open(CATALOG_JSON, "w", encoding="utf-8") as f:
        json.dump(catalog_json(), f, ensure_ascii=False, indent=1)
        f.write("\n")
    return CATALOG_JSON


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Download public SPC research datasets.")
    p.add_argument("name", nargs="?", help="dataset name (see --list)")
    p.add_argument("--list", action="store_true", help="list all datasets")
    p.add_argument("--yes", "-y", action="store_true", help="do not ask for confirmation")
    p.add_argument("--write-json", action="store_true", help="rewrite data/catalog.json from this catalog")
    a = p.parse_args(argv)
    if a.write_json:
        print(f"wrote {write_catalog_json()}")
        return 0
    if a.list or not a.name:
        print_list()
        return 0
    d = BY_NAME.get(a.name)
    if d is None:
        print(f"Unknown dataset {a.name!r}. Use --list to see the names.", file=sys.stderr)
        return 1
    try:
        return download(d, a.yes)
    except (OSError, RuntimeError, ValueError, RdaError, zipfile.BadZipFile) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
