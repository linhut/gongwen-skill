# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""统一外呼层：超时、限量读取、SSRF 防护、逐跳重定向与 DoH 兜底。"""
from __future__ import annotations

import http.client
import ipaddress
import json
import logging
import os
import socket
import urllib.parse
from typing import cast

_logger = logging.getLogger(__name__)

TIMEOUT_CORE = 10
TIMEOUT_ENHANCED = 15
TIMEOUT_LLM = 30

#: 默认响应上限；调用方可按 JSON、字体包等场景收紧或放宽。
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
_DOH_RESPONSE_BYTES = 64 * 1024
_READ_CHUNK_BYTES = 64 * 1024


def _package_version() -> str:
    try:
        from importlib.metadata import version
        return version("gongwen-skill")
    except Exception:  # noqa: BLE001
        return "dev"


USER_AGENT = "gongwen-skill/" + _package_version()
BROWSER_USER_AGENT = "Mozilla/5.0"


class ResponseTooLarge(OSError):
    """响应超过调用方声明的字节上限。"""


def read_response_limited(response, max_bytes: int = MAX_RESPONSE_BYTES) -> bytes:
    """分块读取响应，超过上限立即失败，不先把整个响应载入内存。"""
    if not isinstance(max_bytes, int) or max_bytes <= 0:
        raise ValueError("max_bytes 必须是正整数")
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = response.read(min(_READ_CHUNK_BYTES, max_bytes - total + 1))
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise ResponseTooLarge(f"响应超过 {max_bytes} 字节上限")
        chunks.append(chunk)
        if total == max_bytes:
            # 多读取一个字节以区分“恰好达到上限”和“响应被截断”。
            if response.read(1):
                raise ResponseTooLarge(f"响应超过 {max_bytes} 字节上限")
            break
    return b"".join(chunks)


def _public_ip(value: str) -> bool:
    """仅接受可路由公网地址，覆盖 IPv4/IPv6、映射地址及各类特殊用途段。"""
    try:
        ip = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    return bool(ip.is_global and not ip.is_multicast and not ip.is_unspecified)


def _parse_url(url: str) -> tuple[urllib.parse.SplitResult, str, int]:
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in str(url)):
        raise ValueError("URL 含控制字符")
    parsed = urllib.parse.urlsplit(str(url))
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError("仅允许 http/https URL")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URL 不允许携带用户信息")
    host = (parsed.hostname or "").rstrip(".").lower()
    if not host:
        raise ValueError("URL 缺少主机名")
    try:
        port = parsed.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise ValueError("URL 端口无效") from exc
    return parsed, host, port


def _resolve_addresses(host: str, port: int, *, allow_private: bool = False,
                       allow_loopback: bool = False) -> list[str]:
    """解析并检查全部地址；任一非公网地址都拒绝，避免解析结果择优绕过。"""
    try:
        literal = ipaddress.ip_address(host.split("%", 1)[0])
        addresses = [str(literal)]
    except ValueError:
        if host in ("localhost", "localhost.localdomain"):
            addresses = ["::1", "127.0.0.1"]
        else:
            try:
                infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            except OSError as exc:
                raise OSError(f"域名解析失败: {host}") from exc
            addresses = list(dict.fromkeys(cast(str, info[4][0]) for info in infos))
    if not addresses:
        raise ValueError("主机没有可用解析地址")
    if allow_private:
        return addresses
    for value in addresses:
        try:
            ip = ipaddress.ip_address(value.split("%", 1)[0])
        except ValueError as exc:
            raise ValueError(f"解析地址无效: {value}") from exc
        if allow_loopback and ip.is_loopback:
            continue
        if not _public_ip(value):
            raise ValueError(f"拒绝非公网解析地址: {value}")
    return addresses


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """连接已验证 IP，HTTP Host 仍使用原主机名，避免连接前二次 DNS。"""

    def __init__(self, host: str, ip: str, port: int, timeout: float):
        super().__init__(host, port=port, timeout=timeout)
        self._validated_ip = ip

    def connect(self):
        self.sock = socket.create_connection((self._validated_ip, self.port), self.timeout)


class _PinnedHTTPSConnection(_PinnedHTTPConnection, http.client.HTTPSConnection):
    """固定目标 IP，同时保留原域名的 TLS SNI 与证书校验。"""

    def __init__(self, host: str, ip: str, port: int, timeout: float):
        http.client.HTTPSConnection.__init__(self, host, port=port, timeout=timeout)
        self._validated_ip = ip

    def connect(self):
        sock = socket.create_connection((self._validated_ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(  # pyright: ignore[reportAttributeAccessIssue]
            sock, server_hostname=self.host)


def _request_once(parsed: urllib.parse.SplitResult, host: str, port: int,
                  addresses: list[str], timeout: float, method: str,
                  body: bytes | None, headers: dict[str, str]):
    """向已验证地址发一次请求；调用方负责关闭返回的连接与响应。"""
    target = urllib.parse.urlunsplit(("", "", parsed.path or "/", parsed.query, ""))
    last_error: Exception | None = None
    for ip in addresses:
        cls = _PinnedHTTPSConnection if parsed.scheme.lower() == "https" else _PinnedHTTPConnection
        conn = cls(host, ip, port, timeout)
        try:
            conn.request(method, target, body=body, headers=headers)
            return conn.getresponse(), conn
        except Exception as exc:  # 尝试同一主机其他已验证地址
            last_error = exc
            conn.close()
    raise OSError(f"连接失败: {host}") from last_error


class _PinnedResponse:
    """同时持有响应与连接，确保上下文退出时二者都关闭。"""

    def __init__(self, response, connection, url: str):
        self._response = response
        self._connection = connection
        self.url = url

    def __getattr__(self, name):
        return getattr(self._response, name)

    def read(self, *args, **kwargs):
        return self._response.read(*args, **kwargs)

    def close(self):
        try:
            self._response.close()
        finally:
            self._connection.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def _origin(parsed: urllib.parse.SplitResult, host: str, port: int) -> tuple[str, str, int]:
    return parsed.scheme.lower(), host, port


def open_url(url: str, *, timeout: float = TIMEOUT_CORE,
             headers: dict[str, str] | None = None, method: str = "GET",
             body: bytes | None = None, max_redirects: int = 3,
             same_origin: bool = False, https_redirects_only: bool = False,
             allow_private: bool = False, http_loopback_only: bool = False):
    """手工逐跳请求 URL。

    每一跳都解析并验证全部地址，实际 socket 固定到已验证 IP，消除校验与连接
    之间的 DNS 重绑定窗口。默认禁止非公网目标；显式配置的本地 HTTPS 服务可由
    调用方使用 ``allow_private``，HTTP 则可通过 ``http_loopback_only`` 仅开放回环。
    """
    current = str(url)
    request_headers = dict(headers or {})
    initial_origin: tuple[str, str, int] | None = None
    for redirect_count in range(max_redirects + 1):
        parsed, host, port = _parse_url(current)
        if http_loopback_only and parsed.scheme.lower() == "http":
            # 只允许字面回环主机/localhost；普通域名即便解析到回环也不算显式授权。
            is_loopback_name = host in ("localhost", "localhost.localdomain")
            try:
                is_loopback_name = is_loopback_name or ipaddress.ip_address(
                    host.split("%", 1)[0]).is_loopback
            except ValueError:
                pass
            if not is_loopback_name:
                raise ValueError("LLM HTTP 仅允许显式 loopback 地址")
            addresses = _resolve_addresses(host, port, allow_private=True)
            if not all(ipaddress.ip_address(ip.split("%", 1)[0]).is_loopback
                       for ip in addresses):
                raise ValueError("loopback 主机解析到了非回环地址")
        else:
            addresses = _resolve_addresses(
                host, port, allow_private=allow_private, allow_loopback=allow_private)
        origin = _origin(parsed, host, port)
        if initial_origin is None:
            initial_origin = origin
        elif same_origin and origin != initial_origin:
            raise ValueError("拒绝跨源重定向")
        if redirect_count and https_redirects_only and parsed.scheme.lower() != "https":
            raise ValueError("仅允许 HTTPS 重定向")
        response, conn = _request_once(
            parsed, host, port, addresses, timeout, method, body, request_headers)
        status = getattr(response, "status", 200)
        location = response.getheader("Location") if status in (301, 302, 303, 307, 308) else None
        if location:
            try:
                response.close()
            finally:
                conn.close()
            if redirect_count >= max_redirects:
                raise OSError("重定向次数超限")
            current = urllib.parse.urljoin(current, location)
            if status == 303:
                method, body = "GET", None
                request_headers.pop("Authorization", None)
                request_headers.pop("Content-Length", None)
                request_headers.pop("Content-Type", None)
            continue
        return _PinnedResponse(response, conn, current)
    raise OSError("重定向次数超限")


# ---------------------------------------------------------------------------
# DoH 查询与兜底下载
# ---------------------------------------------------------------------------

_DOH_TIMEOUT = 5
_DOH_ENDPOINTS = [
    "https://dns.alidns.com/resolve",
    "https://doh.pub/resolve",
    "https://1.12.12.12/resolve",
    "https://dns.google/resolve",
]


def _doh_endpoints() -> list:
    custom = os.environ.get("GONGWEN_DOH", "").strip()
    if not custom:
        return list(_DOH_ENDPOINTS)
    custom_list = [u.strip() for u in custom.split(",") if u.strip()]
    return custom_list + [u for u in _DOH_ENDPOINTS if u not in custom_list]


def _is_ipv4(s: str) -> bool:
    try:
        ipaddress.IPv4Address(s)
        return True
    except (ipaddress.AddressValueError, TypeError, ValueError):
        return False


def _doh_url(base: str, host: str) -> str:
    """保留端点已有 query（如 access-token），再覆盖 name/type 参数。"""
    parsed = urllib.parse.urlsplit(base)
    if parsed.scheme.lower() != "https":
        raise ValueError("DoH 端点仅支持 HTTPS")
    query = dict(urllib.parse.parse_qsl(parsed.query, keep_blank_values=True))
    query.update({"name": host, "type": "A"})
    return urllib.parse.urlunsplit(parsed._replace(query=urllib.parse.urlencode(query)))


def resolve_via_doh(host: str) -> list:
    for base in _doh_endpoints():
        try:
            req_url = _doh_url(base, host)
            with open_url(req_url, timeout=_DOH_TIMEOUT, headers={
                    "Accept": "application/dns-json", "User-Agent": USER_AGENT}) as resp:
                data = json.loads(read_response_limited(resp, _DOH_RESPONSE_BYTES).decode(
                    "utf-8", errors="replace"))
            ips = [a.get("data", "") for a in data.get("Answer", [])
                   if a.get("type") == 1 and _is_ipv4(a.get("data", ""))]
            if ips:
                return list(dict.fromkeys(ips))
        except Exception as e:
            _logger.debug("DoH 端点 %s 查询 %s 失败: %s", base, host, e)
    return []


class _DoHHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, ip, timeout=None):
        super().__init__(host, timeout=timeout)
        self._doh_ip = ip

    def connect(self):
        sock = socket.create_connection((self._doh_ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(  # pyright: ignore[reportAttributeAccessIssue]
            sock, server_hostname=self.host)


def _http_get_via_ip(host, ip, path, timeout, headers,
                     max_bytes: int = MAX_RESPONSE_BYTES):
    if not _public_ip(ip):
        raise ValueError(f"拒绝连接非公网 DoH 地址: {ip}")
    conn = _DoHHTTPSConnection(host, ip, timeout=timeout)
    try:
        conn.request("GET", path, headers=headers)
        resp = conn.getresponse()
        return resp.status, read_response_limited(resp, max_bytes), resp.getheader("Location")
    finally:
        conn.close()


def download_with_doh_fallback(url, timeout=TIMEOUT_ENHANCED, headers=None,
                               max_redirects=5, max_bytes=MAX_RESPONSE_BYTES):
    """限量下载；失败时以 DoH 公网 IP 直连，且只允许 HTTPS 重定向。"""
    request_headers = dict(headers or {"User-Agent": USER_AGENT})
    try:
        with open_url(url, timeout=timeout, headers=request_headers,
                      max_redirects=max_redirects, https_redirects_only=True) as resp:
            status = getattr(resp, "status", 200)
            if not 200 <= status < 300:
                raise OSError(f"HTTP {status}")
            return read_response_limited(resp, max_bytes)
    except Exception as normal_err:
        parsed, _host, _port = _parse_url(url)
        if parsed.scheme.lower() != "https":
            raise
        last_err: Exception = normal_err

    current = url
    for redirect_count in range(max_redirects + 1):
        parsed, host, _port = _parse_url(current)
        if parsed.scheme.lower() != "https":
            raise ValueError("DoH 兜底仅允许 HTTPS URL/重定向")
        ips = resolve_via_doh(host)
        if not ips or not all(_public_ip(ip) for ip in ips):
            raise ValueError(f"DoH 未返回可信公网地址: {host}")
        path = urllib.parse.urlunsplit(("", "", parsed.path or "/", parsed.query, ""))
        redirected = False
        for ip in ips:
            try:
                status, data, location = _http_get_via_ip(
                    host, ip, path, timeout, request_headers, max_bytes=max_bytes)
                if status in (301, 302, 303, 307, 308) and location:
                    if redirect_count >= max_redirects:
                        raise OSError("下载重定向次数超限")
                    current = urllib.parse.urljoin(current, location)
                    redirected = True
                    break
                if 200 <= status < 300:
                    return data
                last_err = OSError(f"HTTP {status} via DoH IP {ip}")
            except Exception as ip_err:
                last_err = ip_err
        if redirected:
            continue
        raise last_err
    raise OSError("下载重定向次数超限: " + url)
