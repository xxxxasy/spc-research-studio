"""测试时和控制台启动时一样，把线性代数库限制为 1 个线程（见 spc_lab/blas_env.py）。

不限制时，成批的小矩阵求解会让线程互相争抢：同一个测试在 Windows 上从几秒变成二十多秒，计时测试就不准了。
要在导入 numpy 之前执行，所以放在 conftest 里；自己设过这些环境变量的不受影响。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from spc_lab.blas_env import limit_blas_threads  # noqa: E402

limit_blas_threads()
