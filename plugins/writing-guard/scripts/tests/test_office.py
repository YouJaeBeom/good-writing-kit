"""office.py 테스트. 실행: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest -q tests"""
from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import office  # noqa: E402

HP = 'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"'
MEMO = (
    '<hp:ctrl><hp:fieldBegin id="1" type="MEMO" name=""><hp:subList><hp:p id="0"><hp:run>'
    "<hp:t>Lewis, P. (2020). Retrieval-augmented generation.</hp:t></hp:run></hp:p></hp:subList>"
    "</hp:fieldBegin></hp:ctrl>"
)
SECTION = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>'
    f"<hs:sec {HP}>"
    '<hp:p id="1"><hp:run>' + MEMO + "<hp:t>검색 증강 생성(RAG) 방식이 퍼지고 있음</hp:t>"
    '<hp:ctrl><hp:fieldEnd beginIDRef="1"/></hp:ctrl></hp:run>'
    "<hp:run><hp:t>. 이용자는 &lt;원문&gt;을 덜 읽음</hp:t></hp:run></hp:p>"
    '<hp:p id="2"><hp:run><hp:tbl><hp:tr><hp:tc><hp:subList><hp:p id="3"><hp:run><hp:t>표 칸 문장</hp:t>'
    "</hp:run></hp:p></hp:subList></hp:tc></hp:tr></hp:tbl><hp:t>표 뒤<hp:tab/>문장</hp:t></hp:run></hp:p>"
    '<hp:p id="4"><hp:run><hp:t>기사 </hp:t></hp:run><hp:run><hp:t>성향 분석</hp:t></hp:run></hp:p>'
    "</hs:sec>"
)
DOCUMENT = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
    '<w:p><w:pPr><w:tabs><w:tab w:val="left" w:pos="720"/></w:tabs></w:pPr>'
    "<w:r><w:rPr><w:b/></w:rPr><w:t>정치 성향을</w:t></w:r><w:r><w:tab/><w:t xml:space=\"preserve\"> 분석한다.</w:t></w:r></w:p>"
    "<w:p><w:r><w:t>둘째 문단</w:t><w:br/><w:t>줄바꿈</w:t></w:r><w:del><w:r><w:delText>지운 글</w:delText></w:r></w:del></w:p>"
    "<w:p/>"
    "</w:body></w:document>"
)


def make_hwpx(path: Path, section: str = SECTION) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/hwp+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("version.xml", "<v/>", compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("Contents/section0.xml", section, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("Contents/section1.xml", f'<hs:sec {HP}><hp:p><hp:run><hp:t>둘째 구역</hp:t></hp:run></hp:p></hs:sec>')
        z.writestr("BinData/image1.png", b"\x89PNG", compress_type=zipfile.ZIP_STORED)
    return path


def make_docx(path: Path, document: str = DOCUMENT) -> Path:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", document)
        z.writestr("word/comments.xml", "<w:comments><w:comment><w:p><w:r><w:t>댓글</w:t></w:r></w:p></w:comment></w:comments>")
    return path


def test_hwpx_text_skips_memo_and_keeps_nested_paragraphs(tmp_path):
    text = office.read_text(make_hwpx(tmp_path / "a.hwpx"))
    lines = text.splitlines()
    assert "검색 증강 생성(RAG) 방식이 퍼지고 있음. 이용자는 <원문>을 덜 읽음" in lines
    assert "표 칸 문장" in lines and "표 뒤\t문장" in lines
    assert "기사 성향 분석" in lines and lines[-1] == "둘째 구역"
    assert "Lewis" not in text and "Retrieval" not in text


def test_docx_text_uses_runs_tabs_and_breaks_but_not_deleted_or_comments(tmp_path):
    lines = office.read_text(make_docx(tmp_path / "b.docx")).split("\n")
    assert lines == ["정치 성향을\t 분석한다.", "둘째 문단 줄바꿈", ""]


def test_is_office_and_lock_files(tmp_path):
    assert office.is_office(tmp_path / "a.hwpx") and office.is_office(tmp_path / "B.DOCX")
    assert not office.is_office(tmp_path / "a.md")
    assert not office.is_office(tmp_path / "~$a.docx") and not office.is_office(tmp_path / ".~lock.a.docx#")


def test_broken_file_raises_office_error(tmp_path):
    bad = tmp_path / "x.hwpx"
    bad.write_bytes(b"not a zip")
    with pytest.raises(office.OfficeError):
        office.read_text(bad)


def test_replace_preserves_zip_layout_and_reports_split_matches(tmp_path):
    path = make_hwpx(tmp_path / "a.hwpx")
    before = [(i.filename, i.compress_type) for i in zipfile.ZipFile(path).infolist()]
    preview = office.replace_text(path, re.compile("이용자"), "사용자", apply=False)
    assert preview.replaced == 1 and preview.backup is None
    assert "이용자" in office.read_text(path)  # 미리 보기는 파일을 바꾸지 않는다

    report = office.replace_text(path, re.compile("이용자"), "사용자", apply=True)
    assert report.replaced == 1 and report.backup is not None and report.backup.exists()
    assert [(i.filename, i.compress_type) for i in zipfile.ZipFile(path).infolist()] == before
    assert zipfile.ZipFile(path).infolist()[0].filename == "mimetype"
    text = office.read_text(path)
    assert "사용자는 <원문>을" in text and "Lewis, P." in zipfile.ZipFile(path).read("Contents/section0.xml").decode()

    split = office.replace_text(path, re.compile("기사 성향"), "기사 정치 성향", apply=True)
    assert split.replaced == 0 and split.unresolved == ["기사 성향 분석"]


def test_replace_does_not_touch_memo_text(tmp_path):
    path = make_hwpx(tmp_path / "a.hwpx")
    report = office.replace_text(path, re.compile("Lewis"), "Kim", apply=True)
    assert report.replaced == 0
    assert "Lewis" in zipfile.ZipFile(path).read("Contents/section0.xml").decode()


def test_utf8_bom_is_kept(tmp_path):
    section = "﻿" + SECTION
    path = make_hwpx(tmp_path / "a.hwpx", section=section)
    office.replace_text(path, re.compile("표 칸"), "표의 칸", apply=True, backup=False)
    raw = zipfile.ZipFile(path).read("Contents/section0.xml")
    assert raw.startswith(b"\xef\xbb\xbf") and "표의 칸 문장" in office.read_text(path)


def test_corrupt_entry_raises_office_error(tmp_path):
    path = tmp_path / "a.hwpx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("Contents/section0.xml", SECTION, compress_type=zipfile.ZIP_STORED)
    data = bytearray(path.read_bytes())
    start = data.find("검색".encode("utf-8"))
    assert start > 0
    data[start] ^= 0x01  # CRC가 맞지 않게 본문 한 바이트를 바꾼다
    path.write_bytes(bytes(data))
    with pytest.raises(office.OfficeError, match="BadZipFile"):
        office.read_text(path)


def test_unresolved_lists_only_split_matches_even_if_replacement_contains_pattern(tmp_path):
    path = make_hwpx(tmp_path / "a.hwpx")
    report = office.replace_text(path, re.compile("표 칸"), "표 칸의 값", apply=False)
    assert report.replaced == 1 and report.unresolved == []


def test_docx_text_box_fallback_is_read_once(tmp_path):
    box = "<w:p><w:r><w:t>상자 글</w:t></w:r></w:p>"
    document = (
        '<w:document xmlns:w="w" xmlns:mc="mc"><w:body><w:p><w:r><mc:AlternateContent>'
        f"<mc:Choice><w:txbxContent>{box}</w:txbxContent></mc:Choice>"
        f"<mc:Fallback><w:txbxContent>{box}</w:txbxContent></mc:Fallback>"
        "</mc:AlternateContent></w:r></w:p></w:body></w:document>"
    )
    assert office.read_text(make_docx(tmp_path / "b.docx", document)).count("상자 글") == 1


def test_single_quoted_memo_type_is_skipped(tmp_path):
    path = make_hwpx(tmp_path / "a.hwpx", section=SECTION.replace('type="MEMO"', "type='MEMO'"))
    assert "Lewis" not in office.read_text(path)


def test_open_document_is_not_overwritten(tmp_path):
    path = make_hwpx(tmp_path / "a.hwpx")
    (tmp_path / "~$a.hwpx").write_text("", encoding="utf-8")
    with pytest.raises(office.OfficeError, match="열려 있다"):
        office.replace_text(path, re.compile("이용자"), "사용자", apply=True)
    assert "이용자" in office.read_text(path)
