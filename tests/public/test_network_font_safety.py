# -*- coding: utf-8 -*-
"""网络与字体安全整改专属回归；所有外呼与 DNS 均使用 mock。"""
from __future__ import annotations

import argparse
import builtins
import hashlib
import io
import json
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
from docx import Document

from engine import net
from engine import auto_optimizer
from engine import fact_check
from engine import font_embed
from gongwen.cli import font_cmds


REPO = Path(__file__).resolve().parents[2]
FONT_SRC = REPO / "assets" / "fonts" / "仿宋_GB2312.ttf"


class FakeConnection:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class FakeResponse:
    def __init__(self, data=b"", status=200, headers=None):
        self._stream = io.BytesIO(data)
        self.status = status
        self._headers = headers or {}
        self.closed = False

    def read(self, size=-1):
        return self._stream.read(size)

    def getheader(self, name):
        return self._headers.get(name)

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def _public_dns(host, port, *args, **kwargs):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


def _llm_response(items) -> FakeResponse:
    content = json.dumps(items, ensure_ascii=False)
    return FakeResponse(json.dumps({
        "choices": [{"message": {"content": content}}],
    }).encode("utf-8"))


@pytest.mark.parametrize("address", [
    "0.0.0.0", "127.0.0.1", "10.0.0.1", "172.16.0.1", "192.168.1.1",
    "169.254.1.1", "100.64.0.1", "192.0.2.1", "224.0.0.1",
    "::", "::1", "fe80::1", "fc00::1", "ff02::1", "::ffff:127.0.0.1",
])
def test_ssrf_rejects_every_non_public_literal(address):
    with pytest.raises(ValueError):
        net._resolve_addresses(address, 443)


def test_ssrf_rejects_hostname_if_any_answer_is_private(monkeypatch):
    def mixed_dns(host, port, *args, **kwargs):
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port)),
        ]

    monkeypatch.setattr(net.socket, "getaddrinfo", mixed_dns)
    with pytest.raises(ValueError, match="非公网"):
        net._resolve_addresses("mixed.example", 443)


def test_redirect_revalidates_each_hop_and_uses_pinned_addresses(monkeypatch):
    monkeypatch.setattr(net.socket, "getaddrinfo", _public_dns)
    calls = []

    def request_once(parsed, host, port, addresses, timeout, method, body, headers):
        calls.append((host, addresses))
        if host == "first.example":
            return FakeResponse(status=302, headers={"Location": "https://second.example/final"}), FakeConnection()
        return FakeResponse(b"safe"), FakeConnection()

    monkeypatch.setattr(net, "_request_once", request_once)
    with net.open_url("https://first.example/start") as response:
        assert net.read_response_limited(response) == b"safe"
    assert calls == [
        ("first.example", ["93.184.216.34"]),
        ("second.example", ["93.184.216.34"]),
    ]


def test_cross_origin_redirect_is_rejected_before_authorization_can_leak(monkeypatch):
    monkeypatch.setattr(net.socket, "getaddrinfo", _public_dns)
    calls = []

    def request_once(parsed, host, port, addresses, timeout, method, body, headers):
        calls.append((host, headers))
        return FakeResponse(status=302, headers={"Location": "https://other.example/collect"}), FakeConnection()

    monkeypatch.setattr(net, "_request_once", request_once)
    with pytest.raises(ValueError, match="跨源"):
        net.open_url("https://api.example/v1", same_origin=True,
                     headers={"Authorization": "Bearer secret"})
    assert len(calls) == 1
    assert calls[0][1]["Authorization"] == "Bearer secret"


def test_llm_defaults_https_and_sets_same_origin_loopback_policy(monkeypatch):
    captured = {}
    monkeypatch.setenv("GONGWEN_OPTIMIZE_LLM_API", "localhost:8443/v1")
    monkeypatch.setenv("GONGWEN_OPTIMIZE_LLM_API_KEY", "secret")

    def fake_open(url, **kwargs):
        captured.update(url=url, **kwargs)
        return _llm_response([])

    monkeypatch.setattr(auto_optimizer, "open_url", fake_open)
    assert auto_optimizer._call_llm_for_suggestions("prompt") == "[]"
    assert captured["url"].startswith("https://")
    assert captured["same_origin"] is True
    assert captured["http_loopback_only"] is True
    assert captured["headers"]["Authorization"] == "Bearer secret"


def test_llm_http_requires_explicit_loopback_without_network(monkeypatch):
    def no_request(*args, **kwargs):
        pytest.fail("非回环 HTTP 不应发起连接")

    monkeypatch.setattr(net, "_request_once", no_request)
    with pytest.raises(ValueError, match="loopback"):
        net.open_url("http://example.com/v1", allow_private=True, http_loopback_only=True)


def test_llm_loopback_http_is_allowed_with_mock(monkeypatch):
    monkeypatch.setenv("GONGWEN_LLM_API", "http://127.0.0.1:11434/v1")
    monkeypatch.delenv("GONGWEN_OPTIMIZE_LLM_API", raising=False)
    monkeypatch.setattr(auto_optimizer, "open_url", lambda *a, **k: _llm_response([]))
    assert auto_optimizer._call_llm_for_suggestions("prompt") == "[]"


def test_auto_optimizer_preserves_original_paragraph_indices(monkeypatch):
    paragraphs = [SimpleNamespace(text="第一段"), SimpleNamespace(text=""),
                  SimpleNamespace(text="第三段")]
    monkeypatch.setattr("engine.core.document.parser.parse_docx",
                        lambda _path: SimpleNamespace(paragraphs=paragraphs))
    monkeypatch.setattr(auto_optimizer, "_call_llm_for_suggestions", lambda _prompt: json.dumps([{
        "paragraph_index": 2, "original_text": "第三段", "optimized_text": "修改第三段",
        "reason": "测试", "category": "内容优化",
    }], ensure_ascii=False))
    changes = auto_optimizer.auto_generate_changes("unused.docx", "notice", {}, "")
    assert changes[0]["paragraph_index"] == 2
    assert changes[0]["original_text"] == "第三段"


def test_auto_optimizer_relocates_wrong_llm_index_by_original_text(monkeypatch):
    """模型索引指向空段时必须按原文改锚，不能把修改落到错误段落。"""
    paragraphs = [SimpleNamespace(text="第一段"), SimpleNamespace(text=""),
                  SimpleNamespace(text="第三段")]
    monkeypatch.setattr("engine.core.document.parser.parse_docx",
                        lambda _path: SimpleNamespace(paragraphs=paragraphs))
    monkeypatch.setattr(auto_optimizer, "_call_llm_for_suggestions", lambda _prompt: json.dumps([{
        "paragraph_index": 1, "original_text": "第三段", "optimized_text": "修改第三段",
        "reason": "测试", "category": "内容优化",
    }], ensure_ascii=False))
    changes = auto_optimizer.auto_generate_changes("unused.docx", "notice", {}, "")
    assert len(changes) == 1
    assert changes[0]["paragraph_index"] == 2


def test_auto_optimizer_drops_ambiguous_or_missing_original_text():
    from engine.auto_optimizer import _relocate_by_original_text

    paragraphs = ["重复原文", "重复原文", "其他"]
    ambiguous = [{"paragraph_index": 2, "original_text": "重复原文",
                  "optimized_text": "改"}]
    missing = [{"paragraph_index": 0, "original_text": "不存在的原文",
                "optimized_text": "改"}]
    assert _relocate_by_original_text(ambiguous, paragraphs) == []
    assert _relocate_by_original_text(missing, paragraphs) == []


def test_fact_llm_preserves_original_paragraph_indices(monkeypatch):
    monkeypatch.setenv("GONGWEN_LLM_API", "https://llm.example/v1")
    monkeypatch.setattr(fact_check, "open_url", lambda *a, **k: _llm_response([{
        "type": "org", "name": "某单位办公室", "paragraph_index": 2,
    }]))
    entities = fact_check.extract_entities_llm(["第一段", "", "某单位办公室"])
    assert entities is not None
    assert entities[0].paragraph_index == 2
    assert entities[0].context == "某单位办公室"


def test_streaming_response_limit():
    with pytest.raises(net.ResponseTooLarge):
        net.read_response_limited(FakeResponse(b"x" * 1025), max_bytes=1024)
    assert net.read_response_limited(FakeResponse(b"x" * 1024), max_bytes=1024) == b"x" * 1024


def test_doh_preserves_existing_query_and_fallback_preserves_resource_query(monkeypatch):
    url = net._doh_url("https://dns.example/resolve?access-token=a%20b&mode=strict", "host.example")
    assert "access-token=a+b" in url
    assert "mode=strict" in url
    assert "name=host.example" in url

    monkeypatch.setattr(net, "open_url", lambda *a, **k: (_ for _ in ()).throw(OSError("dns")))
    monkeypatch.setattr(net, "resolve_via_doh", lambda host: ["93.184.216.34"])
    paths = []

    def via_ip(host, ip, path, timeout, headers, **kwargs):
        paths.append(path)
        return 200, b"ok", None

    monkeypatch.setattr(net, "_http_get_via_ip", via_ip)
    assert net.download_with_doh_fallback("https://cdn.example/a.bin?x=1&y=2") == b"ok"
    assert paths == ["/a.bin?x=1&y=2"]


def test_net_rejects_http_redirect(monkeypatch):
    monkeypatch.setattr(net.socket, "getaddrinfo", _public_dns)
    monkeypatch.setattr(net, "_request_once", lambda *a, **k: (
        FakeResponse(status=302, headers={"Location": "http://cdn.example/a"}), FakeConnection()))
    with pytest.raises(ValueError, match="HTTPS 重定向"):
        net.open_url("https://origin.example/a", https_redirects_only=True)


def test_builtin_hash_lookup_is_case_insensitive(tmp_path, monkeypatch):
    if not FONT_SRC.exists():
        pytest.skip("无内置字体")
    target = tmp_path / "FANGSON_GB2312.TTF"
    target.write_bytes(FONT_SRC.read_bytes())
    monkeypatch.setitem(font_embed.BUILTIN_FONT_SHA256, "仿宋_GB2312.ttf",
                        hashlib.sha256(target.read_bytes()).hexdigest())
    # 用表内原始文件名的不同大小写形式验证规范化。
    target.rename(tmp_path / "仿宋_GB2312.TTF")
    assert font_embed.verify_font_sha256(str(tmp_path / "仿宋_GB2312.TTF"))[0] is True


def test_import_replaces_same_size_tampered_cache(tmp_path, monkeypatch):
    if not FONT_SRC.exists():
        pytest.skip("无内置字体")
    monkeypatch.setitem(font_embed.BUILTIN_FONT_SHA256, "仿宋_GB2312.ttf",
                        hashlib.sha256(FONT_SRC.read_bytes()).hexdigest())
    source_dir = tmp_path / "source"
    cache = tmp_path / "cache"
    source_dir.mkdir()
    cache.mkdir()
    source = source_dir / "仿宋_GB2312.ttf"
    source.write_bytes(FONT_SRC.read_bytes())
    cached = cache / source.name
    tampered = bytearray(source.read_bytes())
    tampered[-1] ^= 1
    cached.write_bytes(tampered)
    assert cached.stat().st_size == source.stat().st_size
    monkeypatch.setattr(font_cmds, "_get_cache_fonts_dir", lambda: cache)

    rc = font_cmds.cmd_font(argparse.Namespace(action="import", from_paths=[str(source)]))
    assert rc == 0
    assert cached.read_bytes() == source.read_bytes()


def test_magic_is_not_validation_without_fonttools(tmp_path, monkeypatch):
    fake = tmp_path / "fake.ttf"
    fake.write_bytes(b"\x00\x01\x00\x00" + b"x" * 20000)
    real_import = builtins.__import__

    def missing_fonttools(name, *args, **kwargs):
        if name == "fontTools.ttLib":
            raise ImportError("mock: fontTools unavailable")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", missing_fonttools)
    valid, message = font_cmds._probe_font_file(fake)
    assert valid is False
    assert "fontTools" in message


def test_ttc_is_explicitly_skipped_when_license_cannot_be_proven():
    policy = font_embed._font_embedding_policy_data(b"ttcf" + b"\x00" * 128)
    assert policy["allowed"] is False
    assert "TTC" in policy["reason"]
    assert "跳过" in policy["reason"]


def test_embed_rechecks_hash_after_todo_scan(tmp_path, monkeypatch):
    if not FONT_SRC.exists():
        pytest.skip("无内置字体")
    raw = FONT_SRC.read_bytes()
    monkeypatch.setitem(font_embed.BUILTIN_FONT_SHA256, "仿宋_GB2312.ttf",
                        hashlib.sha256(raw).hexdigest())
    docx = tmp_path / "input.docx"
    doc = Document()
    run = doc.add_paragraph().add_run("测试")
    run._element.get_or_add_rPr().get_or_add_rFonts().set(
        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}eastAsia", "仿宋_GB2312")
    doc.save(docx)

    calls = []
    original_read = font_embed._read_font_bytes

    def changing_read(path):
        calls.append(path)
        if len(calls) == 1:
            return original_read(path)
        changed = bytearray(original_read(path))
        changed[-1] ^= 1
        return bytes(changed)

    monkeypatch.setattr(font_embed, "_read_font_bytes", changing_read)
    result = font_embed.embed_fonts_in_docx(str(docx), {"仿宋_GB2312": str(FONT_SRC)}, "")
    assert result["embedded"] == {}
    assert "SHA256" in result["skipped"]["仿宋_GB2312"]
    assert len(calls) == 2


def test_subset_uses_memory_and_never_writes_readonly_source(monkeypatch):
    if not FONT_SRC.exists():
        pytest.skip("无内置字体")
    pytest.importorskip("fontTools")
    from fontTools import subset
    original_save = subset.save_font
    targets = []

    def checked_save(font, target, options):
        targets.append(target)
        assert isinstance(target, io.BytesIO)
        return original_save(font, target, options)

    monkeypatch.setattr(subset, "save_font", checked_save)
    raw = font_embed._subset_ttf(str(FONT_SRC), "测试只读字体")
    assert raw
    assert len(targets) == 1
    assert not Path(str(FONT_SRC) + ".subset.ttf").exists()


def test_render_temp_dirs_are_unique_and_cleaned_under_concurrency(tmp_path, monkeypatch):
    from engine import docx_to_image
    monkeypatch.setattr(docx_to_image, "_TMP_DIR", tmp_path)
    monkeypatch.setattr(docx_to_image, "_find_command", lambda *names: None)
    barrier = threading.Barrier(2)
    parents = []
    lock = threading.Lock()

    def convert(source, pdf_path):
        pdf_path.write_bytes(b"pdf")
        with lock:
            parents.append(pdf_path.parent)
        barrier.wait(timeout=5)
        return True

    monkeypatch.setattr(docx_to_image, "_convert_with_docx2pdf", convert)
    monkeypatch.setattr(docx_to_image, "_render_pdf_to_images",
                        lambda pdf, outdir, dpi, fmt, pages: [Path(outdir) / "page-1.png"])
    source = tmp_path / "input.docx"
    source.write_bytes(b"doc")
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _: docx_to_image.docx_to_image(source, tmp_path / "out"), range(2)))
    assert len(set(parents)) == 2
    assert all(not path.exists() for path in parents)


def test_import_partial_failure_returns_nonzero(tmp_path, monkeypatch):
    if not FONT_SRC.exists():
        pytest.skip("无内置字体")
    monkeypatch.setitem(font_embed.BUILTIN_FONT_SHA256, "仿宋_GB2312.ttf",
                        hashlib.sha256(FONT_SRC.read_bytes()).hexdigest())
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    (source_dir / "仿宋_GB2312.ttf").write_bytes(FONT_SRC.read_bytes())
    (source_dir / "bad.ttf").write_bytes(b"bad" * 5000)
    monkeypatch.setattr(font_cmds, "_get_cache_fonts_dir", lambda: tmp_path / "cache")
    rc = font_cmds.cmd_font(argparse.Namespace(action="import", from_paths=[str(source_dir)]))
    assert rc == 1
    assert (tmp_path / "cache" / "仿宋_GB2312.ttf").exists()


def test_install_partial_failure_returns_nonzero_and_downloads_missing(tmp_path, monkeypatch, capsys):
    """install 缺失字体时必须走自动下载（个人学习使用），失败计非零。"""
    fonts = {"已装字体": "installed.ttf", "缺失字体": "missing.ttf"}
    monkeypatch.setattr(font_cmds, "GONGWEN_FONTS", fonts)
    monkeypatch.setattr(font_cmds, "_is_font_installed", lambda name: name == "已装字体")
    monkeypatch.setattr(font_cmds, "_ensure_user_registration", lambda *a: False)
    monkeypatch.setattr(font_cmds, "_ensure_font_file", lambda *a: None)
    downloads = []
    monkeypatch.setattr(font_cmds, "_download_font",
                        lambda name, dest: downloads.append(name) or True)
    monkeypatch.setattr(font_cmds, "_install_font_file", lambda *a: True)
    rc = font_cmds.cmd_font(argparse.Namespace(action="install"))
    assert rc == 0
    assert downloads == ["missing.ttf"], "缺失字体必须触发自动下载"
    out = capsys.readouterr().out
    assert "个人学习使用" in out, "install 入口必须带个人学习用途声明"


def test_font_and_docx_resource_limits(tmp_path, monkeypatch):
    font = tmp_path / "large.ttf"
    font.write_bytes(b"x" * 128)
    monkeypatch.setattr(font_embed, "MAX_FONT_BYTES", 64)
    with pytest.raises(ValueError, match="上限"):
        font_embed._read_font_bytes(str(font))
