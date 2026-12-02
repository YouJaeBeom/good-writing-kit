"""한글(.hwpx)과 워드(.docx) 문서에서 본문 글을 읽고, 본문 글자만 바꿔 다시 저장한다.

두 형식 모두 zip 안에 XML 파일이 들어 있다. 본문은 문단 요소(hwpx는 hp:p, docx는 w:p) 안의
글자 요소(hp:t, w:t)에 있다. 이 모듈은 XML을 다시 직렬화하지 않고 글자 구간만 바꾸므로
서식, 그림, 댓글, 필드는 원본 그대로 남는다.

- hwpx의 댓글(메모)은 본문 문단 안의 hp:fieldBegin type="MEMO"에 들어 있다. 읽기와 바꾸기에서 모두 뺀다.
- docx의 댓글은 word/comments.xml에 따로 있고, 지운 글(변경 추적)은 w:delText라서 본문으로 읽지 않는다.
  글상자는 mc:Choice와 mc:Fallback에 같은 글이 두 번 들어 있어 mc:Fallback을 뺀다.
- 표 칸과 그림 캡션의 문단은 바깥 문단과 별개의 줄로 읽는다.

writing_guard.py(훅), style_check.py, term-unify의 term_tool.py가 함께 쓴다.
"""
from __future__ import annotations

import codecs
import html
import os
import re
import shutil
import tempfile
import time
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from xml.sax.saxutils import escape

OFFICE_EXT = frozenset({".hwpx", ".docx"})
LOCK_PREFIXES = ("~$", ".~lock.")
MAX_PART_BYTES = 50 * 1024 * 1024  # 본문 XML 한 개가 이보다 크면 읽지 않는다
SNIPPET_CHARS = 20
# zip을 읽다 나는 오류. 손상(CRC 불일치), 암호화, 지원하지 않는 압축 방식, 잘린 파일.
ZIP_ERRORS = (zipfile.BadZipFile, zlib.error, RuntimeError, NotImplementedError, EOFError, OSError, UnicodeDecodeError)

TAG = re.compile(r"<[^>]*>")
TAG_NAME = re.compile(r"<\s*/?\s*([^\s/>]+)")
SECTION_NUMBER = re.compile(r"(\d+)\.xml$")
MEMO_TYPE = re.compile(r"""type\s*=\s*["']MEMO["']""")


class OfficeError(ValueError):
    """문서를 열 수 없거나 형식이 예상과 다를 때."""


@dataclass(frozen=True)
class Spec:
    parts: re.Pattern
    para: str
    text: str
    run: str | None
    tabs: frozenset[str]
    breaks: frozenset[str]
    skip: Callable[[str, str], bool]


SPECS = {
    ".hwpx": Spec(
        parts=re.compile(r"^Contents/section\d+\.xml$"),
        para="hp:p",
        text="hp:t",
        run=None,
        tabs=frozenset({"hp:tab"}),
        breaks=frozenset({"hp:lineBreak"}),
        skip=lambda name, tag: name == "hp:fieldBegin" and MEMO_TYPE.search(tag) is not None,
    ),
    ".docx": Spec(
        parts=re.compile(r"^word/(?:document|footnotes|endnotes)\.xml$"),
        para="w:p",
        text="w:t",
        run="w:r",
        tabs=frozenset({"w:tab"}),
        breaks=frozenset({"w:br", "w:cr"}),
        skip=lambda name, _tag: name == "mc:Fallback",
    ),
}


@dataclass(frozen=True)
class Paragraph:
    """본문 문단 하나. boundaries는 글자 요소(조각)가 바뀌는 위치다. 바꾸기 전 원문 기준이다."""

    text: str
    boundaries: tuple[int, ...] = ()


@dataclass(frozen=True)
class ReplaceReport:
    replaced: int
    unresolved: list[str] = field(default_factory=list)  # 글자 요소 여러 개에 걸쳐 있어 바꾸지 못한 곳
    backup: Path | None = None


def is_office(path: Path) -> bool:
    return path.suffix.lower() in OFFICE_EXT and not path.name.startswith(LOCK_PREFIXES)


def _spec(path: Path) -> Spec:
    spec = SPECS.get(path.suffix.lower())
    if spec is None:
        raise OfficeError(f"{path.name}: 지원하지 않는 형식이다 (지원: {', '.join(sorted(OFFICE_EXT))})")
    return spec


def _part_order(name: str) -> tuple[int, str]:
    match = SECTION_NUMBER.search(name)
    return (int(match.group(1)) if match else -1, name)


def _decode(raw: bytes) -> tuple[str, bool]:
    bom = raw.startswith(codecs.BOM_UTF8)
    return raw.decode("utf-8-sig"), bom


def _encode(text: str, bom: bool) -> bytes:
    return (codecs.BOM_UTF8 if bom else b"") + text.encode("utf-8")


class _Walker:
    """XML을 태그와 글자 구간으로 나눠 한 번 훑는다. 본문 문단을 모으고, transform이 있으면 본문 글자를 바꾼다."""

    def __init__(self, spec: Spec, transform: Callable[[str], str] | None):
        self.spec, self.transform = spec, transform
        self.paragraphs: list[Paragraph] = []
        self.stack: list[list[str]] = []  # 열려 있는 문단마다 원문 조각
        self.out: list[str] = []
        self.in_text = self.in_run = self.skip = 0
        self.skip_name = ""

    def segment(self, segment: str) -> None:
        if self.in_text and not self.skip and self.stack:
            raw = html.unescape(segment)
            self.stack[-1].append(raw)
            if self.transform is not None:
                new = self.transform(raw)
                if new != raw:
                    segment = escape(new)
        self.out.append(segment)

    def tag(self, tag: str) -> None:
        self.out.append(tag)
        if tag.startswith(("<?", "<!")):
            return
        name_match = TAG_NAME.match(tag)
        if not name_match:
            return
        name = name_match.group(1)
        closing, self_closing = tag.startswith("</"), tag.endswith("/>")
        if self.skip:  # 건너뛰는 요소(메모, 글상자 대체본) 안: 같은 이름의 요소가 닫힐 때까지 센다
            if name == self.skip_name and not self_closing:
                self.skip += -1 if closing else 1
            return
        if not closing and not self_closing and self.spec.skip(name, tag):
            self.skip, self.skip_name = 1, name
            return
        self._structure(name, closing, self_closing)

    def _structure(self, name: str, closing: bool, self_closing: bool) -> None:
        spec = self.spec
        if name == spec.para:
            self._paragraph(closing, self_closing)
        elif name == spec.text:
            if not self_closing:
                self.in_text = max(0, self.in_text - 1) if closing else self.in_text + 1
        elif spec.run and name == spec.run:
            if not self_closing:
                self.in_run = max(0, self.in_run - 1) if closing else self.in_run + 1
        elif self.stack and (self.in_text or self.in_run) and not closing:
            if name in spec.tabs:
                self.stack[-1].append("\t")
            elif name in spec.breaks:
                self.stack[-1].append(" ")

    def _paragraph(self, closing: bool, self_closing: bool) -> None:
        if self_closing:
            self.paragraphs.append(Paragraph(""))
        elif not closing:
            self.stack.append([])
        elif self.stack:
            pieces = self.stack.pop()
            bounds, offset = [], 0
            for piece in pieces[:-1]:
                offset += len(piece)
                bounds.append(offset)
            self.paragraphs.append(Paragraph("".join(pieces), tuple(bounds)))


def _process(xml: str, spec: Spec, transform: Callable[[str], str] | None = None) -> tuple[list[Paragraph], str]:
    """XML을 한 번 훑어 (본문 문단 목록, 다시 조립한 XML)을 돌려준다. 문단 글은 바꾸기 전 원문이다."""
    walker = _Walker(spec, transform)
    pos = 0
    for match in TAG.finditer(xml):
        if match.start() > pos:
            walker.segment(xml[pos : match.start()])
        walker.tag(match.group(0))
        pos = match.end()
    walker.out.append(xml[pos:])
    return walker.paragraphs, "".join(walker.out)


def _parts(archive: zipfile.ZipFile, spec: Spec, path: Path) -> list[zipfile.ZipInfo]:
    parts = sorted((i for i in archive.infolist() if spec.parts.match(i.filename)), key=lambda i: _part_order(i.filename))
    if not parts:
        raise OfficeError(f"{path.name}: 본문 XML을 찾지 못했다")
    for info in parts:
        if info.file_size > MAX_PART_BYTES:
            raise OfficeError(f"{path.name}: {info.filename}이 너무 크다 ({info.file_size} 바이트)")
    return parts


def _read_parts(path: Path) -> list[tuple[zipfile.ZipInfo, str, bool]]:
    """본문 XML마다 (항목 정보, 글, BOM 여부). zip 오류는 모두 OfficeError로 바꾼다."""
    spec = _spec(path)
    try:
        with zipfile.ZipFile(path) as archive:
            return [(info, *_decode(archive.read(info))) for info in _parts(archive, spec, path)]
    except OfficeError:
        raise
    except ZIP_ERRORS as exc:
        raise OfficeError(f"{path.name}: 문서를 읽을 수 없다 ({type(exc).__name__}: {exc})") from exc


def read_text(path: Path) -> str:
    """본문을 문단마다 한 줄로 돌려준다."""
    spec = _spec(path)
    lines: list[str] = []
    for _info, xml, _bom in _read_parts(path):
        lines += [p.text for p in _process(xml, spec)[0]]
    return "\n".join(lines)


def _snippet(line: str, start: int, end: int) -> str:
    return line[max(0, start - SNIPPET_CHARS) : end + SNIPPET_CHARS].strip()


def _split_matches(paragraphs: list[Paragraph], pattern: re.Pattern) -> list[str]:
    """글자 요소 경계에 걸쳐 있어 조각 단위로는 바뀌지 않는 일치 위치."""
    found = []
    for para in paragraphs:
        for match in pattern.finditer(para.text):
            if any(match.start() < b < match.end() for b in para.boundaries):
                found.append(_snippet(para.text, match.start(), match.end()))
    return found


def _backup_path(path: Path) -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    candidate = path.with_name(f"{path.stem}.bak-{stamp}{path.suffix}")
    index = 1
    while candidate.exists():
        candidate = path.with_name(f"{path.stem}.bak-{stamp}-{index}{path.suffix}")
        index += 1
    return candidate


def lock_file(path: Path) -> Path | None:
    """문서가 워드·한글·리브레오피스에서 열려 있으면 그 잠금 파일."""
    names = (f"~${path.name}", f"~${path.name[2:]}", f".~lock.{path.name}#", f"~{path.name}")
    for name in names:
        candidate = path.with_name(name)
        if candidate.exists():
            return candidate
    return None


def _write_copy(path: Path, changed: dict[str, bytes]) -> Path:
    """zip 항목 순서와 압축 방식을 그대로 두고 바뀐 항목만 갈아 끼운 임시 파일. hwpx는 mimetype이 첫 항목이어야 한다."""
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.stem}.", suffix=path.suffix, dir=path.parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        with zipfile.ZipFile(path) as archive, zipfile.ZipFile(tmp, "w") as out:
            out.comment = archive.comment
            for info in archive.infolist():
                data = changed.get(info.filename)
                if data is None:
                    data = archive.read(info)
                copy = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                copy.compress_type = info.compress_type
                copy.external_attr = info.external_attr
                copy.create_system = info.create_system
                copy.comment = info.comment
                out.writestr(copy, data)
        shutil.copymode(path, tmp)
    except ZIP_ERRORS as exc:
        tmp.unlink(missing_ok=True)
        raise OfficeError(f"{path.name}: 문서를 다시 쓰지 못했다 ({type(exc).__name__}: {exc})") from exc
    return tmp


def replace_text(path: Path, pattern: re.Pattern, replacement: str, apply: bool = False, backup: bool = True) -> ReplaceReport:
    """본문 글자 요소 안에서 pattern을 replacement로 바꾼다. apply=False이면 몇 곳인지만 센다.

    한 낱말이 서식 때문에 글자 요소 두 개로 나뉘어 있으면 바꾸지 않고 unresolved로 돌려준다.
    그런 곳은 한글이나 워드에서 직접 고친다. 댓글(메모)은 바꾸지 않는다.
    문서가 다른 프로그램에서 열려 있으면 바꾸지 않는다(저장할 때 덮어써지기 때문이다).
    """
    path = path.resolve()  # 바로가기(심볼릭 링크)는 가리키는 원본을 바꾼다
    spec = _spec(path)
    count = 0

    def substitute(text: str) -> str:
        nonlocal count
        new, n = pattern.subn(replacement, text)
        count += n
        return new

    changed: dict[str, bytes] = {}
    paragraphs: list[Paragraph] = []
    for info, xml, bom in _read_parts(path):
        before = count
        part_paragraphs, new_xml = _process(xml, spec, substitute)
        paragraphs += part_paragraphs
        if count > before:
            changed[info.filename] = _encode(new_xml, bom)
    unresolved = _split_matches(paragraphs, pattern)
    if not apply or not changed:
        return ReplaceReport(replaced=count, unresolved=unresolved)
    lock = lock_file(path)
    if lock is not None:
        raise OfficeError(f"{path.name}: 다른 프로그램에서 열려 있다({lock.name}). 문서를 닫고 다시 실행한다")
    tmp = _write_copy(path, changed)
    saved = None
    if backup:
        saved = _backup_path(path)
        shutil.copy2(path, saved)
    os.replace(tmp, path)
    return ReplaceReport(replaced=count, unresolved=unresolved, backup=saved)
