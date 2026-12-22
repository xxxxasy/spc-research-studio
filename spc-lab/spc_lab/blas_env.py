"""线性代数库（OpenBLAS / MKL / Accelerate）的线程数默认值。

网页服务本身是多线程的（每个请求一个线程，后台任务另有线程，偏移扫描还会开子进程），线性代数库再按 CPU 核数各开一组线程，
线程数远超核数、互相争抢，几百阶矩阵的特征值能慢几十倍。所以控制台启动时，在导入 numpy 之前把这些环境变量的缺省值设为 1；
用户自己设置过的不动（想多线程可以自己设，例如 OPENBLAS_NUM_THREADS=4）。

注意：numpy 一旦导入，再改这些环境变量对本进程就没有作用了，所以要在入口文件的最前面调用。
本模块不导入 numpy。
"""
from __future__ import annotations

import os
from typing import Dict, List, MutableMapping, Optional

BLAS_VARS = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS")
DEFAULT_THREADS = 1
DEFAULTED: List[str] = []     # 由本模块设上缺省值的变量（不是用户设的；并行计算的子进程可以按需要另设）


def limit_blas_threads(n: int = DEFAULT_THREADS, env: Optional[MutableMapping[str, str]] = None) -> Dict[str, str]:
    """把没有设置（或设成空串）的线程数变量设为 n，返回这次设上的变量。已设置的不覆盖。"""
    env = os.environ if env is None else env
    done: Dict[str, str] = {}
    for k in BLAS_VARS:
        if not str(env.get(k) or "").strip():
            env[k] = str(int(n))
            done[k] = env[k]
            if env is os.environ and k not in DEFAULTED:
                DEFAULTED.append(k)
    return done
