# -*- coding: utf-8 -*-
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""发布产物硬校验：版本/tag、wheel/sdist/npm 内容和隔离安装冒烟。

本脚本只读取仓库与构建产物；冒烟安装在临时 venv 中执行，不触发发布。
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tarfile
import tempfile
import venv
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
SEMVER = re.compile(r"\d+\.\d+\.\d+")


def _match_version(path: Path, pattern: str) -> str:
    match = re.search(pattern, path.read_text(encoding="utf-8"), re.MULTILINE)
    if not match or not SEMVER.fullmatch(match.group(1)):
        raise RuntimeError(f"无法读取合法版本号：{path.relative_to(ROOT)}")
    return match.group(1)


def release_version(tag: str = "") -> str:
    versions = {
        "pyproject.toml": _match_version(ROOT / "pyproject.toml", r'^version\s*=\s*"([^"]+)"'),
        "package.json": json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"],
        ".claude-plugin/plugin.json": json.loads(
            (ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))["version"],
        ".claude-plugin/marketplace.json": json.loads(
            (ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))["plugins"][0]["version"],
        "gongwen/__init__.py": _match_version(ROOT / "gongwen" / "__init__.py", r'^__version__\s*=\s*"([^"]+)"'),
        "gongwen/_legacy.py": _match_version(ROOT / "gongwen" / "_legacy.py", r'^__version__\s*=\s*"([^"]+)"'),
    }
    if len(set(versions.values())) != 1:
        raise RuntimeError(f"版本字段不一致：{versions}")
    version = versions["pyproject.toml"]
    if not SEMVER.fullmatch(version):
        raise RuntimeError(f"package.json 版本不是 X.Y.Z：{version}")
    if tag and tag != f"v{version}":
        raise RuntimeError(f"tag {tag} 与包版本 v{version} 不一致")
    print(f"版本校验通过：{version}" + (f"，tag={tag}" if tag else ""))
    return version


def _safe_members(names: list[str], kind: str) -> None:
    for name in names:
        path = PurePosixPath(name)
        lowered = name.lower()
        if path.is_absolute() or ".." in path.parts:
            raise RuntimeError(f"{kind} 含不安全路径：{name}")
        forbidden = {".dsh", ".workbuddy", ".research", ".market-pr", ".git", ".github",
                     ".temp", ".dist", "node_modules", "build", "dist"}
        if forbidden.intersection(path.parts):
            raise RuntimeError(f"{kind} 混入本机工作目录或构建缓存：{name}")
        if lowered.endswith((".ttf", ".otf", ".ttc")) or "/tests/" in f"/{lowered}":
            raise RuntimeError(f"{kind} 混入字体或测试：{name}")
        if "__pycache__" in path.parts:
            raise RuntimeError(f"{kind} 混入缓存：{name}")


def _required(names: set[str], prefixes: tuple[str, ...], kind: str) -> None:
    missing = [prefix for prefix in prefixes if not any(name.startswith(prefix) for name in names)]
    if missing:
        raise RuntimeError(f"{kind} 缺必需内容：{missing}")


def verify_python_artifacts(dist_dir: Path, version: str) -> Path:
    wheels = list(dist_dir.glob("*.whl"))
    sdists = list(dist_dir.glob("*.tar.gz"))
    wheel = dist_dir / f"gongwen_skill-{version}-py3-none-any.whl"
    sdist = dist_dir / f"gongwen_skill-{version}.tar.gz"
    if len(wheels) != 1 or len(sdists) != 1 or not wheel.is_file() or not sdist.is_file():
        raise RuntimeError(f"dist 必须且只能包含目标 wheel/sdist：{wheels + sdists}")

    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
        _safe_members(sorted(names), "wheel")
        _required(names, (
            "gongwen/__init__.py", "gongwen/__main__.py", "engine/core/document/",
            "rules/official/", "prompts/", "etc/", f"gongwen_skill-{version}.dist-info/METADATA",
        ), "wheel")
        if any(info.is_dir() is False and info.external_attr >> 16 & 0o120000 == 0o120000
               for info in archive.infolist()):
            raise RuntimeError("wheel 不得包含符号链接")

    with tarfile.open(sdist, "r:gz") as archive:
        members = archive.getmembers()
        names = {member.name for member in members}
        _safe_members(sorted(names), "sdist")
        root = f"gongwen_skill-{version}"
        _required(names, tuple(f"{root}/{name}" for name in (
            "PKG-INFO", "pyproject.toml", "MANIFEST.in", "SKILL.md", "LICENSE",
            "gongwen/__init__.py", "engine/core/document/", "rules/official/",
            "prompts/", "etc/", "assets/templates/",
        )), "sdist")
        if any(member.issym() or member.islnk() for member in members):
            raise RuntimeError("sdist 不得包含链接")
    print(f"Python 产物内容校验通过：{wheel.name} / {sdist.name}")
    return wheel


def verify_npm_artifact(npm_dir: Path, version: str) -> None:
    expected = npm_dir / f"gongwen-skill-{version}.tgz"
    archives = list(npm_dir.glob("*.tgz"))
    if len(archives) != 1 or not expected.is_file():
        raise RuntimeError(f"npm 产物必须且只能是 {expected.name}：{archives}")
    with tarfile.open(expected, "r:gz") as archive:
        members = archive.getmembers()
        names = {member.name for member in members}
        _safe_members(sorted(names), "npm tgz")
        _required(names, (
            "package/package.json", "package/dsh/index.js", "package/dsh/client.js",
            "package/cordis.patch.yml", "package/SKILL.md", "package/presets/preset.yml",
        ), "npm tgz")
        package_stream = archive.extractfile("package/package.json")
        if package_stream is None:
            raise RuntimeError("npm tgz 内 package/package.json 不可读")
        package = json.load(package_stream)
        if package["version"] != version:
            raise RuntimeError("npm tgz 内 package.json 版本不一致")
        if any(member.issym() or member.islnk() for member in members):
            raise RuntimeError("npm tgz 不得包含链接")
    print(f"npm 产物内容校验通过：{expected.name}")


def isolated_smoke(wheel: Path, version: str) -> None:
    with tempfile.TemporaryDirectory(prefix="gongwen-release-smoke-") as temporary:
        temp = Path(temporary)
        environment = temp / "venv"
        venv.EnvBuilder(with_pip=True).create(environment)
        python = environment / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
        subprocess.run(
            [str(python), "-m", "pip", "install", "--disable-pip-version-check", str(wheel)],
            cwd=temp, check=True,
        )
        code = (
            "import gongwen, engine; "
            f"assert gongwen.__version__ == {version!r}; "
            "assert 'site-packages' in gongwen.__file__"
        )
        subprocess.run([str(python), "-I", "-c", code], cwd=temp, check=True)
        result = subprocess.run(
            [str(python), "-I", "-m", "gongwen", "list-types"],
            cwd=temp, check=True, capture_output=True, text=True, encoding="utf-8",
        )
        if not result.stdout.strip():
            raise RuntimeError("隔离安装后 list-types 无输出")
    print("隔离 venv 安装、site-packages 导入及 list-types 冒烟通过")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist-dir", type=Path, default=ROOT / "dist")
    parser.add_argument("--npm-dir", type=Path)
    parser.add_argument("--tag", default="")
    parser.add_argument("--skip-smoke", action="store_true")
    args = parser.parse_args()
    try:
        version = release_version(args.tag)
        wheel = verify_python_artifacts(args.dist_dir.resolve(), version)
        if args.npm_dir:
            verify_npm_artifact(args.npm_dir.resolve(), version)
        if not args.skip_smoke:
            isolated_smoke(wheel, version)
    except (KeyError, OSError, RuntimeError, subprocess.CalledProcessError, tarfile.TarError,
            zipfile.BadZipFile) as error:
        print(f"发布校验失败：{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
