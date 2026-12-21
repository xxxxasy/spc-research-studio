"""联网的共同做法：证书验证、跳转时不带走密钥、看得懂的出错提示。

控制台联网的地方（每一处都只在用户打开对应功能时才连）：AI 助手（用户自己选的 AI 服务）、检查更新（GitHub，
第一次打开时先问用户）、联网查文献（arXiv、Crossref、OpenAlex、Semantic Scholar）、下载公开数据集、
Zotero（云端 api.zotero.org 或本机 127.0.0.1:23119）。清单和发送的内容见 privacy.py。

证书：桌面安装包（PyInstaller）里的 Python 往往找不到系统的根证书，HTTPS 会报“证书验证失败”。这里按顺序选：
  1. truststore（直接用操作系统的证书库，公司代理装的根证书也认）；
  2. certifi（随程序带的 Mozilla 根证书）；
  3. Python 默认（读 OpenSSL 默认位置和 SSL_CERT_FILE）；默认位置里一张证书都没有时，再试系统常见的证书文件
     （macOS 的 /etc/ssl/cert.pem、Linux 的 ca-certificates）。
任何情况下都不关闭证书验证、不关闭主机名检查。

跳转：install() 装上全局的 urllib opener。跳到别的主机或从 https 跳到 http 时，去掉 Authorization、x-api-key、
api-key、x-goog-api-key、Cookie、Zotero-API-Key 等请求头；https 跳到 http 直接拒绝。
带密钥的请求还应使用 add_unredirected_header（见 assistant.py），这样连同一主机的跳转也不带密钥。
"""
from __future__ import annotations

import os
import ssl
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Optional

SENSITIVE_HEADERS = frozenset({"authorization", "proxy-authorization", "x-api-key", "api-key", "x-goog-api-key",
                               "cookie", "zotero-api-key", "x-amz-security-token", "x-amz-date", "x-amz-content-sha256"})
SYSTEM_CA_FILES = ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt",
                   "/etc/ssl/ca-bundle.pem", "/usr/local/etc/openssl/cert.pem", "/opt/homebrew/etc/openssl@3/cert.pem")
_LOCK = threading.Lock()
_CTX: Optional[ssl.SSLContext] = None
_CTX_SOURCE = ""
_INSTALLED = False


def _from_truststore() -> Optional[ssl.SSLContext]:
    try:
        import truststore
    except Exception:
        return None
    try:
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:
        return None


def _from_certifi() -> Optional[ssl.SSLContext]:
    try:
        import certifi
        path = certifi.where()
    except Exception:
        return None
    if not path or not os.path.isfile(path):
        return None
    try:
        return ssl.create_default_context(cafile=path)
    except Exception:
        return None


def _ca_count(ctx: ssl.SSLContext) -> int:
    try:
        return int(ctx.cert_store_stats().get("x509_ca", 0))
    except Exception:
        return 0


def build_context() -> "tuple[ssl.SSLContext, str]":
    """新建一个验证证书的 SSL 上下文，返回 (上下文, 来源说明)。"""
    if not os.environ.get("SSL_CERT_FILE"):        # 用户自己指定了证书文件时，尊重它（走 Python 默认）
        ctx = _from_truststore()
        if ctx is not None:
            return ctx, "truststore"
        ctx = _from_certifi()
        if ctx is not None:
            return ctx, "certifi"
    ctx = ssl.create_default_context()
    source = "default"
    # Windows 的 Python 默认就读系统证书库（cert_store_stats 在那里可能显示 0，因为是按需读的），不另外补
    if sys.platform != "win32" and _ca_count(ctx) == 0:
        for f in SYSTEM_CA_FILES:
            if os.path.isfile(f):
                try:
                    ctx.load_verify_locations(cafile=f)
                    source = "system:" + f
                    break
                except (ssl.SSLError, OSError):
                    continue
    return ctx, source


def ssl_context() -> ssl.SSLContext:
    global _CTX, _CTX_SOURCE
    with _LOCK:
        if _CTX is None:
            ctx, source = build_context()
            if ctx.verify_mode != ssl.CERT_REQUIRED or not ctx.check_hostname:   # 永远验证证书和主机名
                ctx.check_hostname = True
                ctx.verify_mode = ssl.CERT_REQUIRED
            _CTX, _CTX_SOURCE = ctx, source
        return _CTX


def context_source() -> str:
    ssl_context()
    return _CTX_SOURCE


class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """照常跟随跳转，但跳到别的主机时去掉带密钥的请求头；不允许从 https 跳到 http。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old = urllib.parse.urlsplit(req.full_url)
        new = urllib.parse.urlsplit(urllib.parse.urljoin(req.full_url, newurl))
        if old.scheme == "https" and new.scheme != "https":
            raise urllib.error.URLError("拒绝从 https 跳转到不加密的地址")
        nreq = super().redirect_request(req, fp, code, msg, headers, newurl)
        if nreq is not None and (old.hostname or "").lower() != (new.hostname or "").lower():
            for k in list(nreq.headers):
                if k.lower() in SENSITIVE_HEADERS:
                    del nreq.headers[k]
            for k in list(nreq.unredirected_hdrs):
                if k.lower() in SENSITIVE_HEADERS:
                    del nreq.unredirected_hdrs[k]
        return nreq


def build_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl_context()), SafeRedirectHandler)


def install() -> None:
    """装上全局 opener：之后 urllib.request.urlopen（不带 context 参数时）都用上面的证书和跳转规则。可以重复调用。"""
    global _INSTALLED
    if _INSTALLED:
        return
    urllib.request.install_opener(build_opener())
    _INSTALLED = True


def urlopen(req: Any, timeout: float = 30, **kw: Any):
    """urllib.request.urlopen 的替身：先确保装好 opener 再发请求（测试里可以替换 urllib.request.urlopen）。"""
    install()
    return urllib.request.urlopen(req, timeout=timeout, **kw)


def is_cert_error(e: BaseException) -> bool:
    r = getattr(e, "reason", e)
    return isinstance(r, ssl.SSLCertVerificationError) or isinstance(e, ssl.SSLCertVerificationError) or \
        "CERTIFICATE_VERIFY_FAILED" in str(r)


def friendly_error(e: BaseException, service: str = "服务器") -> str:
    """看得懂的联网出错说明。证书问题只建议检查时间、代理和网络，绝不建议关闭证书验证。"""
    r = getattr(e, "reason", e)
    if is_cert_error(e):
        return (f"无法验证{service}的安全证书，连接已中止。请检查电脑的日期和时间是否正确；"
                "如果在公司或学校网络里，可能是网络代理替换了证书，请联系网络管理员把它的根证书装进系统。"
                "为了你的数据安全，控制台始终验证证书。")
    if isinstance(r, ssl.SSLError):
        return f"和{service}建立加密连接失败（{type(r).__name__}），请检查网络或代理设置后再试。"
    if isinstance(r, TimeoutError) or "timed out" in str(r):
        return f"{service}响应超时，请稍后再试（或检查网络）。"
    return f"连不上{service}（{r}），请检查网络。"
