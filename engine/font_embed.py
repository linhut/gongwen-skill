# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""
engine.font_embed -- 把字体嵌入 .docx（可选，解决"换台机器版式就变"）。

为什么需要：公文用仿宋_GB2312 / 楷体_GB2312 / 方正小标宋，收文方没装这些字体时
Word 会静默回退成宋体，字号行距虽在、字形和字宽全变，版式就散了。
把**文档里实际用到的字符**子集化后嵌进文档，接收方即可原样显示。

实现依据 ECMA-376：
  - ``word/fontTable.xml`` 的 ``<w:font>`` 下挂 ``<w:embedRegular r:id w:fontKey>``
  - ``word/_rels/fontTable.xml.rels`` 指向 ``fonts/fontN.odttf``
  - ``word/settings.xml`` 置 ``<w:embedTrueTypeFonts/>``
  - ``[Content_Types].xml`` 注册 odttf 的 Default
  - ODTTF = 前 32 字节与 16 字节 GUID **逆序**循环异或（§17.8.1）

字体的 ``OS/2`` 表 ``fsType`` 位必须允许嵌入。可编辑 DOCX 只接受
``0x0000``（可安装嵌入）和 ``0x0008``（可编辑嵌入）；``0x0002``
（Restricted License）和许可不明的字体一律跳过并告警。``0x0100``
禁止子集化时保留完整字体，不通过改许可位或强行子集化绕过限制。
"""
from __future__ import annotations

import contextlib
import functools
import hashlib
import io
import logging
import os
import re
import tempfile
import uuid
import zipfile
from typing import Dict, List, Optional, Tuple

_logger = logging.getLogger(__name__)


def _quiet(func):
    """函数级静音：字体元数据/子集化全程都不想看到 fontTools 的告警。"""
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        with _quiet_fonttools():
            return func(*args, **kwargs)
    return wrapper


@contextlib.contextmanager
def _quiet_fonttools():
    """临时压掉 fontTools 的噪音日志。

    老旧中文字体的 head.created/modified 是 0 或极小值，fontTools 每读一次就打
    "timestamp seems very low" 警告；CLI 里刷屏会把真正的提示淹掉。
    """
    ft_logger = logging.getLogger("fontTools")
    old = ft_logger.level
    ft_logger.setLevel(logging.ERROR)
    try:
        yield
    finally:
        ft_logger.setLevel(old)


__all__ = [
    "FS_TYPE_NO_EMBED",
    "font_embedding_policy",
    "BUILTIN_FONT_FILES",
    "BUILTIN_FONT_SHA256",
    "verify_font_sha256",
    "probe_fs_type",
    "collect_used_fonts",
    "embed_fonts_in_docx",
    "embed_for_output",
    "embed_enabled_by_env",
    "font_search_dirs",
    "resolve_font_map",
]

NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

# OpenType OS/2 fsType：使用权限在低 4 位，0x0002 是 Restricted License。
# 0x0004 是 Preview & Print（要求只读打开），0x0008 才是 Editable embedding。
FS_TYPE_NO_EMBED = 0x0002
_FS_TYPE_PREVIEW_PRINT = 0x0004
_FS_TYPE_EDITABLE = 0x0008
_FS_TYPE_NO_SUBSET = 0x0100
_FS_TYPE_BITMAP_ONLY = 0x0200
MAX_FONT_BYTES = 64 * 1024 * 1024
MAX_DOCX_BYTES = 256 * 1024 * 1024
MAX_XML_PART_BYTES = 16 * 1024 * 1024
MAX_DOCX_PARTS = 4096
MAX_FONT_SCAN_FILES = 2048

_TEXT_PART_RE = re.compile(
    r"word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml$")
_RFONTS_RE = re.compile(r"<w:rFonts\b[^>]*/?>")
_ATTR_RE = re.compile(r'w:(ascii|eastAsia|hAnsi|cs)="([^"]+)"')


# ---------------------------------------------------------------------------
#  字体文件探测
# ---------------------------------------------------------------------------

def probe_fs_type(font_path: str) -> Optional[int]:
    """读取 TTF/OTF 的 OS/2.fsType。返回 None 表示读不到。"""
    try:
        data = _read_font_bytes(font_path)
        return _probe_fs_type_data(data)
    except (OSError, ValueError):
        return None


def _read_font_bytes(font_path: str) -> bytes:
    """限量读取字体，避免损坏文件或超大输入耗尽内存。"""
    size = os.path.getsize(font_path)
    if size <= 0 or size > MAX_FONT_BYTES:
        raise ValueError(f"字体大小无效或超过 {MAX_FONT_BYTES} 字节上限")
    with open(font_path, "rb") as fh:
        data = fh.read(MAX_FONT_BYTES + 1)
    if len(data) != size or len(data) > MAX_FONT_BYTES:
        raise ValueError("字体读取期间大小发生变化或超过资源上限")
    return data


def _probe_fs_type_data(data: bytes) -> Optional[int]:
    # 一个 TTC 可含许可不同的多个 face；未逐一确认前不能拿第一个 face 代替整体许可。
    if data[:4] == b"ttcf":
        return None
    try:
        from fontTools.ttLib import TTFont
        font = TTFont(io.BytesIO(data), lazy=False)
        try:
            os2 = font.get("OS/2")
            fs_type = getattr(os2, "fsType", None) if os2 is not None else None
            return int(fs_type) if fs_type is not None else None
        finally:
            font.close()
    except Exception:  # noqa: BLE001 - 无效/不完整字体均按许可不明处理
        return None


def font_embedding_policy(font_path: str) -> Dict[str, object]:
    """返回字体能否嵌入当前可编辑 DOCX，以及是否允许子集化。

    许可不明时保守拒绝。Preview & Print 字体要求接收方只读打开，当前流程
    不生成只读保护文档，因此不把它冒充成可编辑嵌入。旧字体同时设置多个
    权限位时也不猜测最宽松权限。
    """
    result: Dict[str, object] = {
        "allowed": False,
        "subset": False,
        "fs_type": None,
        "reason": "",
    }
    try:
        data = _read_font_bytes(font_path)
    except (OSError, ValueError) as exc:
        result["reason"] = f"字体读取失败或超过资源上限：{exc}"
        return result
    return _font_embedding_policy_data(data)


def _font_embedding_policy_data(data: bytes) -> Dict[str, object]:
    fs_type = _probe_fs_type_data(data)
    result: Dict[str, object] = {
        "allowed": False, "subset": False, "fs_type": fs_type, "reason": "",
    }
    if data[:4] == b"ttcf":
        result["reason"] = "TTC 含多个字体 face，无法逐一确认嵌入许可，已明确跳过"
        return result
    if fs_type is None:
        result["reason"] = "无法读取 OS/2 fsType，嵌入许可不明"
        return result

    permission = fs_type & 0x000F
    if permission == FS_TYPE_NO_EMBED:
        result["reason"] = "fsType=0x0002 为 Restricted License，未经许可禁止嵌入"
        return result
    if permission == _FS_TYPE_PREVIEW_PRINT:
        result["reason"] = "fsType=0x0004 仅允许预览打印嵌入，当前可编辑 DOCX 不加只读保护"
        return result
    if permission not in (0x0000, _FS_TYPE_EDITABLE):
        result["reason"] = "fsType=0x%04X 的使用权限位无效或许可不明" % fs_type
        return result
    if fs_type & _FS_TYPE_BITMAP_ONLY:
        result["reason"] = "fsType=0x0200 仅允许位图嵌入，当前仅支持轮廓字体"
        return result

    result["allowed"] = True
    if fs_type & _FS_TYPE_NO_SUBSET:
        result["reason"] = "fsType=0x0100 禁止子集化，按许可嵌入完整字体"
    else:
        result["subset"] = True
    return result


@_quiet
def _font_meta(font_path: str) -> Dict[str, str]:
    """从字体文件取 Word fontTable 需要的元数据（panose1/charset/family/pitch/sig）。

    取不到就退回一组对中文字体安全的默认值，不阻断嵌入。

    **charset 固定写 00，不要写 86。** 实测（Word 2016+）：把 ``<w:charset
    w:val="86"/>``（0x86=GB2312）写进嵌入字体的 ``<w:font>`` 后，Word 会认为
    「名为仿宋_GB2312 的 GB2312 字体本机没有」而直接放弃嵌入字体——中文回退宋体、
    数字回退 MingLiU-ExtB；改成 ``00`` 或干脆不写，嵌入字体才被真正采用
    （PDF 里可见 ``___WRD_EMBED_SUB_`` 子集）。charset 只是给 Word 做候选筛选
    用的提示，实际取字形靠字体自身 cmap，写 00 不影响显示。
    """
    meta = {
        "panose1": "02010609030101010101",
        "charset": "00",
        "family": "roman",
        "pitch": "variable",
        "sig": "",
    }
    try:
        return _font_meta_data(_read_font_bytes(font_path))
    except Exception:  # noqa: BLE001 - 元数据取不到不影响嵌入
        return meta


def _font_meta_data(data: bytes) -> Dict[str, str]:
    meta = {
        "panose1": "02010609030101010101", "charset": "00", "family": "roman",
        "pitch": "variable", "sig": "",
    }
    try:
        from fontTools.ttLib import TTFont
        f = TTFont(io.BytesIO(data), fontNumber=0, lazy=False)
        try:
            os2 = f.get("OS/2")
            if os2 is not None:
                panose = getattr(os2, "panose", None)
                if panose is not None and hasattr(panose, "panose"):
                    meta["panose1"] = "".join("%02X" % b for b in panose.panose)
                usb = [getattr(os2, "ulUnicodeRange%d" % i, 0) or 0 for i in (1, 2, 3, 4)]
                csb = [getattr(os2, "ulCodePageRange1", 0) or 0,
                       getattr(os2, "ulCodePageRange2", 0) or 0]
                meta["sig"] = ('<w:sig w:usb0="%08X" w:usb1="%08X" w:usb2="%08X" '
                               'w:usb3="%08X" w:csb0="%08X" w:csb1="%08X"/>'
                               % (usb[0], usb[1], usb[2], usb[3], csb[0], csb[1]))
            post = f.get("post")
            if post is not None and getattr(post, "isFixedPitch", 0):
                meta["pitch"] = "fixed"
            head = f.get("head")
            if head is not None:
                # macStyle bit0=粗体 —— 只影响 family 描述，这里保持 roman
                pass
        finally:
            f.close()
    except Exception:  # noqa: BLE001 - 元数据取不到不影响嵌入
        pass
    return meta


# ---------------------------------------------------------------------------
#  文档内容扫描
# ---------------------------------------------------------------------------

def collect_used_fonts(docx_path: str) -> Dict[str, List[str]]:
    """扫描文档用到的字体名 → 该字体需要子集化的字符。

    字符来源覆盖正文、页眉、页脚、脚注、尾注，避免漏字导致回退显示。

    返回里可能带一个空字符串键 ``""``：表示**没有显式 rFonts** 的部件
    （典型是走样式默认的页眉/页脚）用到的字符。这些字归属于"文档默认字体"，
    调用方会把它们补进每个已明确使用的字体子集里——宁可多带几个字形，
    也不能让版记/页码在收文方那边回退成宋体。
    """
    used: Dict[str, set] = {}
    orphan = set()
    if os.path.getsize(docx_path) > MAX_DOCX_BYTES:
        raise ValueError("DOCX 超过资源上限")
    with zipfile.ZipFile(docx_path) as z:
        infos = z.infolist()
        if len(infos) > MAX_DOCX_PARTS or sum(i.file_size for i in infos) > MAX_DOCX_BYTES:
            raise ValueError("DOCX 部件数量或解压大小超过资源上限")
        for info in infos:
            name = info.filename
            if not _TEXT_PART_RE.match(name):
                continue
            if info.file_size > MAX_XML_PART_BYTES:
                raise ValueError("DOCX 文本部件超过资源上限")
            xml = z.read(info).decode("utf-8", "ignore")
            chars = set()
            for m in re.finditer(r"<w:t(?:\s[^>]*)?>(.*?)</w:t>", xml, re.S):
                chars.update(_unescape(m.group(1)))
            if not chars:
                continue
            # 段落级默认字体（w:pPr/w:rPr/w:rFonts）也算使用
            hit = False
            for tag in _RFONTS_RE.findall(xml):
                for _, fname in _ATTR_RE.findall(tag):
                    if fname and not fname.startswith("+"):
                        used.setdefault(fname, set()).update(chars)
                        hit = True
            if not hit:
                orphan.update(chars)
    if orphan:
        used.setdefault("", set()).update(orphan)
    return {k: sorted(v) for k, v in used.items()}


def _unescape(text: str) -> str:
    return (text.replace("&lt;", "<").replace("&gt;", ">")
            .replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&"))


# ---------------------------------------------------------------------------
#  ODTTF
# ---------------------------------------------------------------------------

def _obfuscate(data: bytes, guid: str) -> bytes:
    """ECMA-376 §17.8.1：前 32 字节与 GUID 的 16 字节**逆序**循环异或。"""
    key = bytes.fromhex(guid.strip("{}").replace("-", ""))
    if len(key) != 16:
        raise ValueError("fontKey 必须是 16 字节 GUID")
    out = bytearray(data)
    for i in range(min(32, len(out))):
        out[i] ^= key[15 - (i % 16)]
    return bytes(out)


@_quiet
def _subset_ttf(font_path: str, chars: str) -> bytes:
    """按字符集子集化，返回 ttf 字节。

    **必须保留 name 表的全部语言版本**：中文字体的 family 名在
    ``platformID=3, langID=0x0804``（简体中文）记录里才是「仿宋_GB2312」，
    英文记录是 ``FangSong_GB2312``。fontTools 默认只留 0x0409（英文），
    于是 ``<w:font w:name="仿宋_GB2312">`` 与字体内部家族名对不上，
    Word 宁可回退系统字体也不用这个 odttf（实测回退成 MingLiU-ExtB）。
    """
    return _subset_ttf_data(_read_font_bytes(font_path), chars)


@_quiet
def _subset_ttf_data(data: bytes, chars: str) -> bytes:
    """在内存中子集化，不向只读系统字体目录写临时文件。"""
    from fontTools import subset
    opts = subset.Options()
    opts.set(layout_features="*", notdef_outline=True,
             recalc_bounds=True, hinting=True)
    # 保留全部 nameID 与全部语言（含中文 0x0804 与 Mac platform 1）
    opts.set(name_IDs=["*"], name_languages=["*"], name_legacy=True)
    font = subset.load_font(io.BytesIO(data), opts)
    try:
        sub = subset.Subsetter(options=opts)
        sub.populate(text=chars)
        sub.subset(font)
        output = io.BytesIO()
        subset.save_font(font, output, opts)
        raw = output.getvalue()
        if not raw or len(raw) > MAX_FONT_BYTES:
            raise ValueError("子集字体为空或超过资源上限")
        return raw
    finally:
        try:
            font.close()
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------------------
#  主流程
# ---------------------------------------------------------------------------

def _next_rid(rels_xml: str) -> str:
    used = set(re.findall(r'Id="(rId\d+)"', rels_xml))
    n = 1
    while f"rId{n}" in used:
        n += 1
    return f"rId{n}"


def _embed_true_type_flag(settings_xml: str) -> str:
    """在 settings.xml 里置 embedTrueTypeFonts + saveSubsetFonts。

    位置：``<w:zoom>`` 之后（与 Word 自己生成的位置一致），保证 schema 顺序。
    """
    if "embedTrueTypeFonts" in settings_xml:
        return settings_xml
    flags = "<w:embedTrueTypeFonts/><w:saveSubsetFonts/>"
    m = re.search(r"<w:zoom\b[^>]*/>", settings_xml)
    if m:
        return settings_xml[:m.end()] + flags + settings_xml[m.end():]
    m = re.search(r"(<w:settings\b[^>]*>)", settings_xml)
    if m:
        return settings_xml[:m.end()] + flags + settings_xml[m.end():]
    return settings_xml.replace("</w:settings>", flags + "</w:settings>")


def embed_fonts_in_docx(
    docx_path: str,
    font_map: Dict[str, str],
    fonts_dir: str,
    *,
    skip_fonts: Optional[List[str]] = None,
) -> Dict[str, object]:
    """把一个 docx 里用到的、且 ``font_map`` 覆盖的字体嵌入文档（原地重写）。

    Args:
        docx_path: 目标 .docx（会被原地改写）
        font_map: 字体名 → 字体文件名（如 ``{"仿宋_GB2312": "仿宋_GB2312.ttf"}``）
        fonts_dir: 字体文件所在目录
        skip_fonts: 额外跳过的字体名

    Returns:
        ``{"embedded": {字体名: 字节数}, "skipped": {字体名: 原因},
           "char_count": int, "size_delta": int}``
    """
    skip = set(skip_fonts or [])
    used = collect_used_fonts(docx_path)
    embedded: Dict[str, int] = {}
    skipped: Dict[str, str] = {}
    char_total = 0

    # 选出需要嵌入的字体
    todo: List[Tuple[str, str, str, bool]] = []  # (字体名, 字体路径, 字符集, 可子集化)
    notes: Dict[str, str] = {}
    for fname, chars in used.items():
        if not fname or fname in skip:
            continue
        ttf_name = font_map.get(fname)
        if not ttf_name:
            # 内置字体家族名查找不区分大小写，避免仅大小写不同绕过哈希校验。
            ttf_name = next((v for k, v in font_map.items() if k.casefold() == fname.casefold()), None)
        if not ttf_name:
            skipped[fname] = "未导入字体文件（系统常见字体，对方一般已装）"
            continue
        path = ttf_name if os.path.isabs(ttf_name) else os.path.join(fonts_dir, ttf_name)
        if not os.path.exists(path):
            skipped[fname] = "字体文件不存在：%s" % ttf_name
            continue
        try:
            raw_font = _read_font_bytes(path)
            hash_ok, hash_msg = _verify_font_data_sha256(raw_font, path)
            if not hash_ok:
                skipped[fname] = "嵌入前 SHA256 复核失败：" + hash_msg
                continue
        except (OSError, ValueError) as exc:
            skipped[fname] = f"字体读取失败或超过资源上限：{exc}"
            continue
        policy = _font_embedding_policy_data(raw_font)
        if not policy["allowed"]:
            skipped[fname] = str(policy["reason"])
            continue
        if not chars:
            skipped[fname] = "文档未使用该字体"
            continue
        can_subset = bool(policy["subset"])
        todo.append((fname, path, "".join(chars), can_subset))
        if policy["reason"]:
            notes[fname] = str(policy["reason"])
        char_total += len(chars)

    # 没有显式 rFonts 的部件（页眉/页脚走样式默认）用到的字符，
    # 补进每个已在用的字体子集——少嵌一个字，收文方那边就回退一个字。
    orphan_chars = "".join(used.get("", []))
    if orphan_chars and todo:
        todo = [(n, p, c + "".join(ch for ch in orphan_chars if ch not in c), s)
                for n, p, c, s in todo]

    if not todo:
        return {"embedded": embedded, "skipped": skipped, "notes": notes,
                "char_count": char_total, "size_delta": 0}

    before_size = os.path.getsize(docx_path)

    with zipfile.ZipFile(docx_path) as zin:
        infos = zin.infolist()
        if len(infos) > MAX_DOCX_PARTS or sum(i.file_size for i in infos) > MAX_DOCX_BYTES:
            raise ValueError("DOCX 部件数量或解压大小超过资源上限")
        names = {i.filename for i in infos}
        ft = zin.read("word/fontTable.xml").decode("utf-8") \
            if "word/fontTable.xml" in names else None
        ft_rels = zin.read("word/_rels/fontTable.xml.rels").decode("utf-8") \
            if "word/_rels/fontTable.xml.rels" in names else None
        doc_rels = zin.read("word/_rels/document.xml.rels").decode("utf-8")
        settings = zin.read("word/settings.xml").decode("utf-8") \
            if "word/settings.xml" in names else None
        ctypes = zin.read("[Content_Types].xml").decode("utf-8")
        others = {i.filename: zin.read(i.filename) for i in zin.infolist()}

        if ft is None:
            ft = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
                  '<w:fonts xmlns:w="%s" xmlns:r="%s"></w:fonts>' % (W_NS, NS_R))
        if ft_rels is None:
            ft_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
                       '<Relationships xmlns="%s"></Relationships>' % NS_PKG)

        new_parts: Dict[str, bytes] = {}
        idx = 0
        for fname, path, chars, can_subset in todo:
            try:
                # 嵌入边界再次读取并校验，不能信任缓存扫描时的旧结果。
                raw_font = _read_font_bytes(path)
                hash_ok, hash_msg = _verify_font_data_sha256(raw_font, path)
                if not hash_ok:
                    skipped[fname] = "嵌入时 SHA256 复核失败：" + hash_msg
                    continue
                raw = _subset_ttf_data(raw_font, chars) if can_subset else raw_font
            except Exception as exc:  # 单个字体失败不阻断其他字体
                skipped[fname] = "字体读取/子集化失败：%s" % exc
                notes.pop(fname, None)
                raw = None
            if not raw:
                if fname not in skipped:
                    skipped[fname] = "子集化失败" if can_subset else "完整字体为空或读取失败"
                continue
            idx += 1
            guid = "{%s}" % str(uuid.uuid4()).upper()
            odttf = _obfuscate(raw, guid)
            part = "word/fonts/font%d.odttf" % idx
            new_parts[part] = odttf
            embedded[fname] = len(odttf)

            # 关系条目也要幂等：同一个 odttf 已有关系就复用 Id，
            # 否则重复嵌入会堆出一串指向同一文件的孤儿关系。
            m_rel = re.search(
                r'<Relationship Id="(rId\d+)"[^>]*Target="fonts/font%d\.odttf"/>' % idx,
                ft_rels)
            if m_rel:
                rid = m_rel.group(1)
            else:
                rid = _next_rid(ft_rels)
                ft_rels = ft_rels.replace(
                    "</Relationships>",
                    '<Relationship Id="%s" Type="%s/font" Target="fonts/font%d.odttf"/>'
                    "</Relationships>" % (rid, NS_R, idx))

            meta = _font_meta_data(raw_font)
            node = ('<w:font w:name="{name}">'
                    '<w:panose1 w:val="{panose1}"/>'
                    '<w:charset w:val="{charset}"/>'
                    '<w:family w:val="{family}"/>'
                    '<w:pitch w:val="{pitch}"/>{sig}'
                    '<w:embedRegular r:id="{rid}" w:fontKey="{guid}"/>'
                    "</w:font>").format(
                        name=_xml_attr(fname), rid=rid, guid=guid,
                        panose1=meta["panose1"], charset=meta["charset"],
                        family=meta["family"], pitch=meta["pitch"], sig=meta["sig"])

            # 已有同名字体条目则替换它，否则追加——重复条目会让 Word 忽略嵌入
            existing = re.search(
                r'<w:font w:name="%s">.*?</w:font>' % re.escape(_xml_attr(fname)),
                ft, re.S)
            if existing:
                ft = ft[:existing.start()] + node + ft[existing.end():]
            else:
                ft = ft.replace("</w:fonts>", node + "</w:fonts>")

        if not embedded:
            return {"embedded": {}, "skipped": skipped, "notes": notes,
                    "char_count": char_total, "size_delta": 0}

        # document.xml.rels 指向 fontTable
        if "fontTable.xml" not in doc_rels:
            doc_rels = doc_rels.replace(
                "</Relationships>",
                '<Relationship Id="%s" Type="%s/fontTable" Target="fontTable.xml"/>'
                "</Relationships>" % (_next_rid(doc_rels), NS_R))

        # Default 与 Override 必须分开判断——原文档通常已有 fontTable 的
        # Override，若无条件再加一条会造成同名 PartName 重复声明，Word 直接
        # 报"文件可能已经损坏"。
        if 'Extension="odttf"' not in ctypes:
            ctypes = ctypes.replace(
                "</Types>",
                '<Default Extension="odttf" ContentType='
                '"application/vnd.openxmlformats-officedocument.obfuscatedFont"/>'
                "</Types>")
        if "/word/fontTable.xml" not in ctypes:
            ctypes = ctypes.replace(
                "</Types>",
                '<Override PartName="/word/fontTable.xml" ContentType='
                '"application/vnd.openxmlformats-officedocument.wordprocessingml.'
                'fontTable+xml"/></Types>')

        if settings:
            settings = _embed_true_type_flag(settings)
        else:
            settings = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
                        '<w:settings xmlns:w="%s"><w:embedTrueTypeFonts/>'
                        "<w:saveSubsetFonts/></w:settings>" % W_NS)

    tmp_dir = tempfile.TemporaryDirectory(
        prefix=".gongwen-embed-",
        dir=os.path.dirname(os.path.abspath(docx_path)) or None)
    try:
        tmp = os.path.join(tmp_dir.name, "output.docx")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            written = set()
            for name, data in others.items():
                if name == "word/fontTable.xml":
                    data = ft.encode("utf-8")
                elif name == "word/_rels/fontTable.xml.rels":
                    data = ft_rels.encode("utf-8")
                elif name == "word/_rels/document.xml.rels":
                    data = doc_rels.encode("utf-8")
                elif name == "word/settings.xml":
                    data = settings.encode("utf-8")
                elif name == "[Content_Types].xml":
                    data = ctypes.encode("utf-8")
            # 重复嵌入时 fontN.odttf 已存在——用新数据覆盖，不能写第二条同名条目
            # （ZIP 里同名条目会让 Word 判定文件损坏）
                if name in new_parts:
                    data = new_parts[name]
                zi = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
                zi.compress_type = zipfile.ZIP_DEFLATED
                zout.writestr(zi, data)
                written.add(name)
            for name, data in new_parts.items():
                if name in written:
                    continue
                zi = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
                zi.compress_type = zipfile.ZIP_DEFLATED
                zout.writestr(zi, data)
                written.add(name)
        # 补齐「原本没有」的部件
            for name, data in (
                ("word/fontTable.xml", ft.encode("utf-8")),
                ("word/_rels/fontTable.xml.rels", ft_rels.encode("utf-8")),
                ("word/settings.xml", settings.encode("utf-8")),
            ):
                if name not in others and name not in written:
                    zi = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
                    zi.compress_type = zipfile.ZIP_DEFLATED
                    zout.writestr(zi, data)

        os.replace(tmp, docx_path)
    finally:
        tmp_dir.cleanup()
    return {
        "embedded": embedded,
        "skipped": skipped,
        "notes": notes,
        "char_count": char_total,
        "size_delta": os.path.getsize(docx_path) - before_size,
    }


def _xml_attr(text: str) -> str:
    return (text.replace("&", "&amp;").replace('"', "&quot;")
            .replace("<", "&lt;").replace(">", "&gt;"))


# ---------------------------------------------------------------------------
#  字体来源解析（内置 / 本地导入 / 环境变量）
# ---------------------------------------------------------------------------

#: 公文三大标准字体 → 内置文件名（随仓库分发在 assets/fonts/，不进 pip/npm 包）
BUILTIN_FONT_FILES = {
    "方正小标宋简体": "方正小标宋简.TTF",
    "仿宋_GB2312": "仿宋_GB2312.ttf",
    "楷体_GB2312": "楷体_GB2312.TTF",
}

# 内置标准字体的 SHA256 已知值（audit H-2 / SEC 供应链校验）。
# 用途：font download / font import 拿到同名字体时与本地 assets/fonts 的字节比对，
# 不匹配即拒绝落盘，防上游仓库被替换或传输损坏。哈希来自 v2.23.1 发布时
# assets/fonts 实测值，且已与下载源逐字节核对一致（下载源自 v2.27 起收敛到
# 本项目 GitHub Release 附件 gongwen-fonts.zip，包内三字体与下表哈希一致）。
# 更新方法：替换 assets/fonts 里的字体后重跑 `python - <<PY` sha256sum 三行更新此表。
BUILTIN_FONT_SHA256 = {
    "仿宋_GB2312.ttf": "fef7cf991b458cabd184b73378918d9d15429010e1d6c804f08d394395c3c3b4",
    "方正小标宋简.TTF": "f6154b97ee71bad19efa7f78edc152cf515c1f943220fc6e98360005d53d1c62",
    "楷体_GB2312.TTF": "99092cbb0df301625f46509e85854db8685556551742097ab3fbbc2e2ca0778b",
}


def verify_font_sha256(path: str) -> "tuple[bool, str]":
    """校验字体文件是否与内置已知哈希一致。

    Returns:
        (是否通过, 说明)。文件不在已知表内时返回 (True, "非内置字体，跳过哈希校验")
        ——自定义字体走 font import 时不应被误拒，供应链防线只针对内置三件套。
    """
    try:
        data = _read_font_bytes(path)
    except (OSError, ValueError) as exc:
        return False, f"字体读取失败：{exc}"
    return _verify_font_data_sha256(data, path)


def _verify_font_data_sha256(data: bytes, path: str) -> "tuple[bool, str]":
    """对已读字节校验；内置文件名及临时后缀统一 casefold。"""
    name = os.path.basename(path)
    if name.casefold().endswith(".downloading"):
        name = name[: -len(".downloading")]
    expected = next((digest for filename, digest in BUILTIN_FONT_SHA256.items()
                     if filename.casefold() == name.casefold()), None)
    if expected is None:
        return True, "非内置字体，跳过哈希校验"
    actual = hashlib.sha256(data).hexdigest()
    if actual == expected:
        return True, "SHA256 一致"
    return False, f"SHA256 不匹配（期望 {expected[:16]}…，实际 {actual[:16]}…）"


def _system_font_dirs() -> List[str]:
    """返回本机已安装字体的目录（按平台）。

    个人使用场景下，用户电脑上通常已装仿宋/楷体等可嵌入字体（fsType 允许时），
    直接读取系统字体即可嵌入，**不必先下载**。宋体（simsun.ttc）等 fsType
    读不到的字体由 font_embedding_policy 的许可门自动跳过，不会误嵌。
    设 ``GONGWEN_EMBED_NO_SYSTEM_FONTS=1`` 可排除系统目录（只认项目内置与导入缓存）。
    """
    import sys as _sys
    dirs: List[str] = []
    if _sys.platform == "win32":
        localappdata = os.environ.get("LOCALAPPDATA", "")
        if localappdata:
            dirs.append(os.path.join(localappdata, "Microsoft", "Windows", "Fonts"))
        dirs.append(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
    elif _sys.platform == "darwin":
        home = os.path.expanduser("~")
        dirs.append(os.path.join(home, "Library", "Fonts"))
        dirs.append("/System/Library/Fonts")
    else:
        home = os.path.expanduser("~")
        dirs.append(os.path.join(home, ".local", "share", "fonts"))
        dirs.append("/usr/share/fonts")
        dirs.append("/usr/local/share/fonts")
    return [d for d in dirs if d and os.path.isdir(d)]


def font_search_dirs() -> List[str]:
    """按优先级返回字体搜索目录。

    1. ``GONGWEN_FONTS_DIR`` 环境变量（内网共享目录常用）
    2. 项目内 ``assets/fonts/``（git 克隆 / DSH 插件副本）
    3. 用户缓存目录 ``<APP_DATA_DIR>/fonts``（``font import`` 导入到这里）
    4. 本机系统字体目录（Windows/macOS/Linux，个人使用的主路径——
       用户电脑上已装的可嵌入字体直接可用，无需下载；
       ``GONGWEN_EMBED_NO_SYSTEM_FONTS=1`` 排除）
    """
    dirs: List[str] = []
    env = os.environ.get("GONGWEN_FONTS_DIR", "").strip()
    if env:
        dirs.append(env)
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    dirs.append(os.path.join(repo, "assets", "fonts"))
    try:
        from engine.config import APP_DATA_DIR  # type: ignore
        dirs.append(os.path.join(str(APP_DATA_DIR), "fonts"))
    except Exception:  # noqa: BLE001 - 配置模块不可用不影响解析
        dirs.append(os.path.join(os.path.expanduser("~"), ".gongwen-skill", "fonts"))
    no_system = os.environ.get("GONGWEN_EMBED_NO_SYSTEM_FONTS", "").strip().lower() in (
        "1", "true", "yes", "on")
    if not no_system:
        dirs.extend(_system_font_dirs())
    out: List[str] = []
    for d in dirs:
        if d and os.path.isdir(d) and d not in out:
            out.append(d)
    return out


@_quiet
def _font_family_names(font_path: str) -> List[str]:
    """读 name 表，返回该字体可能被文档引用的所有家族名。

    中文公文文档里的 ``w:rFonts`` 写的是**中文家族名**（``仿宋_GB2312``），
    而字体英文名是 ``FangSong_GB2312``，必须都收进来才能命中。
    """
    names: List[str] = []
    try:
        from fontTools.ttLib import TTFont
        f = TTFont(font_path, fontNumber=0, lazy=True)
        try:
            for rec in f["name"].names:
                if rec.nameID in (1, 4, 16) and rec.platformID == 3:
                    try:
                        val = rec.toUnicode().strip()
                    except Exception:  # noqa: BLE001
                        continue
                    if val and val not in names:
                        names.append(val)
        finally:
            f.close()
    except Exception:  # noqa: BLE001 - 读不到就退回文件名推断
        pass
    stem = os.path.splitext(os.path.basename(font_path))[0]
    if stem and stem not in names:
        names.append(stem)
    return names


def resolve_font_map() -> Dict[str, str]:
    """扫描所有字体目录，返回 ``{字体名: 字体文件绝对路径}``。

    同名冲突时**先扫到的目录优先**（环境变量 > 项目内置 > 用户缓存 > 系统目录）。
    系统字体目录文件多（Windows 可达数百个），做两级限速：
    只收顶层与一层子目录、跳过明确的系统核心字体（宋体/黑体等，fsType 多数
    不可嵌入或本就无需嵌入），控制整次扫描在秒级。
    """
    mapping: Dict[str, str] = {}
    scanned = 0
    for root in font_search_dirs():
        if scanned >= MAX_FONT_SCAN_FILES:
            break
        is_system = root.replace("/", "\\").lower().endswith(
            ("\\fonts", "fonts")) and "gongwen" not in root.lower() \
            and "assets" not in root.lower() and ".gongwen-skill" not in root.lower()
        for dirpath, _dirnames, filenames in os.walk(root):
            if is_system:
                # 系统目录只扫两层，避免遍历上百文件拖慢嵌入
                rel_depth = os.path.relpath(dirpath, root).count(os.sep)
                if rel_depth >= 2:
                    _dirnames[:] = []
                    continue
            for fn in filenames:
                if os.path.splitext(fn)[1].lower() not in (".ttf", ".otf", ".ttc"):
                    continue
                path = os.path.join(dirpath, fn)
                scanned += 1
                if scanned > MAX_FONT_SCAN_FILES:
                    break
                try:
                    if os.path.getsize(path) > MAX_FONT_BYTES:
                        continue
                except OSError:
                    continue
                for name in _font_family_names(path):
                    mapping.setdefault(name, path)
    # 兜底：读不到 name 表时按内置文件名登记
    for name, fn in BUILTIN_FONT_FILES.items():
        if name in mapping:
            continue
        for root in font_search_dirs():
            cand = os.path.join(root, fn)
            if os.path.exists(cand):
                mapping[name] = cand
                break
    return mapping


def embed_enabled_by_env() -> bool:
    """全局应急开关：``GONGWEN_EMBED_FONTS=off`` 时强制跳过字体嵌入。

    用于「嵌入导致任何异常（文档打不开/体积暴涨/字体版权争议）」时
    **不改代码、不降版本**就先把功能关掉；不设该变量时按命令行参数走。
    """
    val = os.environ.get("GONGWEN_EMBED_FONTS", "").strip().lower()
    return val not in ("0", "off", "false", "no", "disabled")


def embed_for_output(
    docx_path: str,
    *,
    enabled: bool = False,
    quiet: bool = False,
) -> Optional[Dict[str, object]]:
    """面向 CLI 的封装：``--embed-fonts`` 打开时把字体子集嵌进输出文档。

    未开启或依赖缺失时**静默跳过**（不改变主流程结果），
    开启但字体缺失时只告警不报错——版式退化属于"可接受降级"。
    ``GONGWEN_EMBED_FONTS=off`` 可全局关闭（应急回退用）。
    """
    if not enabled:
        return None
    from engine.diagnostics import add as _warn
    if not embed_enabled_by_env():
        if not quiet:
            print("  ⏭  字体嵌入已被 GONGWEN_EMBED_FONTS=off 关闭（应急开关）")
        _warn("font_embed_disabled", "字体嵌入已被 GONGWEN_EMBED_FONTS=off 关闭")
        return None
    if not os.path.exists(docx_path):
        return None
    try:
        import fontTools  # noqa: F401
    except ImportError:  # 明确的可选依赖缺失（审计 P1-B 收窄）
        if not quiet:
            print("  ⚠️ 未安装 fonttools，跳过字体嵌入"
                  "（pip install 'gongwen-skill[embed]'）")
        _warn("font_embed_no_dependency", "未安装 fonttools，跳过字体嵌入",
              hint="pip install 'gongwen-skill[embed]'")
        return None
    try:
        mapping = resolve_font_map()
        if not mapping:
            if not quiet:
                print("  ⚠️ 未找到可用字体文件，跳过字体嵌入"
                      "（运行 python -m gongwen font import --from <目录>）")
            _warn("font_embed_no_fonts", "未找到可用字体文件，跳过字体嵌入",
                  hint="python -m gongwen font import --from <目录>")
            return None
        res = embed_fonts_in_docx(docx_path, mapping, "")
    except Exception as e:  # noqa: BLE001 - 嵌入失败不毁掉成品（保底，已记入 diagnostics）
        if not quiet:
            print("  ⚠️ 字体嵌入失败（%s），已保留未嵌入版本" % str(e)[:120])
        _warn("font_embed_failed", "字体嵌入失败，已保留未嵌入版本",
              error=str(e)[:120])
        return None
    if not quiet:
        emb = res.get("embedded")
        if not isinstance(emb, dict):
            emb = {}
        skp = res.get("skipped")
        if not isinstance(skp, dict):
            skp = {}
        if emb:
            print("  🔤 字体已嵌入: " + "、".join(
                "%s(%.0fKB)" % (k, v / 1024) for k, v in emb.items()))
        if skp:
            print("  ⏭  未嵌入: " + "；".join("%s（%s）" % (k, v) for k, v in skp.items()))
        notes = res.get("notes")
        if isinstance(notes, dict):
            for _fname, _why in notes.items():
                print("  ℹ 字体嵌入说明：%s（%s）" % (_fname, _why))
    # skipped 无论 quiet 与否都进 diagnostics——--json 消费方必须能看到部分降级
    _skipped_raw = res.get("skipped")
    for _fname, _why in (_skipped_raw if isinstance(_skipped_raw, dict) else {}).items():
        _warn("font_embed_skipped", "字体未嵌入：%s" % _fname, reason=str(_why)[:80])
    return res
