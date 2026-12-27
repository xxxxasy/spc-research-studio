"""登录、账号隔离和数据加密（只用标准库；加密用可选的 cryptography 包）。

两种模式
- 本机（默认，桌面版）：登录是可选的，默认关闭，和以前完全一样。在“研究档案 → 账号与安全”里设置密码后，
  打开控制台要先登录，个人数据文件同时加密（见 securestore.py）。数据仍在原来的目录，不搬家。
  密码记录：<个人目录>/auth.json。
- 服务器多用户（环境变量 SPC_LAB_MULTIUSER=1，Hugging Face 部署用这个）：必须登录；可以自己注册，
  设置了 SPC_LAB_INVITE 时注册要填邀请码。每个账号的数据在 <个人目录>/accounts/<随机编号>/home，
  用户名到编号的对照在 <个人目录>/accounts/index.json，密码记录在 <个人目录>/accounts/<编号>/auth.json。

密码与密钥
- 密码用 hashlib.scrypt（每个账号随机盐，n=2^15、r=8、p=1）派生 64 字节：前 32 字节用于核对密码
  （hmac.compare_digest 常数时间比较），后 32 字节是“密钥加密密钥”（KEK）。
- 每个账号有一把随机的数据密钥（DEK，256 位）。DEK 用 KEK 以 AES-256-GCM 包起来存在密码记录里；
  登录时解开，只放在服务器内存的会话里；改密码只重新包一次 DEK，数据文件不用重新加密。
- 设置密码时生成一次性的恢复密钥（只显示一次），它也包了一份 DEK：忘记密码时用恢复密钥重设密码。
  密码和恢复密钥都丢了，加密的数据就无法恢复。
- 没有 cryptography 时：登录照常可用，但不加密，状态里 encrypted=false，页面写明“此环境缺少加密组件，数据未加密”。

会话与防护
- 会话令牌：secrets 生成的 256 位随机数，放在 HttpOnly、SameSite=Strict 的 Cookie 里（https 时加 Secure；
  多用户模式下认反向代理的 X-Forwarded-Proto）。服务器只存令牌的 SHA-256。空闲 12 小时或登录满 7 天失效，可以退出。
- 防跨站请求伪造：除 SameSite=Strict 和 Origin/Referer 检查外，登录后所有 POST 都要带 X-CSRF-Token 头
  （GET /api/auth/csrf 取得；网页里的 account.js 会自动加上）。
- 连续输错：同一来源 + 同一用户名 15 分钟内错 5 次，同一来源错 20 次，或同一用户名（不论来源）错 30 次，
  锁 15 分钟。同一来源 15 分钟内最多注册 5 个账号。
- 错误信息、日志、网址里都不出现密码、密钥或令牌。

本机启动令牌（不设密码时）
- 用启动程序（桌面版、启动控制台.command / .bat，即 python -m spc_lab.studio）打开时，服务每次启动生成一个随机令牌，
  打开的网址带着它（/?t=令牌）。服务器核对后放进 HttpOnly、SameSite=Strict 的 Cookie（spc_launch）并跳回 /；
  之后网页的请求都自动带着这个 Cookie。没有令牌的请求（同一台电脑上的其他程序、其他账户）只能看到“请从启动程序打开”的提示页。
- 令牌只在设置了 server.launch_token 的服务上检查（serve() 和桌面版默认开启；测试里直接 make_server() 时不检查）；
  环境变量 SPC_LAB_NO_LAUNCH_TOKEN=1 可以关掉，SPC_LAB_LAUNCH_TOKEN 可以指定令牌。设置了密码时以登录为准。
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

from . import resources, securestore

# ---------------------------------------------------------------------------- 参数
SCRYPT_N = 2 ** 15
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_MAXMEM = 128 * 1024 * 1024
MIN_PASSWORD = 8
MAX_PASSWORD = 256
SESSION_IDLE = 12 * 3600
SESSION_MAX = 7 * 24 * 3600
LOCK_WINDOW = 15 * 60
MAX_FAILS_USER = 5
MAX_FAILS_IP = 20
MAX_FAILS_ACCOUNT = 30        # 同一用户名不论来源（防止换来源地址猜密码；代价是可能被别人暂时锁住）
MAX_REGISTER_IP = 5           # 同一来源 15 分钟内最多注册几个账号
COOKIE = "spc_session"
LAUNCH_COOKIE = "spc_launch"
LAUNCH_MSG = "请从桌面图标或启动程序重新打开控制台（为了安全，每次启动都会换一个访问令牌）"
CSRF_HEADER = "X-CSRF-Token"
MAX_AUTH_BODY = 16 * 1024
_USERNAME_RE = re.compile(r"^[\w.\-]{3,32}$")
_KDF_GATE = threading.BoundedSemaphore(3)   # 同时最多 3 个 scrypt（每个约 32 MB 内存）


class AuthError(ValueError):
    """返回给网页的错误（不含任何密码、密钥）。"""

    def __init__(self, msg: str, code: int = 400):
        super().__init__(msg)
        self.code = code


# ---------------------------------------------------------------------------- 小工具
def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def _unb64(s: Any) -> bytes:
    return base64.b64decode(str(s).encode("ascii"), validate=True)


def _norm_password(pw: Any) -> bytes:
    if not isinstance(pw, str):
        raise AuthError("请输入密码")
    return unicodedata.normalize("NFKC", pw).encode("utf-8")


def check_password_policy(pw: Any) -> str:
    if not isinstance(pw, str) or not pw:
        raise AuthError("请输入密码")
    if len(pw) < MIN_PASSWORD:
        raise AuthError(f"密码至少 {MIN_PASSWORD} 个字符")
    if len(pw) > MAX_PASSWORD:
        raise AuthError(f"密码最多 {MAX_PASSWORD} 个字符")
    if len(set(pw)) < 3:
        raise AuthError("密码太简单（至少要有 3 个不同的字符）")
    if any(unicodedata.category(c) == "Cc" for c in pw):   # NUL、换行、制表符等：网页的密码框里几乎没法再输入
        raise AuthError("密码不能包含换行、制表符等控制字符")
    return pw


def norm_username(name: Any) -> str:
    s = unicodedata.normalize("NFKC", str(name or "")).strip()
    if not _USERNAME_RE.match(s):
        raise AuthError("用户名为 3–32 个字符，只能用字母、数字、汉字和 . _ -")
    return s


def _ukey(name: str) -> str:
    return name.casefold()


def derive(secret: bytes, salt: bytes, n: int = 0, r: int = 0, p: int = 0) -> Tuple[bytes, bytes]:
    """scrypt → (核对值, 密钥加密密钥)。"""
    with _KDF_GATE:
        dk = hashlib.scrypt(secret, salt=salt, n=n or SCRYPT_N, r=r or SCRYPT_R, p=p or SCRYPT_P,
                            maxmem=SCRYPT_MAXMEM, dklen=64)
    return dk[:32], dk[32:]


def hash_password(pw: str) -> Dict[str, Any]:
    """新的密码记录片段（kdf 参数、盐、核对值）和 KEK。供测试直接调用。"""
    salt = secrets.token_bytes(16)
    ver, kek = derive(_norm_password(pw), salt)
    return {"kdf": {"alg": "scrypt", "n": SCRYPT_N, "r": SCRYPT_R, "p": SCRYPT_P, "salt": _b64(salt)},
            "verifier": _b64(ver), "_kek": kek}


def _kdf_of(rec: Dict[str, Any]) -> Tuple[bytes, int, int, int]:
    k = rec.get("kdf") or {}
    return _unb64(k["salt"]), int(k["n"]), int(k["r"]), int(k["p"])


def verify_password(rec: Dict[str, Any], pw: str) -> Optional[bytes]:
    """密码对时返回 KEK，不对时返回 None（常数时间比较）。"""
    salt, n, r, p = _kdf_of(rec)
    ver, kek = derive(_norm_password(pw), salt, n, r, p)
    return kek if hmac.compare_digest(ver, _unb64(rec["verifier"])) else None


_DUMMY = {"kdf": {"alg": "scrypt", "n": SCRYPT_N, "r": SCRYPT_R, "p": SCRYPT_P, "salt": _b64(b"\0" * 16)},
          "verifier": _b64(b"\0" * 32)}


def _dummy_verify(pw: Any) -> None:
    """用户名不存在时也做一次同样的计算，不让响应时间泄露用户名是否存在。"""
    try:
        verify_password(_DUMMY, pw if isinstance(pw, str) else "")
    except Exception:
        pass


# ---------------------------------------------------------------------------- 恢复密钥
def new_recovery_key() -> Tuple[str, bytes]:
    raw = secrets.token_bytes(32)
    s = base64.b32encode(raw).decode("ascii").rstrip("=")
    return "-".join(s[i:i + 4] for i in range(0, len(s), 4)), raw


def parse_recovery_key(text: Any) -> bytes:
    s = re.sub(r"[\s\-]", "", str(text or "")).upper()
    try:
        raw = base64.b32decode(s + "=" * (-len(s) % 8))
    except Exception:
        raw = b""
    if len(raw) != 32:
        raise AuthError("恢复密钥格式不对（应为一串以 - 分隔的字母和数字）")
    return raw


# ---------------------------------------------------------------------------- 记录文件
def _write_record(path: Path, rec: Dict[str, Any]) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    clean = {k: v for k, v in rec.items() if not k.startswith("_")}
    securestore._atomic(path, json.dumps(clean, ensure_ascii=False, indent=1).encode("utf-8"), 0o600)


def _read_record(path: Path) -> Optional[Dict[str, Any]]:
    try:
        rec = json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise AuthError(f"账号记录文件损坏：{path.name}", 500)
    return rec if isinstance(rec, dict) else None


def local_record_file() -> Path:
    return resources.base_home() / "auth.json"


def index_file() -> Path:
    return resources.accounts_root() / "index.json"


def _account_dir(aid: str) -> Path:
    if not re.fullmatch(r"a[0-9a-f]{20}", aid or ""):
        raise AuthError("账号编号不对", 500)
    return resources.accounts_root() / aid


def account_home(aid: str) -> Path:
    return _account_dir(aid) / "home"


_FILE_LOCK = threading.RLock()


def _load_index() -> Dict[str, Any]:
    try:
        d = json.loads(index_file().read_text("utf-8"))
    except FileNotFoundError:
        return {"version": 1, "users": {}}
    except (OSError, ValueError):
        raise AuthError("账号列表文件损坏", 500)
    if not isinstance(d, dict) or not isinstance(d.get("users"), dict):
        raise AuthError("账号列表文件损坏", 500)
    return d


# ---------------------------------------------------------------------------- 包装 / 解开数据密钥
def _aad(rec_id: str, kind: str) -> bytes:
    return f"spc-dek|{kind}|{rec_id}".encode("utf-8")


def _wrap(dek: bytes, kek: bytes, rec_id: str, kind: str) -> str:
    return _b64(securestore.seal(dek, kek, _aad(rec_id, kind)))


def _unwrap(blob: str, kek: bytes, rec_id: str, kind: str) -> bytes:
    return securestore.unseal(_unb64(blob), kek, _aad(rec_id, kind))


def _rec_id(rec: Dict[str, Any]) -> str:
    return str(rec.get("id") or "local")


def _new_record(rec_id: str, password: str, username: str, encrypt: bool) -> Tuple[Dict[str, Any], Optional[bytes], str]:
    """新密码记录 + DEK（不加密时为 None）+ 恢复密钥文字。"""
    h = hash_password(password)
    kek = h.pop("_kek")
    rk_text, rk_raw = new_recovery_key()
    r_salt = secrets.token_bytes(16)
    r_ver, r_kek = derive(rk_raw, r_salt)
    rec: Dict[str, Any] = {"version": 1, "id": rec_id, "username": username, **h,
                           "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "encrypted": False, "wrapped_dek": None,
                           "recovery": {"kdf": {"alg": "scrypt", "n": SCRYPT_N, "r": SCRYPT_R, "p": SCRYPT_P,
                                                "salt": _b64(r_salt)}, "verifier": _b64(r_ver), "wrapped_dek": None},
                           "migration": None}
    dek = None
    if encrypt and securestore.available():
        dek = secrets.token_bytes(securestore.KEY_BYTES)
        rec["encrypted"] = True
        rec["wrapped_dek"] = _wrap(dek, kek, rec_id, "pw")
        rec["recovery"]["wrapped_dek"] = _wrap(dek, r_kek, rec_id, "rk")
    return rec, dek, rk_text


def _rewrap_password(rec: Dict[str, Any], new_password: str, dek: Optional[bytes]) -> None:
    h = hash_password(new_password)
    kek = h.pop("_kek")
    rec["kdf"], rec["verifier"] = h["kdf"], h["verifier"]
    if rec.get("encrypted") and dek is not None:
        rec["wrapped_dek"] = _wrap(dek, kek, _rec_id(rec), "pw")


def _open_with_password(rec: Dict[str, Any], password: str) -> Optional[Optional[bytes]]:
    """密码对：返回 DEK（不加密的账号返回 b""）；密码不对返回 None。"""
    kek = verify_password(rec, password)
    if kek is None:
        return None
    if not rec.get("encrypted"):
        return b""
    try:
        return _unwrap(rec["wrapped_dek"], kek, _rec_id(rec), "pw")
    except securestore.CryptoUnavailable:
        raise AuthError("数据已加密，但这个环境缺少加密组件（cryptography），打不开。请用安装包版本或安装 cryptography 后再试", 500)
    except (ValueError, KeyError):
        raise AuthError("账号的密钥记录损坏，无法解开数据", 500)


def _open_with_recovery(rec: Dict[str, Any], recovery_text: str) -> Optional[bytes]:
    raw = parse_recovery_key(recovery_text)
    rr = rec.get("recovery") or {}
    if not rr.get("verifier"):
        return None
    salt, n, r, p = _kdf_of(rr)
    ver, kek = derive(raw, salt, n, r, p)
    if not hmac.compare_digest(ver, _unb64(rr["verifier"])):
        return None
    if not rec.get("encrypted"):
        return b""
    try:
        return _unwrap(rr["wrapped_dek"], kek, _rec_id(rec), "rk")
    except securestore.CryptoUnavailable:
        raise AuthError("数据已加密，但这个环境缺少加密组件（cryptography），打不开", 500)
    except (ValueError, KeyError):
        raise AuthError("账号的恢复密钥记录损坏", 500)


# ---------------------------------------------------------------------------- 连续输错的限制
_FAILS: Dict[Tuple[str, str], List[float]] = {}
_FAIL_LOCK = threading.Lock()


def _prune(now: float) -> None:
    for k in [k for k, v in _FAILS.items() if not v or now - v[-1] > LOCK_WINDOW]:
        _FAILS.pop(k, None)


def check_lockout(ip: str, user: str) -> None:
    now = time.time()
    with _FAIL_LOCK:
        _prune(now)
        u = [t for t in _FAILS.get((ip, user), []) if now - t <= LOCK_WINDOW]
        a = [t for t in _FAILS.get((ip, "*"), []) if now - t <= LOCK_WINDOW]
        g = [t for t in _FAILS.get(("*", user), []) if now - t <= LOCK_WINDOW]
        for times, cap in ((u, MAX_FAILS_USER), (a, MAX_FAILS_IP), (g, MAX_FAILS_ACCOUNT)):
            if len(times) >= cap:
                wait = int(LOCK_WINDOW - (now - times[-cap])) // 60 + 1
                raise AuthError(f"尝试次数过多，请 {wait} 分钟后再试", 429)


def record_failure(ip: str, user: str) -> None:
    now = time.time()
    with _FAIL_LOCK:
        _FAILS.setdefault((ip, user), []).append(now)
        _FAILS.setdefault((ip, "*"), []).append(now)
        _FAILS.setdefault(("*", user), []).append(now)


def clear_failures(ip: str, user: str) -> None:
    with _FAIL_LOCK:
        _FAILS.pop((ip, user), None)


# ---------------------------------------------------------------------------- 会话
@dataclass
class Session:
    account: resources.Account
    csrf: str
    created: float
    last: float
    ip: str = ""
    tid: str = field(default="", repr=False)


_SESSIONS: Dict[str, Session] = {}
_SESS_LOCK = threading.Lock()
_ACTIVATED: set = set()
_ACT_LOCK = threading.Lock()
_ACT_KEYLOCKS: Dict[str, threading.Lock] = {}


def _thash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii", "replace")).hexdigest()


def new_session(account: resources.Account, ip: str = "") -> Tuple[str, Session]:
    token = secrets.token_urlsafe(32)
    now = time.time()
    s = Session(account=account, csrf=secrets.token_urlsafe(32), created=now, last=now, ip=ip, tid=_thash(token))
    with _SESS_LOCK:
        _SESSIONS[s.tid] = s
    return token, s


def _alive(s: Session, now: float) -> bool:
    return now - s.last <= SESSION_IDLE and now - s.created <= SESSION_MAX


def get_session(token: Optional[str]) -> Optional[Session]:
    if not token or len(token) > 200:
        return None
    now = time.time()
    with _SESS_LOCK:
        s = _SESSIONS.get(_thash(token))
        if s is None:
            return None
        if not _alive(s, now):
            _SESSIONS.pop(s.tid, None)
            expired = s
        else:
            s.last = now
            return s
    _after_end(expired.account.key)
    return None


def end_session(s: Session) -> None:
    with _SESS_LOCK:
        _SESSIONS.pop(s.tid, None)
    _after_end(s.account.key)


def end_account_sessions(key: str, keep: Optional[Session] = None) -> None:
    """改密码、取消密码时：让这个账号的其他会话全部失效。"""
    with _SESS_LOCK:
        for tid in [t for t, s in _SESSIONS.items() if s.account.key == key and s is not keep]:
            _SESSIONS.pop(tid, None)
    if keep is None:
        _after_end(key)


def _after_end(key: str) -> None:
    """账号最后一个会话结束：多用户时丢掉它在内存里的数据（数据集、AI 密钥、对话……）。"""
    with _SESS_LOCK:
        if any(s.account.key == key for s in _SESSIONS.values()):
            return
    if key:
        resources.drop_account_state(key)
        with _ACT_LOCK:
            _ACTIVATED.discard(key)


def clear_sessions() -> None:
    """测试用：清空所有会话和输错记录。"""
    with _SESS_LOCK:
        keys = {s.account.key for s in _SESSIONS.values()}
        _SESSIONS.clear()
    for k in keys:
        _after_end(k)
    with _FAIL_LOCK:
        _FAILS.clear()
    with _ACT_LOCK:
        _ACTIVATED.clear()


def _replace_account(key: str, account: resources.Account) -> None:
    with _SESS_LOCK:
        for s in _SESSIONS.values():
            if s.account.key == key:
                s.account = account


# ---------------------------------------------------------------------------- 模式与状态
def mode() -> str:
    return "multiuser" if resources.multiuser() else "local"


def invite_code() -> str:
    return os.environ.get("SPC_LAB_INVITE", "").strip()


def registration() -> str:
    """多用户模式下的注册方式：open（任何人可注册）/ invite（要邀请码）/ closed（SPC_LAB_REGISTRATION=closed）。"""
    if os.environ.get("SPC_LAB_REGISTRATION", "").strip().lower() == "closed":
        return "closed"
    return "invite" if invite_code() else "open"


def local_record() -> Optional[Dict[str, Any]]:
    return _read_record(local_record_file())


def login_required() -> bool:
    if resources.multiuser():
        return True
    return local_record_file().is_file()


def status(sess: Optional[Session]) -> Dict[str, Any]:
    crypto = securestore.available()
    m = mode()
    out: Dict[str, Any] = {"mode": m, "login_required": login_required(), "logged_in": sess is not None,
                           "username": sess.account.username if sess else "", "crypto_available": crypto,
                           "min_password": MIN_PASSWORD, "idle_hours": SESSION_IDLE // 3600,
                           "demo": _demo_on()}
    if m == "local":
        rec = local_record()
        out.update(password_set=rec is not None, encrypted=bool(rec and rec.get("encrypted")),
                   data_dir=str(resources.base_home()))
    else:
        out.update(password_set=True, registration=registration(),
                   encrypted=bool(sess and sess.account.dek))
        if sess is not None:
            out["data_dir"] = str(sess.account.home)
    if not crypto:
        out["crypto_note"] = "此环境缺少加密组件，数据未加密"
    elif not out.get("encrypted"):
        out["crypto_note"] = "数据未加密" if m == "local" else ""
    return out


def _demo_on() -> bool:
    try:
        from . import demo
        return demo.enabled()
    except Exception:
        return False


# ---------------------------------------------------------------------------- 账号的激活（每个进程每个账号一次）
def activate(sess: Session) -> None:
    """账号第一次登录后：把加密的 AI 设置、我的数据集库、自定义统计量放进这个账号的内存。"""
    key = sess.account.key
    with _ACT_LOCK:
        if key in _ACTIVATED:
            return
        klock = _ACT_KEYLOCKS.setdefault(key, threading.Lock())
    with klock:   # 同一账号同时来的几个请求：等第一个做完再继续，免得看到半空的数据
        with _ACT_LOCK:
            if key in _ACTIVATED:
                return
        _activate(sess)
        with _ACT_LOCK:
            _ACTIVATED.add(key)


def _activate(sess: Session) -> None:
    with resources.use_account(sess.account):
        if sess.account.dek:
            securestore.remove_leftover_backups(sess.account.home)
        try:
            from . import assistant
            assistant.SETTINGS.load()
        except Exception:
            pass
        try:
            from . import library
            library.autoload()
        except Exception:
            pass
        try:
            from . import method_api
            method_api.autoload()
        except Exception:
            pass
        try:
            from . import demo, samples
            samples.load_examples() if demo.enabled() else samples.load_samples()   # 在线演示：访客一打开就有示例
        except Exception:
            pass


@contextlib.contextmanager
def request_context(sess: Optional[Session]) -> Iterator[None]:
    if sess is None:
        yield
        return
    with resources.use_account(sess.account):
        yield


# ---------------------------------------------------------------------------- 本机模式：设置 / 修改 / 取消密码
def _local_account(dek: Optional[bytes], username: str = "") -> resources.Account:
    return resources.Account(key="", home=resources.base_home(), username=username or "本机用户", dek=dek or None)


def _resume_migration(rec: Dict[str, Any], path: Path, home: Path, dek: Optional[bytes]) -> None:
    """上次加密 / 解密做到一半被打断时，登录后接着做完。"""
    mig = rec.get("migration")
    if not mig or not dek:
        return
    if mig == "encrypting":
        securestore.set_marker(home, True)
        securestore.encrypt_tree(home, dek)
        rec["migration"] = None
        _write_record(path, rec)
    elif mig == "decrypting":
        securestore.decrypt_tree(home, dek)
        securestore.set_marker(home, False)
        path.unlink()


def local_setup(password: str, ip: str = "") -> Tuple[str, Session, Dict[str, Any]]:
    """本机：第一次设置密码，把现有个人数据加密（有 cryptography 时）。返回 (令牌, 会话, 结果)。"""
    if resources.multiuser():
        raise AuthError("服务器模式请用注册")
    if _demo_on():
        raise AuthError("在线演示不能设置密码（会把其他访客也锁在外面）", 403)
    check_password_policy(password)
    with _FILE_LOCK:
        path = local_record_file()
        if path.exists():
            raise AuthError("已经设置过密码；要修改请用“修改密码”")
        home = resources.base_home()
        rec, dek, rk = _new_record("local", password, "", encrypt=True)
        n = 0
        if dek is not None:
            rec["migration"] = "encrypting"
            _write_record(path, rec)        # 先存好（包着的）密钥，再动数据文件
            securestore.set_marker(home, True)
            try:
                n = securestore.encrypt_tree(home, dek)
            except BaseException:
                securestore.set_marker(home, False)
                try:
                    path.unlink()
                except OSError:
                    pass
                raise
            rec["migration"] = None
        _write_record(path, rec)
    token, s = new_session(_local_account(dek), ip)
    with _ACT_LOCK:
        _ACTIVATED.discard("")
    return token, s, {"recovery_key": rk, "encrypted": dek is not None, "files_encrypted": n}


def local_disable(sess: Session, password: str) -> Dict[str, Any]:
    """本机：取消密码，把加密的个人数据解密回普通文件。"""
    with _FILE_LOCK:
        path = local_record_file()
        rec = _read_record(path)
        if rec is None:
            raise AuthError("还没有设置密码")
        dek = _open_with_password(rec, password)
        if dek is None:
            raise AuthError("密码不对", 403)
        home = resources.base_home()
        n = 0
        if rec.get("encrypted"):
            rec["migration"] = "decrypting"
            _write_record(path, rec)
            n = securestore.decrypt_tree(home, dek)
            securestore.set_marker(home, False)
        path.unlink()
    end_account_sessions("", keep=None)
    return {"files_decrypted": n}


def _record_for(sess: Session) -> Tuple[Path, Dict[str, Any]]:
    if resources.multiuser():
        path = _account_dir(sess.account.key) / "auth.json"
    else:
        path = local_record_file()
    rec = _read_record(path)
    if rec is None:
        raise AuthError("找不到账号记录", 404)
    return path, rec


def change_password(sess: Session, old: str, new: str) -> Dict[str, Any]:
    check_password_policy(new)
    with _FILE_LOCK:
        path, rec = _record_for(sess)
        dek = _open_with_password(rec, old)
        if dek is None:
            raise AuthError("原密码不对", 403)
        _rewrap_password(rec, new, dek or None)
        _write_record(path, rec)
    end_account_sessions(sess.account.key, keep=sess)
    return {"ok": True}


def new_recovery(sess: Session, password: str) -> Dict[str, Any]:
    """重新生成恢复密钥（旧的立即作废）。"""
    with _FILE_LOCK:
        path, rec = _record_for(sess)
        dek = _open_with_password(rec, password)
        if dek is None:
            raise AuthError("密码不对", 403)
        rk_text, rk_raw = new_recovery_key()
        salt = secrets.token_bytes(16)
        ver, kek = derive(rk_raw, salt)
        rec["recovery"] = {"kdf": {"alg": "scrypt", "n": SCRYPT_N, "r": SCRYPT_R, "p": SCRYPT_P, "salt": _b64(salt)},
                           "verifier": _b64(ver),
                           "wrapped_dek": _wrap(dek, kek, _rec_id(rec), "rk") if rec.get("encrypted") and dek else None}
        _write_record(path, rec)
    return {"recovery_key": rk_text}


# ---------------------------------------------------------------------------- 登录 / 注册 / 用恢复密钥重设
def login(username: str, password: str, ip: str = "") -> Tuple[str, Session]:
    if not isinstance(password, str) or not password or len(password) > MAX_PASSWORD:
        raise AuthError("用户名或密码不对", 401)
    if resources.multiuser():
        try:
            uname = norm_username(username)
        except AuthError:
            uname = ""
        user = _ukey(uname) if uname else "?"
        check_lockout(ip, user)
        aid = _load_index()["users"].get(user) if uname else None
        rec = _read_record(_account_dir(aid) / "auth.json") if aid else None
        if rec is None:
            _dummy_verify(password)
            record_failure(ip, user)
            raise AuthError("用户名或密码不对", 401)
        dek = _open_with_password(rec, password)
        if dek is None:
            record_failure(ip, user)
            raise AuthError("用户名或密码不对", 401)
        clear_failures(ip, user)
        home = account_home(aid)
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
        acc = resources.Account(key=aid, home=home, username=rec.get("username") or uname, dek=dek or None)
        return new_session(acc, ip)
    check_lockout(ip, "local")
    path = local_record_file()
    rec = _read_record(path)
    if rec is None:
        raise AuthError("还没有设置密码，不需要登录")
    dek = _open_with_password(rec, password)
    if dek is None:
        record_failure(ip, "local")
        raise AuthError("密码不对", 401)
    clear_failures(ip, "local")
    with _FILE_LOCK:
        _resume_migration(rec, path, resources.base_home(), dek or None)
    if not path.exists():   # 上次“取消密码”做到一半：已经接着做完，不再需要登录
        return new_session(_local_account(None), ip)
    return new_session(_local_account(dek or None), ip)


def register(username: str, password: str, invite: str = "", ip: str = "") -> Tuple[str, Session, Dict[str, Any]]:
    if not resources.multiuser():
        raise AuthError("本机模式不需要注册；在“研究档案 → 账号与安全”里设置密码即可")
    reg = registration()
    if reg == "closed":
        raise AuthError("这个服务器暂不开放注册", 403)
    check_lockout(ip, "register")
    now = time.time()
    with _FAIL_LOCK:
        made = [t for t in _FAILS.get((ip, "register-ok"), []) if now - t <= LOCK_WINDOW]
    if len(made) >= MAX_REGISTER_IP:
        raise AuthError("注册太频繁，请稍后再试", 429)
    if reg == "invite" and not hmac.compare_digest(str(invite or "").strip().encode("utf-8"),
                                                    invite_code().encode("utf-8")):
        record_failure(ip, "register")
        raise AuthError("邀请码不对", 403)
    uname = norm_username(username)
    check_password_policy(password)
    with _FILE_LOCK:
        idx = _load_index()
        if _ukey(uname) in idx["users"]:
            raise AuthError("这个用户名已经有人用了")
        aid = "a" + secrets.token_hex(10)
        rec, dek, rk = _new_record(aid, password, uname, encrypt=True)
        d = _account_dir(aid)
        home = d / "home"
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
        _write_record(d / "auth.json", rec)
        if dek is not None:
            securestore.set_marker(home, True)
        idx["users"][_ukey(uname)] = aid
        _write_record(index_file(), idx)
    with _FAIL_LOCK:
        _FAILS.setdefault((ip, "register-ok"), []).append(time.time())
    acc = resources.Account(key=aid, home=home, username=uname, dek=dek)
    token, s = new_session(acc, ip)
    return token, s, {"recovery_key": rk, "encrypted": dek is not None}


def recover(username: str, recovery_text: str, new_password: str, ip: str = "") -> Tuple[str, Session]:
    """忘记密码：用恢复密钥重设密码（数据密钥不变，数据照常能打开）。"""
    check_password_policy(new_password)
    multi = resources.multiuser()
    user = "local"
    if multi:
        try:
            user = _ukey(norm_username(username))
        except AuthError:
            user = "?"
    check_lockout(ip, "recover:" + user)
    with _FILE_LOCK:
        if multi:
            aid = _load_index()["users"].get(user)
            path = _account_dir(aid) / "auth.json" if aid else None
        else:
            aid, path = None, local_record_file()
        rec = _read_record(path) if path else None
        if rec is None:
            record_failure(ip, "recover:" + user)
            raise AuthError("用户名或恢复密钥不对", 401)
        dek = _open_with_recovery(rec, recovery_text)
        if dek is None:
            record_failure(ip, "recover:" + user)
            raise AuthError("用户名或恢复密钥不对", 401)
        _rewrap_password(rec, new_password, dek or None)
        _write_record(path, rec)
    key = aid or ""
    end_account_sessions(key)
    clear_failures(ip, "recover:" + user)
    if multi:
        home = account_home(aid)
        acc = resources.Account(key=aid, home=home, username=rec.get("username") or user, dek=dek or None)
    else:
        acc = _local_account(dek or None)
    return new_session(acc, ip)


# ---------------------------------------------------------------------------- HTTP 层（server.Handler 调用）
@dataclass
class Reply:
    code: int
    obj: Any = None
    body: bytes = b""
    ctype: str = "application/json"
    headers: List[Tuple[str, str]] = field(default_factory=list)


def client_ip(handler: Any) -> str:
    ip = str(handler.client_address[0]) if getattr(handler, "client_address", None) else ""
    if resources.multiuser():
        fwd = handler.headers.get("X-Forwarded-For") or ""
        parts = [p.strip() for p in fwd.split(",") if p.strip()]
        if parts:
            ip = parts[-1][:64]   # 最右边一个是反向代理自己看到的来源
    return ip


def is_secure(handler: Any) -> bool:
    if resources._truthy(os.environ.get("SPC_LAB_COOKIE_SECURE")):
        return True
    if resources.multiuser():
        return (handler.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower() == "https"
    return False


def _cookie(handler: Any, name: str) -> Optional[str]:
    raw = handler.headers.get("Cookie") or ""
    for part in raw.split(";"):
        k, _, v = part.strip().partition("=")
        if k == name and v:
            return v
    return None


def _cookie_token(handler: Any) -> Optional[str]:
    return _cookie(handler, COOKIE)


# ---------------------------------------------------------------------------- 本机启动令牌（见模块说明）
def launch_token(handler: Any) -> Optional[str]:
    tok = getattr(getattr(handler, "server", None), "launch_token", None)
    return tok if isinstance(tok, str) and tok else None


def launch_ok(handler: Any) -> bool:
    """这个请求带着本次启动的令牌 Cookie（服务没有设置令牌时总是 True）。"""
    tok = launch_token(handler)
    if tok is None:
        return True
    got = _cookie(handler, LAUNCH_COOKIE) or ""
    return bool(got) and hmac.compare_digest(got.encode("utf-8", "replace"), tok.encode("utf-8"))


def _launch_redirect(handler: Any) -> Optional[Reply]:
    """GET /?t=令牌：令牌对时放进 Cookie 并跳回 /（网址里不留令牌）。"""
    tok = launch_token(handler)
    if tok is None:
        return None
    try:
        got = (parse_qs(urlsplit(handler.path).query).get("t") or [""])[0]
    except ValueError:
        return None
    if not got or not hmac.compare_digest(got.encode("utf-8", "replace"), tok.encode("utf-8")):
        return None
    cookie = f"{LAUNCH_COOKIE}={tok}; Path=/; HttpOnly; SameSite=Strict" + ("; Secure" if is_secure(handler) else "")
    return Reply(302, body=b"", ctype="text/plain; charset=utf-8", headers=[("Set-Cookie", cookie), ("Location", "/")])


RELAUNCH_HTML = """<!doctype html><html lang="zh"><head><meta charset="utf-8"><title>SPC 科研控制台</title>
<style>body{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;max-width:560px;margin:15vh auto;
padding:0 20px;color:#223;line-height:1.7}h1{font-size:20px}p{color:#556}</style></head><body>
<h1>请从启动程序打开 SPC 科研控制台</h1>
<p>为了防止同一台电脑上的其他程序读取你的数据，控制台每次启动都会生成一个新的访问令牌，只有启动程序打开的页面才带着它。
请双击桌面图标（或“启动控制台”脚本）重新打开；如果控制台已经在运行，再双击一次也会直接打开这个页面。</p>
<p lang="en">Please open the SPC Research Console from its launcher (desktop icon or start script).
For your safety, each start uses a new access token that only the launcher's page carries.</p>
</body></html>""".encode("utf-8")


def session_of(handler: Any) -> Optional[Session]:
    return get_session(_cookie_token(handler))


def set_cookie(token: str, secure: bool) -> Tuple[str, str]:
    return ("Set-Cookie", f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict" + ("; Secure" if secure else ""))


def clear_cookie(secure: bool) -> Tuple[str, str]:
    return ("Set-Cookie", f"{COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict" + ("; Secure" if secure else ""))


def same_origin(handler: Any) -> bool:
    """Origin（没有时看 Referer）必须和访问的主机一致；两者都没有时放行（还有 CSRF 头和 SameSite 把关）。"""
    host = (handler.headers.get("Host") or "").strip().lower()
    src = handler.headers.get("Origin") or handler.headers.get("Referer")
    if not src:
        return True
    if src.strip().lower() == "null":
        return False
    try:
        return (urlsplit(src).netloc or "").lower() == host
    except ValueError:
        return False


def csrf_ok(handler: Any, sess: Session) -> bool:
    got = handler.headers.get(CSRF_HEADER) or ""
    return bool(got) and hmac.compare_digest(got.encode("utf-8", "replace"), sess.csrf.encode("ascii"))


STATIC = Path(__file__).resolve().parent / "static"
PUBLIC_GET = {"/login", "/login.html", "/api/auth/status", "/api/auth/csrf"}
PUBLIC_POST = {"/api/auth/login", "/api/auth/register", "/api/auth/recover", "/api/auth/setup"}


def is_json_type(value: Any) -> bool:
    """Content-Type 是否正好是 application/json（可带 ; charset=…）。只看前缀会把 application/jsonx 之类也当 JSON。"""
    return str(value or "").split(";", 1)[0].strip().lower() == "application/json"


def _json_body(handler: Any) -> Dict[str, Any]:
    if not is_json_type(handler.headers.get("Content-Type")):
        raise AuthError("请求须为 JSON", 415)
    try:
        n = int(handler.headers.get("Content-Length") or 0)
    except ValueError:
        n = -1
    if not 0 < n <= MAX_AUTH_BODY:
        raise AuthError("请求体为空或过大", 413)
    try:
        req = json.loads(handler.rfile.read(n).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise AuthError("请求须为 JSON 对象")
    if not isinstance(req, dict):
        raise AuthError("请求须为 JSON 对象")
    return req


def _login_reply(token: str, s: Session, handler: Any, extra: Optional[Dict[str, Any]] = None) -> Reply:
    activate(s)
    body = {"ok": True, "csrf": s.csrf, "username": s.account.username, **(extra or {})}
    return Reply(200, body, headers=[set_cookie(token, is_secure(handler))])


def route(handler: Any, method: str, path: str) -> Optional[Reply]:
    """登录相关的网址；不是这些网址时返回 None（交给 gate 和原来的处理）。"""
    if method == "GET":
        if path in ("/", "/index.html"):
            return _launch_redirect(handler)
        if path in ("/login", "/login.html"):
            return Reply(200, body=(STATIC / "login.html").read_bytes(), ctype="text/html; charset=utf-8")
        if path == "/api/auth/status":
            return Reply(200, status(session_of(handler)))
        if path == "/api/auth/csrf":
            s = session_of(handler)
            if s is None:
                return Reply(200, {"csrf": "", "logged_in": False, "login_required": login_required()})
            return Reply(200, {"csrf": s.csrf, "logged_in": True})
        return None
    if method != "POST" or not path.startswith("/api/auth/"):
        return None
    try:
        if not same_origin(handler):
            raise AuthError("拒绝跨站请求", 403)
        req = _json_body(handler)
        ip = client_ip(handler)
        if path in PUBLIC_POST:
            if path == "/api/auth/login":
                token, s = login(str(req.get("username") or ""), req.get("password"), ip)
                return _login_reply(token, s, handler)
            if path == "/api/auth/register":
                token, s, info = register(str(req.get("username") or ""), req.get("password"),
                                          str(req.get("invite") or ""), ip)
                return _login_reply(token, s, handler, info)
            if path == "/api/auth/recover":
                token, s = recover(str(req.get("username") or ""), req.get("recovery_key"), req.get("new_password"), ip)
                return _login_reply(token, s, handler)
            # /api/auth/setup：本机第一次设置密码。还没有密码时任何本机请求都可以设置（和以前一样不需要登录）
            if resources.multiuser():
                raise AuthError("服务器模式请用注册")
            if login_required():
                raise AuthError("已经设置过密码", 409)
            if not launch_ok(handler):
                raise AuthError(LAUNCH_MSG, 403)
            token, s, info = local_setup(req.get("password"), ip)
            return _login_reply(token, s, handler, info)
        sess = session_of(handler)
        if sess is None:
            raise AuthError("请先登录", 401)
        if not csrf_ok(handler, sess):
            raise AuthError("页面已过期，请刷新后再试", 403)
        if path == "/api/auth/logout":
            end_session(sess)
            return Reply(200, {"ok": True}, headers=[clear_cookie(is_secure(handler))])
        if path == "/api/auth/change_password":
            check_lockout(ip, "pw:" + sess.account.key)
            try:
                return Reply(200, change_password(sess, req.get("old_password"), req.get("new_password")))
            except AuthError as e:
                if e.code == 403:
                    record_failure(ip, "pw:" + sess.account.key)
                raise
        if path in ("/api/auth/disable", "/api/auth/recovery_key"):
            check_lockout(ip, "pw:" + sess.account.key)
            try:
                if path == "/api/auth/disable":
                    if resources.multiuser():
                        raise AuthError("服务器模式不能取消登录")
                    r = local_disable(sess, req.get("password"))
                    return Reply(200, {"ok": True, **r}, headers=[clear_cookie(is_secure(handler))])
                return Reply(200, new_recovery(sess, req.get("password")))
            except AuthError as e:
                if e.code == 403:
                    record_failure(ip, "pw:" + sess.account.key)
                raise
        return Reply(404, {"error": "没有这个接口"})
    except AuthError as e:
        return Reply(e.code, {"error": str(e), **({"login": True} if e.code == 401 else {})})
    except securestore.CryptoUnavailable as e:
        return Reply(500, {"error": str(e)})
    except OSError as e:
        return Reply(500, {"error": f"读写账号文件出错：{type(e).__name__}"})


def gate(handler: Any, method: str, path: str) -> Tuple[Optional[Session], Optional[Reply]]:
    """其他网址：需要登录时检查会话（POST 还检查 CSRF 头和来源）。返回 (会话, 拒绝的回复)。"""
    if not login_required():
        if launch_ok(handler):
            return None, None
        if method == "GET" and path.startswith("/static/"):
            return None, None            # 界面文件本身不含个人数据
        if method == "GET" and path in ("/", "/index.html"):
            return None, Reply(200, body=RELAUNCH_HTML, ctype="text/html; charset=utf-8")
        return None, Reply(403, {"error": LAUNCH_MSG, "relaunch": True})
    sess = session_of(handler)
    if method == "GET":
        if sess is not None:
            activate(sess)
            return sess, None
        if path.startswith("/static/"):
            return None, None            # 界面文件本身不含个人数据（登录页要用样式表）
        if path in ("/", "/index.html"):
            return None, Reply(302, body=b"", ctype="text/plain; charset=utf-8", headers=[("Location", "/login")])
        return None, Reply(401, {"error": "请先登录", "login": True})
    if sess is None:
        return None, Reply(401, {"error": "请先登录", "login": True})
    if not same_origin(handler):
        return None, Reply(403, {"error": "拒绝跨站请求"})
    if not csrf_ok(handler, sess):
        return None, Reply(403, {"error": "页面已过期，请刷新后再试", "csrf": True})
    activate(sess)
    return sess, None
