"""个人数据文件的读写（加密是透明的）：各模块读写研究笔记本、我的偏好、文献卡片、数据集库等都经过这里。

- 没有设置密码（本机默认）：和以前一样存成普通文件（明文），读写结果完全相同。
- 设置了密码、或者服务器多用户模式：登录时解开这个账号的数据密钥（DEK，随机 256 位，只在服务器内存里），
  写文件时用 AES-256-GCM 加密（cryptography 包的 AESGCM；本程序不自己实现任何密码算法），
  读文件时自动解密。加密文件以 MAGIC 开头，后面是 12 字节随机数和密文（含认证标签），
  所以明文文件和加密文件可以混在一起（迁移到一半也能正常读）。
- 账号目录里有 .encrypted 标记文件时，没有数据密钥（没登录、后台线程）就拒绝写入，
  绝不会把本该加密的数据以明文写到硬盘上，也不会用空内容覆盖加密的文件。
- 加密只保护“硬盘上的文件”：程序运行、你登录着的时候，数据在内存里是明文（见使用手册“账号、隐私与加密”）。

哪些文件算个人数据、会被加密：SENSITIVE 列表（AI 设置和密钥、AI 对话记录、AI 用量记录、研究笔记本、我的偏好、文献知识库卡片和缓存、
论文初稿、论文复现记录、我的数据集库、自定义统计量、方案采纳案例）。
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import time
from pathlib import Path
from typing import Any, Callable, Iterable, List, Optional, Union

from . import resources

try:   # 可选依赖：没有时登录仍可用，但不加密，页面会明确说明
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM as _AESGCM
except Exception:   # noqa: BLE001 —— ImportError 或者装坏了的 cryptography
    _AESGCM = None

MAGIC = b"SPCENC1\n"
NONCE = 12
KEY_BYTES = 32
MARKER = ".encrypted"
PathLike = Union[str, Path]

# 相对个人目录的个人数据（目录表示其下所有文件）
SENSITIVE: List[str] = ["assistant.json", "ai_history.json", "ai_usage.jsonl", "ai_usage_marks.json", "ai_prices.json", "notebook.json", "profile.json", "cases.jsonl",
                        "knowledge", "papers", "repro", "datasets", "methods"]


class LockedError(PermissionError):
    """数据已加密但还没有登录（没有数据密钥）。是 OSError 的子类，各模块原有的“读不了文件”处理照常生效。"""


class CryptoUnavailable(RuntimeError):
    """这个环境没有 cryptography 包。"""


def available() -> bool:
    """能否加密（cryptography 可用）。"""
    return _AESGCM is not None


# ====================================================================== 底层：加密一段字节
def _aes(key: bytes):
    if _AESGCM is None:
        raise CryptoUnavailable("此环境缺少加密组件，数据未加密")
    if not isinstance(key, (bytes, bytearray)) or len(key) != KEY_BYTES:
        raise ValueError("数据密钥长度不对")
    return _AESGCM(bytes(key))


def seal(data: bytes, key: bytes, aad: bytes = MAGIC) -> bytes:
    nonce = os.urandom(NONCE)
    return MAGIC + nonce + _aes(key).encrypt(nonce, bytes(data), aad)


def is_sealed(blob: bytes) -> bool:
    return bytes(blob[:len(MAGIC)]) == MAGIC


def unseal(blob: bytes, key: bytes, aad: bytes = MAGIC) -> bytes:
    if not is_sealed(blob) or len(blob) < len(MAGIC) + NONCE + 16:
        raise ValueError("不是加密文件")
    n0 = len(MAGIC)
    try:
        return _aes(key).decrypt(bytes(blob[n0:n0 + NONCE]), bytes(blob[n0 + NONCE:]), aad)
    except CryptoUnavailable:
        raise
    except Exception:   # InvalidTag：密钥不对或文件被改过
        raise ValueError("文件解密失败（密钥不对或文件已损坏）") from None


# ====================================================================== 当前账号的密钥
def _dek() -> Optional[bytes]:
    acc = resources.current_account()
    return acc.dek if acc is not None else None


def home_encrypted(home: Optional[Path] = None) -> bool:
    """这个数据目录是否要求加密（有 .encrypted 标记）。"""
    return (Path(home) if home is not None else resources.user_home()).joinpath(MARKER).is_file()


def _write_key() -> Optional[bytes]:
    """写文件用的密钥：登录着就是数据密钥；目录要求加密但没有密钥时拒绝写（不落明文）。"""
    key = _dek()
    if key is not None:
        return key
    if home_encrypted():
        raise LockedError("数据已加密，请先登录")
    return None


# ====================================================================== 读
def read_bytes(path: PathLike) -> bytes:
    raw = Path(path).read_bytes()
    if not is_sealed(raw):
        return raw
    key = _dek()
    if key is None:
        raise LockedError("数据已加密，请先登录")
    return unseal(raw, key)


def read_text(path: PathLike, encoding: str = "utf-8") -> str:
    return read_bytes(path).decode(encoding)


def read_json(path: PathLike) -> Any:
    return json.loads(read_text(path))


# ====================================================================== 写（先写临时文件再替换）
def _atomic(path: Path, body: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{secrets.token_hex(4)}.tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(body)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    try:
        os.chmod(tmp, mode)
    except OSError:
        pass
    os.replace(tmp, path)


def encode(data: bytes) -> bytes:
    """按当前账号把要写的内容加密（不需要加密时原样返回）。"""
    key = _write_key()
    return seal(data, key) if key is not None else bytes(data)


def write_bytes(path: PathLike, data: bytes, mode: int = 0o600) -> None:
    _atomic(Path(path), encode(data), mode)


def write_text(path: PathLike, text: str, encoding: str = "utf-8", mode: int = 0o600) -> None:
    write_bytes(path, text.encode(encoding), mode)


def write_json(path: PathLike, obj: Any, **dumps_kw: Any) -> None:
    dumps_kw.setdefault("ensure_ascii", False)
    write_text(path, json.dumps(obj, **dumps_kw))


def append_text(path: PathLike, text: str, encoding: str = "utf-8") -> None:
    """在文件末尾追加（加密时整份读出、追加、重新加密写回）。"""
    p = Path(path)
    key = _write_key()
    if key is None and not (p.is_file() and is_sealed(p.read_bytes()[:len(MAGIC)])):
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding=encoding) as fh:
            fh.write(text)
        return
    old = read_text(p, encoding) if p.is_file() else ""
    write_text(p, old + text, encoding)


# ====================================================================== 迁移：整个数据目录加密 / 解密
def sensitive_files(home: Path) -> List[Path]:
    """数据目录里属于个人数据的文件（不含 .tmp 临时文件）。"""
    out: List[Path] = []
    for name in SENSITIVE:
        p = home / name
        if p.is_file():
            out.append(p)
        elif p.is_dir():
            out += sorted(f for f in p.rglob("*") if f.is_file() and not f.is_symlink() and not f.name.endswith(".tmp"))
    return out


def _convert(files: Iterable[Path], fn: Callable[[bytes], Optional[bytes]]) -> int:
    n = 0
    for f in files:
        raw = f.read_bytes()
        new = fn(raw)
        if new is None:
            continue
        _atomic(f, new, 0o600)
        n += 1
    return n


def encrypt_tree(home: Path, key: bytes) -> int:
    """把数据目录里还没加密的个人数据文件加密（已经加密的跳过，可重复调用）。

    先把要改的文件复制到 .backup-加密前-<时间>/，全部成功后删除备份；中途出错时用备份恢复并抛出错误。
    """
    home = Path(home)
    _aes(key)   # 先确认能加密
    todo = [f for f in sensitive_files(home) if not is_sealed(f.read_bytes()[:len(MAGIC)])]
    if not todo:
        return 0
    backup = home / f".backup-before-encrypt-{int(time.time())}"
    backup.mkdir(mode=0o700, parents=True, exist_ok=True)
    copies = []
    try:
        for i, f in enumerate(todo):
            b = backup / f"{i:06d}"
            shutil.copy2(f, b)
            copies.append((f, b))
        n = _convert(todo, lambda raw: None if is_sealed(raw) else seal(raw, key))
    except BaseException:
        for f, b in copies:
            try:
                os.replace(b, f)
            except OSError:
                pass
        shutil.rmtree(backup, ignore_errors=True)
        raise
    shutil.rmtree(backup, ignore_errors=True)
    return n


def decrypt_tree(home: Path, key: bytes) -> int:
    """把数据目录里加密的文件解密成普通文件（取消密码时用；每个文件单独原子替换，可重复调用）。"""
    return _convert(sensitive_files(Path(home)), lambda raw: unseal(raw, key) if is_sealed(raw) else None)


def leftover_backups(home: Path) -> List[Path]:
    return sorted(Path(home).glob(".backup-before-encrypt-*"))


def remove_leftover_backups(home: Path) -> None:
    """加密中途程序被强行关闭时留下的明文备份：确认数据已加密后删掉。"""
    for b in leftover_backups(home):
        shutil.rmtree(b, ignore_errors=True)


def set_marker(home: Path, on: bool) -> None:
    m = Path(home) / MARKER
    if on:
        m.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        m.write_text("此目录里的个人数据已加密；请在 SPC 科研控制台登录后使用。\n", encoding="utf-8")
    else:
        try:
            m.unlink()
        except FileNotFoundError:
            pass
