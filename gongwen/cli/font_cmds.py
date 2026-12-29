#!/usr/bin/env python3

# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
#
# -*- coding: utf-8 -*-
"""
gongwen.cli.font_cmds -- font management commands.
Extracted from _legacy.py (tier-2 split).
"""
from __future__ import annotations
import logging
import os
import shutil
import sys
import tempfile
from pathlib import Path

_logger = logging.getLogger(__name__)

# 审计 H-2 中期项：字体下载源收敛到本项目 GitHub Release 附件（gongwen-fonts.zip），
# 不再依赖外部仓库 document-ai-assistant 的 master 分支——少一处可变供应链。
# 主源 = releases/latest（始终指向最新 Release）；备源 = 固定 tag（不可变锚点）。
# 完整性由 verify_font_sha256（BUILTIN_FONT_SHA256，v2.23.1 起）逐字节保证：
# latest 随发布更新不构成供应链风险，哈希不匹配的文件一律拒绝落盘。
FONT_RELEASE_ASSET = "gongwen-fonts.zip"
FONT_RELEASE_LATEST_URL = (
    "https://github.com/linhut/gongwen-skill/releases/latest/download/"
    + FONT_RELEASE_ASSET)
#: 固定 tag 锚点：latest 不可达时的兜底（v2.23.1 起每版都附带字体包）
FONT_RELEASE_TAG = "v2.26.1"
FONT_RELEASE_PINNED_URL = (
    "https://github.com/linhut/gongwen-skill/releases/download/"
    f"{FONT_RELEASE_TAG}/{FONT_RELEASE_ASSET}")
#: 兼容旧名（v2.23.x 时代为逐文件 URL 基址，现为 zip 附件直链，仅保留给外部引用）
FONTS_DOWNLOAD_BASE = FONT_RELEASE_LATEST_URL

# 单一真源在 engine.font_embed（生成时嵌入也要用同一份清单）
from engine.font_embed import BUILTIN_FONT_FILES as GONGWEN_FONTS  # noqa: E402
from engine.net import TIMEOUT_ENHANCED  # noqa: E402

#: 单次网络尝试的超时（秒）。内网无外网时不能卡 60 秒——3 个字体就是 3 分钟。
#: v2.26 起对齐 engine.net 分级表（TIMEOUT_ENHANCED = 15，含义不变）。
_DL_TIMEOUT = TIMEOUT_ENHANCED

#: 字体包大小上限（zip 压缩包约 6.6MB，留余量防异常超大响应）
MAX_FONT_ZIP_BYTES = 20 * 1024 * 1024


def _get_fonts_dir() -> Path:
    """定位项目内 assets/fonts/ 目录。

    注意：本文件位于 gongwen/cli/font_cmds.py，项目根在 parent.parent.parent。
    """
    return Path(__file__).resolve().parent.parent.parent / "assets" / "fonts"


def _get_cache_fonts_dir() -> Path:
    """用户级字体缓存目录（``font import`` 导入目标，无源码目录时也可用）。"""
    try:
        from engine.config import APP_DATA_DIR
        return Path(APP_DATA_DIR) / "fonts"
    except Exception:  # noqa: BLE001
        return Path.home() / ".gongwen-skill" / "fonts"


def _local_font_file(ttf_file: str) -> Path | None:
    """在所有搜索目录里找一个可用字体文件（项目内置 / 缓存 / 环境变量目录）。"""
    from engine.font_embed import font_search_dirs
    for root in font_search_dirs():
        cand = Path(root) / ttf_file
        if cand.exists() and cand.stat().st_size > 10000:
            from engine.font_embed import verify_font_sha256
            valid, _msg = verify_font_sha256(str(cand))
            if not valid:
                continue
            return cand
    return None


def _read_font_from_zip(zip_path: Path, ttf_file: str) -> bytes | None:
    """从已缓存的字体包里读出单个字体文件。损坏/缺失返回 None。"""
    import zipfile
    try:
        with zipfile.ZipFile(zip_path) as zf:
            names = zf.namelist()
            if ttf_file not in names:
                return None
            from engine.font_embed import MAX_FONT_BYTES
            info = zf.getinfo(ttf_file)
            if info.file_size > MAX_FONT_BYTES:
                return None
            return zf.read(info)
    except Exception:  # noqa: BLE001 - zip 损坏/不完整按未命中处理
        return None


def _download_release_zip(zip_path: Path) -> bool:
    """拉取 Release 字体包到缓存（latest → 固定 tag 两级 + DoH 兜底）。

    个人学习使用定位：本工具不设会员墙，字体包随 Release 附件提供，
    下载仅拉本项目自己的 Release 资产（不触碰第三方分发渠道），
    落盘前逐字节 SHA256 供应链校验（哈希不匹配一律拒绝）。
    """
    import urllib.request as _ur
    from engine.net import download_with_doh_fallback

    zip_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = zip_path.with_suffix(zip_path.suffix + ".part")
    # 路径 1：latest 直连
    try:
        with _ur.urlopen(FONT_RELEASE_LATEST_URL, timeout=_DL_TIMEOUT) as resp:
            tmp.write_bytes(resp.read(MAX_FONT_ZIP_BYTES + 1))
        if tmp.stat().st_size <= MAX_FONT_ZIP_BYTES:
            tmp.replace(zip_path)
            return True
        tmp.unlink(missing_ok=True)
        print("  ❌ 字体包超过大小上限，已拒绝")
        return False
    except OSError:
        pass
    # 路径 2：固定 tag 直连
    try:
        with _ur.urlopen(FONT_RELEASE_PINNED_URL, timeout=_DL_TIMEOUT) as resp:
            tmp.write_bytes(resp.read(MAX_FONT_ZIP_BYTES + 1))
        if tmp.stat().st_size <= MAX_FONT_ZIP_BYTES:
            tmp.replace(zip_path)
            return True
        tmp.unlink(missing_ok=True)
        print("  ❌ 字体包超过大小上限，已拒绝")
        return False
    except OSError:
        pass
    # 路径 3：GitHub 不可达时的安全 DNS 直连兜底
    try:
        data = download_with_doh_fallback(FONT_RELEASE_LATEST_URL,
                                          timeout=_DL_TIMEOUT,
                                          max_bytes=MAX_FONT_ZIP_BYTES)
        if data and len(data) <= MAX_FONT_ZIP_BYTES:
            tmp.write_bytes(data)
            tmp.replace(zip_path)
            return True
    except OSError as e:
        print(f"  ⚠️ 字体包下载失败（latest/固定 tag/DoH 兜底均不可达）：{e}")
    tmp.unlink(missing_ok=True)
    return False


def _download_font(ttf_file: str, dest: Path) -> bool:
    """从本项目 Release 字体包提取单个字体到 dest，返回是否成功。

    流程：缓存字体包（有则复用，无则 latest → 固定 tag → DoH 兜底拉取）
    → 解包取字体 → 大小校验 → SHA256 供应链校验（BUILTIN_FONT_SHA256）
    → 原子落盘。个人学习使用定位；字体版权与再分发授权由使用方自行确认。
    """
    zip_path = _get_cache_fonts_dir() / FONT_RELEASE_ASSET
    data = _read_font_from_zip(zip_path, ttf_file)
    if data is None:
        if not _download_release_zip(zip_path):
            return False
        data = _read_font_from_zip(zip_path, ttf_file)
        if data is None:
            print(f"  ❌ 字体包中未包含 {ttf_file}")
            return False
    # SEC-V168-03 修复：完整性校验——字体文件应 >1MB
    if len(data) < 1_000_000:
        print(f"  ❌ 下载文件过小 ({len(data)} bytes)，可能不完整")
        return False
    # 审计 H-2：供应链校验——内置字体与已知 SHA256 比对，不匹配拒绝落盘
    from engine.font_embed import verify_font_sha256
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".gongwen-font-", dir=dest.parent) as td:
        tmp = Path(td) / dest.name
        tmp.write_bytes(data)
        ok_hash, msg = verify_font_sha256(str(tmp))
        if not ok_hash:
            print(f"  ❌ 供应链校验失败：{ttf_file} {msg}")
            return False
        tmp.replace(dest)
    ok_hash, msg = verify_font_sha256(str(dest))
    if not ok_hash:
        print(f"  ❌ 落盘后供应链复核失败：{msg}")
        return False
    print(f"  📦 已提取: {dest} ({len(data) / 1024:.0f}KB)")
    return True


def _ensure_font_file(ttf_file: str, fonts_dir: Path) -> Path | None:
    """仅使用项目内、缓存或本机已有字体，不自动下载授权不明字体。"""
    local = _local_font_file(ttf_file)
    if local is not None:
        return local
    if ttf_file and (fonts_dir / ttf_file).exists():
        from engine.font_embed import verify_font_sha256
        valid, _msg = verify_font_sha256(str(fonts_dir / ttf_file))
        if valid:
            return fonts_dir / ttf_file
    cached = _get_cache_fonts_dir() / ttf_file
    if cached.exists() and cached.stat().st_size > 10000:
        from engine.font_embed import verify_font_sha256
        valid, _msg = verify_font_sha256(str(cached))
        if valid:
            return cached
    return None


def _get_windows_fonts_dir() -> Path:
    """Windows 用户字体目录。"""
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Microsoft" / "Windows" / "Fonts"


def _is_font_installed(font_name: str) -> bool:
    """检查字体是否已安装（Windows 注册表检查，其他平台检查字体目录）。"""
    # sys.platform 而非 platform.system()：pyright 能对前者做静态 narrowing，
    # 非 Windows 平台下整个 winreg 分支不可达（Linux typeshed 的 winreg stub 为空）
    if sys.platform == "win32":
        try:
            import winreg
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    key = winreg.OpenKey(hive,
                                         r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts")
                except OSError:
                    continue
                for i in range(512):
                    try:
                        name, _val, _typ = winreg.EnumValue(key, i)
                        if font_name in name:
                            winreg.CloseKey(key)
                            return True
                    except OSError:
                        break
                winreg.CloseKey(key)
        except Exception as e:
            _logger.debug("查询系统字体注册表失败: %s", e)
        return False
    else:
        # Linux/macOS: 检查常见字体目录
        font_dirs = [
            Path.home() / ".fonts",
            Path.home() / ".local" / "share" / "fonts",
            Path("/usr/share/fonts"),
            Path("/usr/local/share/fonts"),
        ]
        for d in font_dirs:
            if d.exists():
                for f in d.rglob("*.ttf"):
                    if font_name.replace(" ", "").lower() in f.stem.replace(" ", "").lower():
                        return True
                for f in d.rglob("*.TTF"):
                    if font_name.replace(" ", "").lower() in f.stem.replace(" ", "").lower():
                        return True
        return False


def _family_has_bold(font_name: str) -> bool | None:
    """判断字族是否装了真正的粗体面（True=有 / False=只有常规字重 / None=无法判定）。

    实战教训（2026-12-28）：本机仿宋_GB2312、黑体、SimSun 都只有 Regular 一个字重，
    Word 走「合成加粗」把笔画机械加宽，18pt 整段加粗即粘连发糊。
    ``font check`` 只查「装没装」不够——装了但没有粗体面同样影响加粗决策。

    Windows 用注册表枚举字体条目（条目名形如 ``仿宋_GB2312 (TrueType)``），
    同族且名字带 Bold 即认为有真粗体；注册表读不到任何同族条目返回 None。
    """
    if sys.platform != "win32":
        return None
    try:
        import winreg
        prefix = font_name.replace(" ", "").lower()
        same_family = False
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                key = winreg.OpenKey(
                    hive, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts")
            except OSError:
                continue
            try:
                for i in range(1024):
                    try:
                        name, _val, _typ = winreg.EnumValue(key, i)
                    except OSError:
                        break
                    normalized = name.replace(" ", "").lower()
                    if not normalized.startswith(prefix):
                        continue
                    same_family = True
                    if "bold" in normalized:
                        return True
            finally:
                winreg.CloseKey(key)
        return False if same_family else None
    except Exception as e:  # noqa: BLE001 - 诊断类函数：查不到就如实说无法判定
        _logger.debug("枚举字体字重失败: %s", e)
        return None


def _weight_label(font_name: str) -> str:
    """``font check``/``list`` 里的字重列文案。"""
    has_bold = _family_has_bold(font_name)
    if has_bold is True:
        return "字重: 有粗体"
    if has_bold is False:
        return "字重: 仅常规(合成加粗)"
    return "字重: 无法判定"


def _font_reg_legacy() -> bool:
    """应急开关：``GONGWEN_FONT_REG_LEGACY=1`` 时退回旧的相对文件名写法。

    旧写法在绝大多数机器上无效（Word 看不到字体），只在少数环境下
    （注册表项必须相对字体目录解析的老系统/精简系统）才是唯一可行方式。
    """
    return os.environ.get("GONGWEN_FONT_REG_LEGACY", "").strip().lower() in (
        "1", "true", "yes", "on")


def _register_user_font(font_name: str, font_file: Path) -> bool:
    """把用户字体写进 HKCU 注册表。

    **必须写绝对路径**：写成相对文件名（``仿宋_GB2312.ttf``）虽然注册表里有条目，
    但 Windows/Word 不会把它加入字体枚举——实测 Word 的 ``FontNames`` 里
    根本看不到该字体，公文照旧回退宋体（版式全散）。写全路径才生效。
    ``GONGWEN_FONT_REG_LEGACY=1`` 可退回旧写法（应急）。
    """
    if sys.platform != "win32":
        return False
    import winreg
    value = font_file.name if _font_reg_legacy() else str(font_file)
    try:
        key = winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                               r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts")
        try:
            winreg.SetValueEx(key, f"{font_name} (TrueType)", 0,
                              winreg.REG_SZ, value)
        finally:
            winreg.CloseKey(key)
        return True
    except Exception as e:  # noqa: BLE001 - 注册失败不影响文件已复制
        _logger.warning("注册字体 %s 到注册表失败: %s", font_name, e)
        return False


def _ensure_user_registration(font_name: str, ttf_file: str) -> bool:
    """修正「注册表里有条目但 Word 看不到」的陈旧注册。返回是否真的修了。

    历史 bug：旧版 install 把注册表值写成相对文件名，文件在用户字体目录里、
    注册表也有条目，但 Word 的 FontNames 里看不到 → 公文回退宋体。
    这里只在**用户字体目录里确实有该文件**时才改写，避免指到不存在的路径。
    """
    if sys.platform != "win32" or _font_reg_legacy():
        return False
    dest = _get_windows_fonts_dir() / ttf_file
    if not dest.exists():
        return False
    want = str(dest.resolve())
    try:
        import winreg
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                 r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts")
        except OSError:
            return _register_user_font(font_name, dest.resolve())
        try:
            try:
                cur, _typ = winreg.QueryValueEx(key, f"{font_name} (TrueType)")
            except OSError:
                cur = None
        finally:
            winreg.CloseKey(key)
    except Exception as e:  # noqa: BLE001
        _logger.debug("读取字体注册表失败: %s", e)
        return False
    if cur is not None and str(cur).lower() == want.lower():
        return False
    return _register_user_font(font_name, dest.resolve())


def _install_font_file(font_path: Path, font_name: str) -> bool:
    """安装单个字体文件到系统。返回是否成功。"""
    import platform

    if not font_path.exists():
        print(f"  ❌ 字体文件不存在: {font_path}")
        return False
    from engine.font_embed import verify_font_sha256
    valid, hash_msg = verify_font_sha256(str(font_path))
    if not valid:
        print(f"  ❌ 安装前 SHA256 校验失败：{hash_msg}")
        return False

    system = platform.system()

    if system == "Windows":
        # Windows: 复制到用户字体目录（不需要管理员权限）
        fonts_dir = _get_windows_fonts_dir()
        fonts_dir.mkdir(parents=True, exist_ok=True)
        dest = fonts_dir / font_path.name

        if dest.exists() and _font_files_equal(font_path, dest):
            _register_user_font(font_name, dest.resolve())
            print(f"  ⏭️  {font_name}: 已存在（跳过）")
            return True

        if not _copy_verified_font(font_path, dest):
            return False
        _register_user_font(font_name, dest.resolve())

        print(f"  ✅ {font_name}: 已安装 → {dest}")
        return True

    elif system == "Darwin":
        # macOS: 复制到 ~/Library/Fonts/
        fonts_dir = Path.home() / "Library" / "Fonts"
        fonts_dir.mkdir(parents=True, exist_ok=True)
        dest = fonts_dir / font_path.name
        if dest.exists() and _font_files_equal(font_path, dest):
            print(f"  ⏭️  {font_name}: 已存在（跳过）")
            return True
        if not _copy_verified_font(font_path, dest):
            return False
        print(f"  ✅ {font_name}: 已安装 → {dest}")
        return True

    else:
        # Linux: 复制到 ~/.local/share/fonts/
        fonts_dir = Path.home() / ".local" / "share" / "fonts"
        fonts_dir.mkdir(parents=True, exist_ok=True)
        dest = fonts_dir / font_path.name
        if dest.exists() and _font_files_equal(font_path, dest):
            print(f"  ⏭️  {font_name}: 已存在（跳过）")
            return True
        if not _copy_verified_font(font_path, dest):
            return False
        # 刷新字体缓存
        try:
            import subprocess
            subprocess.run(["fc-cache", "-f", str(fonts_dir)],
                           capture_output=True, timeout=30)
        except Exception as e:
            _logger.debug("刷新 fc-cache 失败（字体已复制，重启应用后生效）: %s", e)
        print(f"  ✅ {font_name}: 已安装 → {dest}")
        return True


def _font_files_equal(source: Path, dest: Path) -> bool:
    """以内容而非大小判断缓存/安装目标是否一致，并复核内置字体哈希。"""
    import hashlib
    from engine.font_embed import MAX_FONT_BYTES, verify_font_sha256
    try:
        if source.stat().st_size != dest.stat().st_size or source.stat().st_size > MAX_FONT_BYTES:
            return False
        valid, _msg = verify_font_sha256(str(dest))
        if not valid:
            return False
        src_hash = hashlib.sha256(source.read_bytes()).digest()
        dest_hash = hashlib.sha256(dest.read_bytes()).digest()
        return src_hash == dest_hash
    except OSError:
        return False


def _copy_verified_font(source: Path, dest: Path) -> bool:
    """在目标文件系统内安全临时目录复制，落盘前后均复核 SHA256。"""
    from engine.font_embed import verify_font_sha256
    try:
        with tempfile.TemporaryDirectory(prefix=".gongwen-install-", dir=dest.parent) as td:
            tmp = Path(td) / source.name
            shutil.copy2(source, tmp)
            valid, msg = verify_font_sha256(str(tmp))
            if not valid:
                print(f"  ❌ 安装临时文件校验失败：{msg}")
                return False
            tmp.replace(dest)
        valid, msg = verify_font_sha256(str(dest))
        if not valid:
            print(f"  ❌ 安装后 SHA256 复核失败：{msg}")
            return False
        return True
    except OSError as exc:
        print(f"  ❌ 字体复制失败：{exc}")
        return False


# ---------------------------------------------------------------------------
#  font import：从本地目录/文件导入字体（内网无外网时的正路）
# ---------------------------------------------------------------------------

#: sfnt 头部的合法魔数（TrueType / OpenType-CFF / TrueType 集合）
_SFNT_MAGIC = {b"\x00\x01\x00\x00", b"OTTO", b"true", b"ttcf"}


def _probe_font_file(path: Path) -> tuple[bool, str]:
    """判断文件是不是真字体，返回 (ok, 家族名或原因)。"""
    try:
        from engine.font_embed import MAX_FONT_BYTES
        if path.stat().st_size > MAX_FONT_BYTES:
            return False, "字体超过资源上限"
        with open(path, "rb") as fh:
            head = fh.read(4)
    except OSError as e:
        return False, f"读取失败：{e}"
    if head not in _SFNT_MAGIC:
        return False, "不是有效的 TrueType/OpenType 字体（文件头不匹配）"
    try:
        from fontTools.ttLib import TTFont
    except ImportError:
        return False, "缺少 fontTools，不能仅凭文件魔数验证字体；请安装 fonttools"
    try:
        f = TTFont(str(path), fontNumber=0, lazy=False)
        try:
            fam = ""
            for rec in f["name"].names:
                if rec.nameID == 1 and rec.platformID == 3:
                    try:
                        val = rec.toUnicode().strip()
                    except Exception:  # noqa: BLE001
                        continue
                    # 优先中文名（公文文档里引用的就是中文名）
                    if rec.langID == 0x0804:
                        fam = val
                        break
                    fam = fam or val
        finally:
            f.close()
        return True, fam or path.stem
    except Exception as exc:  # noqa: BLE001 - 魔数只是初筛，解析失败必须拒绝
        return False, f"字体结构验证失败：{exc}"


def _collect_import_files(sources: list[str]) -> list[Path]:
    """把用户给的目录/文件展开成字体文件列表。"""
    files: list[Path] = []
    from engine.font_embed import MAX_FONT_SCAN_FILES
    for raw in sources:
        p = Path(raw).expanduser()
        if p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and f.suffix.lower() in (".ttf", ".otf", ".ttc"):
                    if len(files) < MAX_FONT_SCAN_FILES:
                        files.append(f)
        elif p.is_file():
            files.append(p)
        else:
            print(f"  ⚠️ 路径不存在，已跳过：{raw}")
    return files


def _cmd_font_import(args) -> int:
    """把本机/内网共享目录里的字体导入到用户字体缓存目录。"""
    sources = getattr(args, "from_paths", None) or []
    if not sources:
        print("❌ 请指定来源：python -m gongwen font import --from <目录或字体文件> [...]")
        print("   例：python -m gongwen font import --from D:\\\\内网共享\\\\字体")
        print("       python -m gongwen font import --from ./仿宋_GB2312.ttf")
        return 1

    files = _collect_import_files(sources)
    if not files:
        print("❌ 未在指定路径下找到 .ttf/.otf/.ttc 字体文件")
        return 1

    cache_dir = _get_cache_fonts_dir()
    cache_dir.mkdir(parents=True, exist_ok=True)
    print(f"📥 导入字体 → {cache_dir}")
    print(f"{'─' * 60}")

    ok = skipped = failed = 0
    for src in files:
        from engine.font_embed import MAX_FONT_BYTES
        if src.stat().st_size < 10000 or src.stat().st_size > MAX_FONT_BYTES:
            print(f"  ❌ {src.name}: 文件过小（{src.stat().st_size} 字节），疑似损坏")
            failed += 1
            continue
        valid, info = _probe_font_file(src)
        if not valid:
            print(f"  ❌ {src.name}: {info}")
            failed += 1
            continue
        # 审计 H-2：同名字体与内置已知哈希比对，防内网共享目录里的同名仿冒文件
        from engine.font_embed import verify_font_sha256
        ok_hash, hash_msg = verify_font_sha256(str(src))
        if not ok_hash:
            print(f"  ❌ {src.name}: 供应链校验失败（{hash_msg}）")
            print("     该文件与官方内置字体字节不一致，可能是仿冒或损坏版本，已拒绝导入")
            failed += 1
            continue
        dest = cache_dir / src.name
        if dest.exists() and _font_files_equal(src, dest):
            print(f"  ⏭  {info}: 已导入（跳过）")
            skipped += 1
            continue
        if not _copy_verified_font(src, dest):
            failed += 1
            continue
        ok_hash, hash_msg = verify_font_sha256(str(dest))
        if not ok_hash:
            print(f"  ❌ {src.name}: 导入后 SHA256 复核失败（{hash_msg}）")
            failed += 1
            continue
        print(f"  ✅ {info}  ← {src.name} ({src.stat().st_size / 1024:.0f}KB)"
              if not src.name.startswith(("仿宋_GB2312", "楷体_GB2312", "方正小标宋简"))
              else f"  ✅ {info}（SHA256 已校验）  ← {src.name} ({src.stat().st_size / 1024:.0f}KB)")
        ok += 1

    print(f"{'─' * 60}")
    print(f"导入完成：新增 {ok} / 已存在 {skipped} / 失败 {failed}")
    if ok:
        print("提示：现在可用 `python -m gongwen md2docx ... --embed-fonts` 把字体嵌进文档")
        print("     需要本机 Word 直接排版时，再执行 `python -m gongwen font install`")
    return 1 if failed or not (ok or skipped) else 0


def cmd_font(args):
    """公文标准字体管理：安装/检查/列出/导入项目内置字体。"""
    action = getattr(args, "action", "list")
    fonts_dir = _get_fonts_dir()

    if action == "import":
        return _cmd_font_import(args)

    if action == "list":
        print("📋 公文标准字体清单（个人学习使用）：")
        print(f"{'─' * 60}")
        for font_name, ttf_file in GONGWEN_FONTS.items():
            local = _local_font_file(ttf_file)
            has_file = f"📦 本地 {local.parent.name}" if local else "📥 可从 Release 下载"
            installed = _is_font_installed(font_name)
            status = "✅ 已安装" if installed else "❌ 未安装"
            print(f"  {font_name:<16} {has_file}  {status}  {_weight_label(font_name)}")
        print(f"{'─' * 60}")
        print("提示：运行 `python -m gongwen font install` 自动下载并安装缺失字体")
        print("     字体版权与再分发授权由使用方自行确认（个人学习用途请自行评估）")
        return

    if action == "check":
        print("🔍 字体安装状态检查：")
        print(f"{'─' * 60}")
        all_ok = True
        for font_name, ttf_file in GONGWEN_FONTS.items():
            installed = _is_font_installed(font_name)
            local = _local_font_file(ttf_file)
            if not installed:
                all_ok = False
            status = "✅" if installed else "❌"
            source = f"（{local}）" if local else "（font install 将自动下载）"
            print(f"  {status} {font_name:<16} {_weight_label(font_name)}  {source}")
        print(f"{'─' * 60}")
        print("说明：字族无粗体面时 Word 走合成加粗（笔画机械加宽），")
        print("     大字号整段加粗会粘连发糊——请只对领句/短标题加粗，讲话稿正文不加粗。")
        if all_ok:
            print("✅ 所有公文标准字体已安装")
        else:
            print("❌ 部分字体未安装，运行 `python -m gongwen font install` 自动下载并安装")
            print("   内网无外网时先 `font import --from <字体目录>`，再 `font install`")
        return 0 if all_ok else 1

    if action == "install":
        print("📥 安装公文标准字体（个人学习使用）...")
        print("   字体随本项目 Release 附件提供，落盘前逐字节 SHA256 校验；")
        print("   字体版权与再分发授权由使用方自行确认。")
        print(f"{'─' * 60}")

        installed_count = 0
        skipped_count = 0
        repaired = 0
        failed_count = 0
        for font_name, ttf_file in GONGWEN_FONTS.items():
            # 已装就跳过——不下载、不复制、不碰注册表（省时间也免踩权限坑）
            if _is_font_installed(font_name):
                if _ensure_user_registration(font_name, ttf_file):
                    print(f"  🔧 {font_name}: 注册表指向无效（旧版写成相对路径），已改为绝对路径")
                    repaired += 1
                else:
                    print(f"  ⏭  {font_name}: 系统中已安装（跳过）")
                skipped_count += 1
                installed_count += 1
                continue
            # 本地已有（项目槽位/导入缓存/环境变量目录）直接用；
            # 缺失才走 Release 下载——落盘用户缓存目录，不写仓库/site-packages
            ttf_path = _ensure_font_file(ttf_file, fonts_dir)
            if ttf_path is None:
                cache_dir = _get_cache_fonts_dir()
                if not _download_font(ttf_file, cache_dir / ttf_file):
                    print(f"  ❌ {font_name}: 下载失败（网络不可达或校验未通过）")
                    print("     内网环境可先 `font import --from <字体目录>` 导入本地字体")
                    failed_count += 1
                    continue
                ttf_path = cache_dir / ttf_file
            if _install_font_file(ttf_path, font_name):
                installed_count += 1
            else:
                failed_count += 1

        print(f"{'─' * 60}")
        print(f"✅ 安装完成: {installed_count}/{len(GONGWEN_FONTS)} 个字体"
              + (f"（其中 {skipped_count} 个原本已装）" if skipped_count else ""))
        if repaired:
            print(f"🔧 修正了 {repaired} 个字体注册（旧版写相对路径，Word 看不到）")
        if installed_count > skipped_count or repaired:
            print("⚠️  字体变更需要重启 Word/WPS 才能生效")
        return 1 if failed_count or installed_count != len(GONGWEN_FONTS) else 0

    print(f"未知的 font action: {action}")
    return 1
