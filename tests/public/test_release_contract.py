# -*- coding: utf-8 -*-
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""发布供应链公共契约；只静态读取文件，不构建、不联网、不触发发布。"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
CI = yaml.safe_load(WORKFLOW)

# gh api repos/<repo>/commits/<ref> 在整改时返回的真实 SHA；此处防止误改回浮动引用。
ACTION_SHAS = {
    "actions/checkout": "11d5960a326750d5838078e36cf38b85af677262",
    "actions/setup-python": "a26af69be951a213d495a4c3e4e4022e16d87065",
    "actions/setup-node": "49933ea5288caeca8642d1e84afbd3f7d6820020",
    "actions/upload-artifact": "ea165f8d65b6e75b540449e92b4886f43607fa02",
    "actions/download-artifact": "d3f86a106a0bac45b974a628896c90dbdf5c8093",
    "pypa/gh-action-pypi-publish": "7245906fb61fa33a13554f9d5fb856fe61758086",
    "softprops/action-gh-release": "3bb12739c298aeb8a4eeaf626c5b8d85266b0e65",
}


def test_workflow_actions_are_full_sha_pinned_and_least_privilege():
    assert CI["permissions"] == {"contents": "read"}
    uses = re.findall(r"uses:\s*([^\s#]+)@([^\s#]+)", WORKFLOW)
    assert uses and {action for action, _ in uses} == set(ACTION_SHAS)
    for action, revision in uses:
        assert revision == ACTION_SHAS[action], f"{action} 未锁定到审计时真实 SHA"
        assert re.fullmatch(r"[0-9a-f]{40}", revision)


def test_release_dependency_graph_and_auth_boundaries():
    jobs = CI["jobs"]
    assert "audit" in jobs["build"]["needs"]
    assert jobs["publish"]["needs"] == ["build"]
    assert jobs["publish-npm"]["needs"] == ["build"]
    assert set(jobs["release"]["needs"]) == {"publish", "publish-npm"}
    assert jobs["release"]["permissions"] == {"contents": "write"}
    assert "workflow_dispatch" not in str(jobs["publish-npm"]["if"])

    for name in ("publish", "publish-npm"):
        # 两个发布作业都必须保留 OIDC 能力，便于注册 Trusted Publisher 后切换
        assert jobs[name]["permissions"]["id-token"] == "write"
        # 凭据绝不硬编码：要么不出现，要么只能是 ${{ secrets.* }} 受控注入
        for step in jobs[name]["steps"]:
            for key, value in (step.get("with") or {}).items():
                if "password" in key or "token" in key.lower():
                    assert str(value).startswith("${{ secrets."), (
                        f"{name}/{key} 必须经受控 secret 注入，不得写入明文凭据")
            for key, value in (step.get("env") or {}).items():
                if "token" in key.lower() or "password" in key.lower():
                    assert str(value).startswith("${{ secrets."), (
                        f"{name}/{key} 必须经受控 secret 注入")
    # 明文令牌指纹：PyPI 长令牌前缀与 npm granular token 前缀都不得出现在仓库
    assert "pypi-AgEIcHlwaS5vcmc" not in WORKFLOW
    assert not re.search(r"\bnpm_[A-Za-z0-9]{20,}", WORKFLOW)
    secrets_used = set(re.findall(r"\$\{\{\s*secrets\.([A-Za-z0-9_]+)\s*\}\}", WORKFLOW))
    assert secrets_used <= {"PYPI_API_TOKEN", "NPM_TOKEN"}, f"出现未预期密钥：{secrets_used}"

    npm_run = str(jobs["publish-npm"])
    # 无 token 时必须走 OIDC + provenance；本地 tarball 必须带 ./ 前缀，
    # 否则 npm 会把 "npm-dist/x.tgz" 当作 GitHub 仓库简写并触发 git ls-remote 失败。
    assert "--provenance" in npm_run and "ACTIONS_ID_TOKEN_REQUEST_URL" in npm_run
    assert '"./npm-dist/gongwen-skill-${PKG_VERSION}.tgz"' in npm_run
    pypi_with = jobs["publish"]["steps"][-1]["with"]
    assert pypi_with["packages-dir"] == "dist"


def test_build_once_verify_and_required_release_attachments():
    assert WORKFLOW.count("python -m build") == 1
    assert WORKFLOW.count("npm pack --pack-destination") == 1
    assert "twine check --strict dist/*" in WORKFLOW
    assert "pip install -e '.[embed]'" in WORKFLOW
    assert "hashFiles('tests/public/**')" not in WORKFLOW
    assert "pytest tests/public/" in WORKFLOW
    assert "if-no-files-found: error" in WORKFLOW
    assert "fail_on_unmatched_files: true" in WORKFLOW
    for attachment in ("dist/*.whl", "dist/*.tar.gz", "npm-dist/*.tgz", "SHA256SUMS"):
        assert attachment in WORKFLOW
    assert "gongwen-fonts.zip" not in WORKFLOW
    assert "Pack standard fonts" not in WORKFLOW


def test_node_matrix_and_typecheck_use_real_dependencies():
    versions = CI["jobs"]["node"]["strategy"]["matrix"]["node-version"]
    assert set(versions) == {"20", "22", "24"}
    typecheck = str(CI["jobs"]["typecheck"])
    assert "pip install -e '.[embed]'" in typecheck
    assert "pyright==1.1.414" in typecheck
    assert "pyright_baseline_check.py" in typecheck
    # 基线不得在 CI 中被重写；当前真实错误增量必须能令任务失败。
    assert "--update" not in typecheck
    assert "|| true" not in typecheck


def test_clean_cache_uses_lstat_and_skips_links():
    source = (ROOT / "scripts" / "clean-cache.js").read_text(encoding="utf-8")
    assert "lstatSync(p)" in source
    assert "st.isSymbolicLink()" in source
    assert not re.search(r"(?<!l)statSync\(", source)


def test_dist_missing_entries_fail_and_fonts_never_ship():
    source = (ROOT / "scripts" / "make_plugin_dist.mjs").read_text(encoding="utf-8")
    assert "throw new Error(`package.json files 白名单存在未跟踪/缺失路径" in source
    assert "已跳过" not in source
    assert "assets', 'templates'" in source
    assert "授权不明字体不得打包" in source
    assert "cpSync(assetsSrc" not in source
    manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8")
    assert "prune tests" in manifest
    assert "prune .workbuddy" in manifest
    assert "global-exclude *.ttf" in manifest


def test_bump_is_transactional_and_verifies_every_field():
    source = (ROOT / "scripts" / "bump-version.js").read_text(encoding="utf-8")
    for field in ("pyproject.toml", "gongwen/__init__.py", "gongwen/_legacy.py",
                  "package.json", ".claude-plugin/plugin.json",
                  ".claude-plugin/marketplace.json", "README.md",
                  "prompts/usage-prompts.md", "dsh/index.js"):
        assert f'file: "{field}"' in source
    assert "function atomicWrite" in source
    assert "renameSync(temporary, target)" in source
    assert "committed.reverse()" in source
    assert '"$1" + nextVer + "$2"' in source, "替换必须保留前后捕获组与闭合引号"
    assert "atomicWrite(file, originals.get(file))" in source
    assert source.index("const replacements = new Map()") < source.index("for (const [file, content] of replacements)")


def test_spdx_license_and_python_helpers_are_valid():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(r'^license = "PolyForm-Noncommercial-1\.0\.0"$', pyproject, re.MULTILINE)
    assert 'license = {text =' not in pyproject
    assert "License :: OSI Approved" not in pyproject
    assert 'requires = ["setuptools>=77.0"]' in pyproject
    for relative in ("scripts/pyright_baseline_check.py", "scripts/verify_release.py"):
        ast.parse((ROOT / relative).read_text(encoding="utf-8"), filename=relative)
    json.loads((ROOT / "pyright-baseline.json").read_text(encoding="utf-8"))
    json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
