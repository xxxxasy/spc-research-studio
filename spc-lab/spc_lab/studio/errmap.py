"""接口出错时回给网页的状态码和中文说明（网页服务 server.py、后台任务 jobs.py、浏览器演示 demo.py 共用一套）。

- 我们自己写的输入错误（InputError、StatsError、CustomStatError 等，都是 ValueError 的子类，文字是中文）：400，原文给网页。
- 不是我们写的英文 ValueError（math domain error、numpy 的报错、int('abc') 等）：400，换成中文说明，原文只进日志。
- 类型不对 / 数太大引起的 TypeError、AttributeError、KeyError、IndexError、OverflowError：多半是请求里某一项给错了类型
  （网页正常操作不会发出），400 + 中文说明 + 编号，调用栈写进日志。
- RuntimeError（例如校准范围内达不到目标 ARL₀）：422，中文原文给网页；英文的当程序错误。
- 内存不够：422，请用户把规模改小。
- 其余：500，网页只显示通用提示和编号，详情写进日志（不回显可能含文件路径的原始信息）。
"""
from __future__ import annotations

import json
import logging
import re
import secrets
from typing import Any, Dict, Tuple

log = logging.getLogger("spc_lab.studio.server")

CJK = re.compile(r"[\u4e00-\u9fff]")

INTERNAL_ERROR = "计算出错（程序内部错误，编号 {eid}）。请把这个编号和操作步骤告诉开发者；详情已写进日志。"
BAD_TYPE = ("请求里有一项的格式不对（例如该填数字的地方给了文字或列表、该选一项的地方给了别的内容），请检查刚才的设置后再试；"
            "如果是正常操作时出现的，请刷新页面重试，仍不行请把编号 {eid} 告诉开发者。")
TOO_BIG = "有一项数值太大，超出了能计算的范围，请改小后再试（编号 {eid}）。"
BAD_VALUE = ("有一项输入的数值或格式不合法，算不下去，请检查刚才的设置后再试；"
             "如果是正常操作时出现的，请把编号 {eid} 告诉开发者。")
MATH_DOMAIN = ("数据不满足这项计算的条件（例如数据没有波动、全部相同，或含有零、负数），算不出结果。"
               "请检查所选的列或换一种方法（编号 {eid}）。")
NO_MEMORY = "这次计算需要的内存太多，电脑放不下。请把样本量、路径数或模拟次数改小后再试。"
BAD_JSON = "请求内容不是有效的 JSON，请刷新页面后再试。"

# 英文原文 → 中文说明（只认常见的几种；其余用 BAD_VALUE）
_KNOWN = [
    (re.compile(r"math domain error"), MATH_DOMAIN),
    (re.compile(r"cannot convert float (NaN|infinity) to integer|Numerical result out of range|too large|overflow", re.I), TOO_BIG),
]


def _eid() -> str:
    return secrets.token_hex(4)


def internal_error(what: str = "") -> Dict[str, Any]:
    """程序错误：完整的出错位置写进日志（带一个短编号），网页只显示通用提示和编号。须在 except 块里调用。"""
    eid = _eid()
    log.error("请求出错 [%s] %s", eid, what, exc_info=True)
    return {"error": INTERNAL_ERROR.format(eid=eid), "error_id": eid}


def _logged(template: str, what: str, level: int = logging.WARNING) -> Dict[str, Any]:
    eid = _eid()
    log.log(level, "请求内容有误 [%s] %s", eid, what, exc_info=True)
    return {"error": template.format(eid=eid), "error_id": eid}


def is_chinese(msg: Any) -> bool:
    return isinstance(msg, str) and bool(CJK.search(msg))


def classify(e: BaseException, what: str = "") -> Tuple[int, Dict[str, Any]]:
    """把接口函数抛出的异常变成 (状态码, 回给网页的 JSON)。须在 except 块里调用（日志里要记调用栈）。"""
    from . import securestore
    if isinstance(e, securestore.LockedError):   # 数据已加密但没有数据密钥（例如会话刚失效）
        return 401, {"error": "数据已加密，请先登录", "login": True}
    if isinstance(e, MemoryError):
        log.warning("内存不够 %s", what, exc_info=True)
        return 422, {"error": NO_MEMORY}
    if isinstance(e, (json.JSONDecodeError, UnicodeDecodeError)):
        return 400, {"error": BAD_JSON}
    if isinstance(e, ValueError):
        msg = str(e)
        if is_chinese(msg):
            f = getattr(e, "field", None)   # 出错的字段名：网页据此把报错贴到对应的输入框旁
            return 400, {"error": msg, **({"field": f} if isinstance(f, str) and f else {})}
        for rx, tpl in _KNOWN:
            if rx.search(msg):
                return 400, _logged(tpl, what)
        return 400, _logged(BAD_VALUE, what)
    if isinstance(e, OverflowError):
        return 400, _logged(TOO_BIG, what)
    if isinstance(e, RecursionError):
        return 400, _logged(BAD_TYPE, what)
    if isinstance(e, (TypeError, AttributeError, KeyError, IndexError)):
        return 400, _logged(BAD_TYPE, what)
    if isinstance(e, RuntimeError) and not isinstance(e, NotImplementedError):
        if is_chinese(str(e)):
            return 422, {"error": str(e)}
    return 500, internal_error(what)


def _finite(obj: Any) -> Any:
    if isinstance(obj, float):
        return obj if obj == obj and obj not in (float("inf"), float("-inf")) else None
    if isinstance(obj, dict):
        return {k: _finite(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_finite(v) for v in obj]
    return obj


def dumps(obj: Any) -> str:
    """转成浏览器 JSON.parse 认得的 JSON：NaN / ±Infinity 换成 null（非标准常量会让整个结果读不出来）。"""
    try:
        return json.dumps(obj, ensure_ascii=False, allow_nan=False)
    except ValueError:
        return json.dumps(_finite(obj), ensure_ascii=False, allow_nan=False)
