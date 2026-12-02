# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the MIT License. See the LICENSE file for details.
"""
engine.net -- 外呼统一网络层：超时分级常量表 + 统一 UA + DoH 直连兜底。

为什么需要（审计 M-6）：全项目七处网络外呼各自硬编码超时（8/10/12/15/30/60s），
缺乏统一常量表与「可选增强不卡主流程」的一致策略。尤其 LLM 调用 60s：
内网无外网环境下会卡满一分钟才降级，与字体下载已收紧到 15s 的设计原则相悖。

超时分级（审计 O9 规格）：
  - TIMEOUT_CORE     = 10s  核心路径：主流程依赖的外呼（背景资料 URL 抓取等）
  - TIMEOUT_ENHANCED = 15s  增强路径：可选增强能力（字体下载、web 核验兜底、
                            policy 检索）——失败只降级不阻塞，但也不宜久等
  - TIMEOUT_LLM      = 30s  LLM 调用：大模型推理响应天然偏慢，单独分级

UA 策略：
  - USER_AGENT          自报家门（gongwen-skill/<版本>），API / 下载场景
  - BROWSER_USER_AGENT  伪装浏览器（仅搜索引擎结果页抓取等反爬场景）

DoH 直连兜底（自 gongwen.cli.netcheck 下沉，CLI 层保持 re-export 兼容）：
  常规下载失败（疑似 DNS 污染）时，自动用 DoH 真实 IP + TLS SNI 直连。
  证书校验保持针对真实域名（server_hostname），安全不降级，用户零操作。
"""
from __future__ import annotations

import http.client
import ipaddress
import json
import logging
import os
import socket
import urllib.parse
import urllib.request

_logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 超时分级常量表（全项目外呼唯一取值来源）
# ---------------------------------------------------------------------------

#: 核心路径：主流程依赖的外呼（失败会影响主功能交付）
TIMEOUT_CORE = 10

#: 增强路径：可选增强能力（失败仅降级，不阻塞主流程）
TIMEOUT_ENHANCED = 15

#: LLM 调用：大模型响应偏慢，单独分级（原 auto_optimizer 60s 收紧至此）
TIMEOUT_LLM = 30


def _package_version() -> str:
    """运行时取包版本号（UA 自报家门用）；元数据缺失时返回 dev。"""
    try:
        from importlib.metadata import version
        return version("gongwen-skill")
    except Exception:  # noqa: BLE001 - 元数据缺失（如直接源码运行）不影响功能
        return "dev"


#: 统一 UA：自报家门（API 调用 / 文件下载）
USER_AGENT = "gongwen-skill/" + _package_version()

#: 伪装浏览器 UA：仅用于搜索引擎结果页等反爬场景（自报家门会被拒）
BROWSER_USER_AGENT = "Mozilla/5.0"


# ---------------------------------------------------------------------------
# DoH（DNS over HTTPS）：真实 IP 解析 + 直连下载兜底
# 自 gongwen.cli.netcheck 下沉（v2.26.0），CLI 层 re-export 保持向后兼容。
# ---------------------------------------------------------------------------

# 超时（秒）：DoH 查询每个端点，短超时快速降级
_DOH_TIMEOUT = 5

# 默认 DoH 端点：优先国内公共 DoH（实测 2026-09-03 可用，Cloudflare 不可达）。
# 环境变量 GONGWEN_DOH 可覆盖/追加自定义端点（如用户自建 oaifree 服务）。
# 格式：application/dns-json GET 风格，追加 ?name=X&type=A 查询
_DOH_ENDPOINTS = [
    "https://dns.alidns.com/resolve",    # 阿里公共 DNS
    "https://doh.pub/resolve",            # 腾讯 DNSPod
    "https://1.12.12.12/resolve",         # 腾讯 DNSPod（IP 直连）
    "https://dns.google/resolve",         # Google（备用，实测可用）
]


def _doh_endpoints() -> list:
    """返回 DoH 端点列表：环境变量 GONGWEN_DOH 置顶，其余跟随默认列表。"""
    custom = os.environ.get("GONGWEN_DOH", "").strip()
    if not custom:
        return list(_DOH_ENDPOINTS)
    # 支持逗号分隔多个自定义端点（如 GONGWEN_DOH=a.com/x,b.com/y）
    custom_list = [u.strip() for u in custom.split(",") if u.strip()]
    return custom_list + [u for u in _DOH_ENDPOINTS if u not in custom_list]


def _is_ipv4(s: str) -> bool:
    """判断字符串是否为合法 IPv4 地址。"""
    try:
        ipaddress.IPv4Address(s)
        return True
    except (ipaddress.AddressValueError, TypeError, ValueError):
        return False


def resolve_via_doh(host: str) -> list:
    """通过 DoH 查询域名的真实 IPv4 地址（多端点降级）。

    Args:
        host: 域名，如 "github.com"。

    Returns:
        IPv4 地址列表；全部端点失败时返回空列表。
    """
    for base in _doh_endpoints():
        try:
            query = urllib.parse.urlencode({"name": host, "type": "A"})
            url = base + "?" + query
            req = urllib.request.Request(url, headers={
                "Accept": "application/dns-json",
                "User-Agent": USER_AGENT,
            })
            with urllib.request.urlopen(req, timeout=_DOH_TIMEOUT) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            ips = [
                a.get("data", "") for a in data.get("Answer", [])
                if a.get("type") == 1 and _is_ipv4(a.get("data", ""))
            ]
            if ips:
                return list(dict.fromkeys(ips))  # 去重保序
        except Exception as e:
            _logger.debug("DoH 端点 %s 查询 %s 失败: %s", base, host, e)
            continue
    return []


class _DoHHTTPSConnection(http.client.HTTPSConnection):
    """用 DoH 真实 IP 直连的 HTTPS 连接（TLS SNI 保持真实域名）。

    证书校验仍针对真实域名（server_hostname=host），安全不降级：
    连接的目标 IP 来自 DoH 真实解析，但 TLS 握手/证书校验完全等价于
    常规 HTTPS 请求，只是绕过了被污染的系统 DNS。
    """

    def __init__(self, host, ip, timeout=None):
        super().__init__(host, timeout=timeout)
        self._doh_ip = ip

    def connect(self):
        """连接 DoH 解析出的真实 IP，TLS 握手仍使用真实域名（SNI）。"""
        sock = socket.create_connection((self._doh_ip, self.port), self.timeout)
        # _context 为 http.client 私有属性，typeshed 未声明（原 netcheck 同款实现）
        self.sock = self._context.wrap_socket(  # pyright: ignore[reportAttributeAccessIssue]
            sock, server_hostname=self.host)


def _http_get_via_ip(host, ip, path, timeout, headers):
    """通过指定 IP 发起 HTTPS GET（SNI/证书校验针对 host），返回 (status, data, location)。"""
    conn = _DoHHTTPSConnection(host, ip, timeout=timeout)
    try:
        conn.request("GET", path, headers=headers)
        resp = conn.getresponse()
        return resp.status, resp.read(), resp.getheader("Location")
    finally:
        conn.close()


def download_with_doh_fallback(url, timeout=TIMEOUT_ENHANCED, headers=None, max_redirects=5):
    """下载 URL 内容；常规下载失败时自动用 DoH 真实 IP + TLS SNI 直连兜底。

    Args:
        url: http(s) 下载地址。
        timeout: 单次请求超时（秒），默认 TIMEOUT_ENHANCED（增强路径 15s）。
        headers: 附加请求头（dict）；缺省用统一 UA。
        max_redirects: 最大跟随重定向次数（兜底路径手动处理 3xx）。

    Returns:
        bytes: 响应体。

    Raises:
        Exception: 常规与 DoH 兜底均失败时抛出（由调用方决定提示）。

    Note:
        - 常规 urllib 请求自动跟随重定向；兜底路径手动跟随并重新解析新域名。
        - 仅 https 参与 DoH 兜底（http 无 TLS，无 SNI 语义）。
        - 证书校验不降级：wrap_socket 时 server_hostname=host，等价常规 HTTPS。
    """
    if headers is None:
        headers = {"User-Agent": USER_AGENT}
    current = url
    for _ in range(max_redirects + 1):
        parsed = urllib.parse.urlsplit(current)
        host = parsed.hostname or ""
        is_https = parsed.scheme == "https"
        try:
            req = urllib.request.Request(current, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as normal_err:
            if not is_https:
                raise
            ips = resolve_via_doh(host)
            last_err = normal_err
            redirected = False
            for ip in ips:
                try:
                    status, data, location = _http_get_via_ip(
                        host, ip, parsed.path or "/", timeout, headers,
                    )
                except Exception as ip_err:
                    last_err = ip_err
                    continue
                if status in (301, 302, 303, 307, 308) and location:
                    current = urllib.parse.urljoin(current, location)
                    redirected = True
                    break
                if 200 <= status < 300:
                    return data
                if status >= 400:
                    # 4xx/5xx 一般为真实错误，但不排除中间设备干扰（如 400），
                    # 已尝试下一 IP；全部失败后抛出最后错误。
                    last_err = OSError("HTTP " + str(status) + " via DoH IP " + ip)
                    continue
                last_err = OSError("HTTP " + str(status) + " via DoH IP " + ip)
                continue
            if redirected:
                continue
            raise last_err
    raise OSError("下载重定向次数超限: " + url)
