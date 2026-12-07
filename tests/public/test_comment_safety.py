# -*- coding: utf-8 -*-
"""P0-03 / P1-OOXML-08 / P1-FS-03 批注安全专属回归测试。"""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

import pytest
from docx import Document
from lxml import etree

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from engine.core.document.annotator import (  # noqa: E402
    COMMENTS_REL,
    W,
    W14,
    W15,
    W16CID,
    CommentSuggestion,
    GongwenAnnotator,
)
from engine.core.document.reviewer_comments import (  # noqa: E402
    _register_persons_xml,
    inject_reviewer_comments,
)
from engine.core.document.tracked_annotator import inject_tracked_with_comments  # noqa: E402
from engine.utils.zip_utils import (  # noqa: E402
    atomic_write_zip,
    read_zip_entries,
    register_content_type,
    register_relationship,
)

CT = 'http://schemas.openxmlformats.org/package/2006/content-types'
PC = 'http://schemas.openxmlformats.org/package/2006/relationships'


def _suggestion(index: int, text: str) -> CommentSuggestion:
    return CommentSuggestion(index, 0, 0, text, author='测试审校')


def _seed_docx(path: Path) -> None:
    """含旧批注 ID=7、空段、非数字关系 ID 和完整现代批注部件。"""
    doc = Document()
    doc.add_paragraph('第一段')
    doc.add_paragraph('')
    doc.add_paragraph('第二段')
    doc.save(path)
    entries = read_zip_entries(path)

    document = etree.fromstring(entries['word/document.xml'])
    paragraphs = document.find(f'{{{W}}}body').findall(f'{{{W}}}p')
    target = paragraphs[0]
    first_run = target.find(f'{{{W}}}r')
    start = etree.Element(f'{{{W}}}commentRangeStart')
    start.set(f'{{{W}}}id', '7')
    first_run.addprevious(start)
    end = etree.Element(f'{{{W}}}commentRangeEnd')
    end.set(f'{{{W}}}id', '7')
    first_run.addnext(end)
    reference_run = etree.SubElement(target, f'{{{W}}}r')
    reference = etree.SubElement(reference_run, f'{{{W}}}commentReference')
    reference.set(f'{{{W}}}id', '7')
    entries['word/document.xml'] = etree.tostring(document, xml_declaration=True, encoding='UTF-8')

    comments = etree.Element(f'{{{W}}}comments', nsmap={'w': W, 'w14': W14})
    comment = etree.SubElement(comments, f'{{{W}}}comment')
    comment.set(f'{{{W}}}id', '7')
    comment.set(f'{{{W}}}author', '旧作者')
    paragraph = etree.SubElement(comment, f'{{{W}}}p')
    paragraph.set(f'{{{W14}}}paraId', '00000007')
    run = etree.SubElement(paragraph, f'{{{W}}}r')
    etree.SubElement(run, f'{{{W}}}t').text = '旧批注必须保留'
    entries['word/comments.xml'] = etree.tostring(comments, xml_declaration=True, encoding='UTF-8')

    extended = etree.Element(f'{{{W15}}}commentsEx', nsmap={'w15': W15})
    comment_ex = etree.SubElement(extended, f'{{{W15}}}commentEx')
    comment_ex.set(f'{{{W15}}}paraId', '00000007')
    comment_ex.set(f'{{{W15}}}done', '1')
    entries['word/commentsExtended.xml'] = etree.tostring(extended, xml_declaration=True, encoding='UTF-8')
    ids = etree.Element(f'{{{W16CID}}}commentsIds', nsmap={'w16cid': W16CID})
    comment_id = etree.SubElement(ids, f'{{{W16CID}}}commentId')
    comment_id.set(f'{{{W16CID}}}paraId', '00000007')
    comment_id.set(f'{{{W16CID}}}durableId', 'D0000007')
    entries['word/commentsIds.xml'] = etree.tostring(ids, xml_declaration=True, encoding='UTF-8')
    people = etree.Element(f'{{{W15}}}people', nsmap={'w15': W15})
    person = etree.SubElement(people, f'{{{W15}}}person')
    person.set(f'{{{W15}}}author', '旧作者')
    entries['word/people.xml'] = etree.tostring(people, xml_declaration=True, encoding='UTF-8')

    ct_key = '[Content_Types].xml'
    rels_key = 'word/_rels/document.xml.rels'
    rels = etree.fromstring(entries[rels_key])
    custom = etree.SubElement(rels, f'{{{PC}}}Relationship')
    custom.set('Id', 'rIdCustom')
    custom.set('Type', 'urn:test:custom')
    custom.set('Target', 'custom.xml')
    high = etree.SubElement(rels, f'{{{PC}}}Relationship')
    high.set('Id', 'rId90')
    high.set('Type', 'urn:test:high')
    high.set('Target', 'high.xml')
    entries[rels_key] = etree.tostring(rels, xml_declaration=True, encoding='UTF-8')
    registrations = [
        ('comments', 'comments.xml', '/word/comments.xml',
         'application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml'),
        ('commentsExtended', 'commentsExtended.xml', '/word/commentsExtended.xml',
         'application/vnd.openxmlformats-officedocument.wordprocessingml.commentsExtended+xml'),
        ('commentsIds', 'commentsIds.xml', '/word/commentsIds.xml',
         'application/vnd.openxmlformats-officedocument.wordprocessingml.commentsIds+xml'),
        ('people', 'people.xml', '/word/people.xml',
         'application/vnd.openxmlformats-officedocument.wordprocessingml.people+xml'),
    ]
    for suffix, target_name, part_name, content_type in registrations:
        entries[ct_key] = register_content_type(entries[ct_key], part_name, content_type)
        entries[rels_key] = register_relationship(
            entries[rels_key],
            f'http://schemas.openxmlformats.org/officeDocument/2006/relationships/{suffix}',
            target_name,
        )
    atomic_write_zip(path, entries)


def _entries(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _comment_data(path: Path) -> tuple[list[str], list[str], etree._Element]:
    entries = _entries(path)
    comments = etree.fromstring(entries['word/comments.xml'])
    document = etree.fromstring(entries['word/document.xml'])
    ids = [node.get(f'{{{W}}}id') for node in comments.findall(f'{{{W}}}comment')]
    texts = [''.join(node.itertext()) for node in comments.findall(f'{{{W}}}comment')]
    return ids, texts, document


def _assert_anchors(document: etree._Element, expected_ids: list[str]) -> None:
    for tag in ('commentRangeStart', 'commentRangeEnd', 'commentReference'):
        ids = [node.get(f'{{{W}}}id') for node in document.iter(f'{{{W}}}{tag}')]
        assert len(ids) == len(set(ids))
        assert set(ids) == set(expected_ids)


def _assert_unique_registrations(path: Path, targets: set[str]) -> None:
    entries = _entries(path)
    content_types = etree.fromstring(entries['[Content_Types].xml'])
    rels = etree.fromstring(entries['word/_rels/document.xml.rels'])
    relationship_ids = [node.get('Id') for node in rels.findall(f'{{{PC}}}Relationship')]
    assert len(relationship_ids) == len(set(relationship_ids))
    assert 'rIdCustom' in relationship_ids
    for target in targets:
        assert sum(node.get('Target') == target for node in rels) == 1
        part_name = '/word/' + target
        assert sum(node.get('PartName') == part_name for node in content_types) == 1


def _assert_modern_identity_consistency(path: Path) -> None:
    entries = _entries(path)
    comments = etree.fromstring(entries['word/comments.xml'])
    para_ids = [
        node.find(f'{{{W}}}p').get(f'{{{W14}}}paraId')
        for node in comments.findall(f'{{{W}}}comment')
    ]
    extended = etree.fromstring(entries['word/commentsExtended.xml'])
    extended_ids = [node.get(f'{{{W15}}}paraId') for node in extended.findall(f'{{{W15}}}commentEx')]
    ids_root = etree.fromstring(entries['word/commentsIds.xml'])
    id_nodes = ids_root.findall(f'{{{W16CID}}}commentId')
    mapped_ids = [node.get(f'{{{W16CID}}}paraId') for node in id_nodes]
    durable_ids = [node.get(f'{{{W16CID}}}durableId') for node in id_nodes]
    assert len(para_ids) == len(set(para_ids))
    assert set(extended_ids) == set(para_ids)
    assert set(mapped_ids) == set(para_ids)
    assert len(durable_ids) == len(set(durable_ids))
    assert all(durable_ids)


def test_independent_second_injection_preserves_old_comment_and_unique_relationships(tmp_path):
    source = tmp_path / 'source.docx'
    first = tmp_path / 'first.docx'
    second = tmp_path / 'second.docx'
    _seed_docx(source)
    # 删除 comments 关系（保留旧批注和其他高编号/非数字 ID），强制本路径重新分配 rId。
    source_entries = _entries(source)
    source_rels = etree.fromstring(source_entries['word/_rels/document.xml.rels'])
    for relationship in list(source_rels):
        if relationship.get('Type') == COMMENTS_REL:
            source_rels.remove(relationship)
    source_entries['word/_rels/document.xml.rels'] = etree.tostring(
        source_rels, xml_declaration=True, encoding='UTF-8')
    atomic_write_zip(source, source_entries)
    annotator = GongwenAnnotator()

    annotator.inject_comments(source, [_suggestion(2, '新批注一')], first)
    annotator.inject_comments(first, [_suggestion(0, '新批注二')], second)

    ids, texts, document = _comment_data(second)
    assert ids == ['7', '8', '9']
    assert '旧批注必须保留' in texts
    assert {'新批注一', '新批注二'}.issubset(texts)
    _assert_anchors(document, ids)
    paragraphs = document.find(f'{{{W}}}body').findall(f'{{{W}}}p')
    assert {n.get(f'{{{W}}}id') for n in paragraphs[0].iter(f'{{{W}}}commentReference')} == {'7', '9'}
    assert {n.get(f'{{{W}}}id') for n in paragraphs[2].iter(f'{{{W}}}commentReference')} == {'8'}
    _assert_unique_registrations(second, {'comments.xml'})
    final_rels = etree.fromstring(_entries(second)['word/_rels/document.xml.rels'])
    comments_rel = next(node for node in final_rels if node.get('Type') == COMMENTS_REL)
    assert int(comments_rel.get('Id')[3:]) > 90
    assert annotator.verify_comments(second)


def test_tracked_second_injection_preserves_comments_anchors_and_modern_ids(tmp_path):
    source = tmp_path / 'source.docx'
    first = tmp_path / 'tracked-first.docx'
    second = tmp_path / 'tracked-second.docx'
    _seed_docx(source)

    inject_tracked_with_comments(
        source,
        [{'para_index': 0, 'original_text': '第一段', 'optimized_text': '修订一段'}],
        [_suggestion(2, 'tracked 一')],
        first,
    )
    first_entries = _entries(first)
    first_ids = etree.fromstring(first_entries['word/commentsIds.xml'])
    old_durable = first_ids.find(f'{{{W16CID}}}commentId').get(f'{{{W16CID}}}durableId')
    inject_tracked_with_comments(first, [], [_suggestion(0, 'tracked 二')], second)

    ids, texts, document = _comment_data(second)
    assert ids == ['7', '1001', '1002']
    assert '旧批注必须保留' in texts
    assert {'tracked 一', 'tracked 二'}.issubset(texts)
    _assert_anchors(document, ids)
    _assert_modern_identity_consistency(second)
    second_ids = etree.fromstring(_entries(second)['word/commentsIds.xml'])
    assert second_ids.find(f'{{{W16CID}}}commentId').get(f'{{{W16CID}}}durableId') == old_durable == 'D0000007'
    extended = etree.fromstring(_entries(second)['word/commentsExtended.xml'])
    assert extended.find(f'{{{W15}}}commentEx').get(f'{{{W15}}}done') == '1'
    people = etree.fromstring(_entries(second)['word/people.xml'])
    authors = [node.get(f'{{{W15}}}author') for node in people.findall(f'{{{W15}}}person')]
    assert '旧作者' in authors
    assert len(authors) == len(set(authors))
    _assert_unique_registrations(second, {
        'comments.xml', 'commentsExtended.xml', 'commentsIds.xml', 'people.xml',
        'commentsExtensible.xml',
    })


def test_reviewer_infrastructure_repeated_injection_keeps_threads_and_people(tmp_path):
    source = tmp_path / 'source.docx'
    first = tmp_path / 'review-first.docx'
    second = tmp_path / 'review-second.docx'
    _seed_docx(source)
    opinion = [{'para_index': 2, 'role': '用语审校员', 'text': '审稿意见'}]

    inject_reviewer_comments(source, opinion, first)
    inject_reviewer_comments(first, opinion, second)

    ids, texts, document = _comment_data(second)
    assert ids == ['7', '8', '9']
    assert texts.count('审稿意见') == 2
    assert '旧批注必须保留' in texts
    _assert_anchors(document, ids)
    _assert_modern_identity_consistency(second)
    _assert_unique_registrations(second, {
        'comments.xml', 'commentsExtended.xml', 'commentsIds.xml', 'people.xml',
        'commentsExtensible.xml',
    })


@pytest.mark.parametrize('injector', ['independent', 'tracked'])
def test_empty_paragraph_fails_without_output_or_anchor_relocation(tmp_path, injector):
    source = tmp_path / 'source.docx'
    output = tmp_path / f'{injector}-empty.docx'
    _seed_docx(source)
    before = source.read_bytes()

    with pytest.raises(ValueError, match='为空'):
        if injector == 'independent':
            GongwenAnnotator().inject_comments(source, [_suggestion(1, '空段')], output)
        else:
            inject_tracked_with_comments(source, [], [_suggestion(1, '空段')], output)
    assert not output.exists()
    assert source.read_bytes() == before


@pytest.mark.parametrize('injector', ['independent', 'tracked'])
def test_invalid_index_fails_without_output(tmp_path, injector):
    source = tmp_path / 'source.docx'
    output = tmp_path / f'{injector}-invalid.docx'
    _seed_docx(source)

    with pytest.raises(ValueError, match='越界'):
        if injector == 'independent':
            GongwenAnnotator().inject_comments(source, [_suggestion(99, '越界')], output)
        else:
            inject_tracked_with_comments(source, [], [_suggestion(99, '越界')], output)
    assert not output.exists()


def test_atomic_replace_failure_never_unlinks_original(tmp_path, monkeypatch):
    source = tmp_path / 'source.docx'
    _seed_docx(source)
    GongwenAnnotator().inject_comments(source, [_suggestion(2, '待写人员')], source)
    before = source.read_bytes()
    unlink_calls = []

    import engine.utils.zip_utils as zip_utils

    def fail_replace(src, dst):
        raise PermissionError('模拟目标被占用')

    real_unlink = zip_utils.os.unlink

    def recording_unlink(path, *args, **kwargs):
        unlink_calls.append(Path(path))
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(zip_utils.os, 'replace', fail_replace)
    monkeypatch.setattr(zip_utils.os, 'unlink', recording_unlink)
    with pytest.raises(PermissionError, match='模拟目标被占用'):
        _register_persons_xml(source)
    assert source.read_bytes() == before
    assert source not in unlink_calls


def test_verify_rejects_missing_old_anchor_not_mere_part_presence(tmp_path):
    source = tmp_path / 'source.docx'
    output = tmp_path / 'broken.docx'
    _seed_docx(source)
    GongwenAnnotator().inject_comments(source, [_suggestion(2, '完整')], output)
    entries = _entries(output)
    document = etree.fromstring(entries['word/document.xml'])
    old_end = next(
        node for node in document.iter(f'{{{W}}}commentRangeEnd')
        if node.get(f'{{{W}}}id') == '7'
    )
    old_end.getparent().remove(old_end)
    entries['word/document.xml'] = etree.tostring(document, xml_declaration=True, encoding='UTF-8')
    atomic_write_zip(output, entries)

    assert 'word/comments.xml' in entries
    assert not GongwenAnnotator().verify_comments(output)
