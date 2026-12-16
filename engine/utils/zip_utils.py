# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
#
"""
公共 ZIP / OOXML 工具（优化方案 v1.12.25 E3）。

消除 reviewer_comments.py / tracked_annotator.py / annotator.py 中重复的
ZIP 读写、原子写入、Content-Type / 关系注册逻辑。

用法：
  from engine.utils.zip_utils import read_zip_entries, atomic_write_zip, register_content_type, register_relationship
"""
from __future__ import annotations
import logging
import os
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Dict, Optional

import lxml.etree as etree

_logger = logging.getLogger(__name__)

CT = 'http://schemas.openxmlformats.org/package/2006/content-types'
PC = 'http://schemas.openxmlformats.org/package/2006/relationships'

# 足够覆盖正常长文档，同时阻止高压缩比/海量条目把内存耗尽。
MAX_ZIP_ENTRIES = 10_000
MAX_ZIP_TOTAL_UNCOMPRESSED = 512 * 1024 * 1024
MAX_ZIP_MEMBER_UNCOMPRESSED = 128 * 1024 * 1024
MAX_ZIP_COMPRESSION_RATIO = 200


# ---------------------------------------------------------------------------
#  ZIP 读写
# ---------------------------------------------------------------------------

def read_zip_entries(path: str | Path) -> Dict[str, bytes]:
    """在条目数、单项、总量和压缩比预算内读取 ZIP。"""
    with zipfile.ZipFile(path, 'r') as z:
        infos = z.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise ValueError(f"ZIP 条目过多：{len(infos)} > {MAX_ZIP_ENTRIES}")
        names = [i.filename for i in infos]
        if len(names) != len(set(names)):
            raise ValueError("ZIP 含重复条目，拒绝按不透明覆盖语义处理")
        total = 0
        for info in infos:
            if info.file_size > MAX_ZIP_MEMBER_UNCOMPRESSED:
                raise ValueError(f"ZIP 单项过大：{info.filename}")
            total += info.file_size
            if total > MAX_ZIP_TOTAL_UNCOMPRESSED:
                raise ValueError("ZIP 累计解压大小超过 512MiB 限制")
            if info.compress_size and info.file_size / info.compress_size > MAX_ZIP_COMPRESSION_RATIO:
                raise ValueError(f"ZIP 单项压缩比异常：{info.filename}")
        return {info.filename: z.read(info) for info in infos}


def parse_xml_safely(data: bytes):
    """禁 DTD/外部实体/网络与 huge_tree 的 OOXML XML 解析入口。"""
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False,
                             no_network=True, huge_tree=False)
    return etree.fromstring(data, parser=parser)


def atomic_write_zip(target: str | Path, entries: Dict[str, bytes],
                     new_entries: Optional[list[str]] = None) -> None:
    """原子写入 ZIP：临时文件 + os.replace，崩溃不产生半写文件。

    Args:
        target: 目标 .docx 路径
        entries: 全部条目（含新增）
        new_entries: 需要确保写入的新条目名（已含在 entries 中）
    """
    p = Path(target)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp_fd, tmp_path = tempfile.mkstemp(dir=str(p.parent), suffix='.tmp', prefix='.gongwen_')
    os.close(tmp_fd)
    try:
        with zipfile.ZipFile(tmp_path, 'w', zipfile.ZIP_DEFLATED) as z:
            for name, data in entries.items():
                z.writestr(name, data)
        with zipfile.ZipFile(tmp_path, 'r') as check:
            if check.testzip() is not None:
                raise ValueError("临时 ZIP 校验失败，未替换目标")
        if p.exists():
            shutil.copystat(p, tmp_path)
        os.replace(tmp_path, p)
    except Exception:
        try:
            os.unlink(tmp_path)
        except Exception as e:
            _logger.warning(f"临时文件清理失败: {e}")
        raise


# ---------------------------------------------------------------------------
#  Content-Type / 关系注册
# ---------------------------------------------------------------------------

def register_content_type(ct_xml: bytes, part_name: str, content_type: str) -> bytes:
    """注册 Content-Type（已存在则跳过，去重）。"""
    root = parse_xml_safely(ct_xml)
    for ov in root:
        if ov.get('PartName') == part_name:
            if ov.get('ContentType') != content_type:
                raise ValueError(f"Content-Type 冲突：{part_name}")
            return ct_xml
    ov = etree.SubElement(root, f'{{{CT}}}Override')
    ov.set('PartName', part_name)
    ov.set('ContentType', content_type)
    return etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)


def register_relationship(rels_xml: bytes, rel_type: str, target: str) -> bytes:
    """注册 Relationship（按 Target 去重，rId 从最大编号+1 分配）。"""
    root = parse_xml_safely(rels_xml)
    for existing in root:
        if existing.get('Target', '') == target:
            if existing.get('Type', '') == rel_type:
                return rels_xml
            raise ValueError(f"关系 Target 已被其他类型占用：{target}")
    existing_ids = {r.get('Id', '') for r in root}
    max_num = 0
    for rid in existing_ids:
        if rid.startswith('rId') and rid[3:].isdigit():
            max_num = max(max_num, int(rid[3:]))
    new_rid = f'rId{max_num + 1}'
    while new_rid in existing_ids:
        max_num += 1
        new_rid = f'rId{max_num + 1}'
    rel = etree.SubElement(root, f'{{{PC}}}Relationship')
    rel.set('Id', new_rid)
    rel.set('Type', rel_type)
    rel.set('Target', target)
    return etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)
