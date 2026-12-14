"""바뀐 글 한 묶음을 점검하고 결과를 훅이 알릴 문구로 만든다. writing_guard.py가 쓴다.

보고서·논문 문체(style_check.py)와 프로젝트 용어집을 본다.
바꾸기 전에도 있던 표현은 결과에서 뺀다.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import style_check as style
from term_rules import find_hits, load_rules

SHOWN_MAX = 8


@dataclass(frozen=True)
class DocCheck:
    """새로 쓴 글 한 묶음의 점검 결과. academic: 보고서·논문 기준으로 문체를 점검한 글인지."""

    academic: bool
    term_hits: tuple
    style_hits: tuple


def safe_rules(glossary: Path, warnings: list[str]) -> list:
    try:
        return load_rules(glossary)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        warnings.append(f"[writing-guard] 용어집 {glossary}을 읽지 못해 용어 점검을 건너뛴다: {exc}")
        return []


def is_violation(level: str) -> bool:
    return level in ("V", "E")


@dataclass(frozen=True)
class Written:
    """한 문서에서 바뀐 글.

    blocks: 바뀐 줄. old, new: 비교에 쓴 바뀌기 전·후 산문(Edit는 바꾼 부분, Stop 비교는 문서 전체).
    text: 바뀐 뒤 문서 전체 산문(종결 방식 판정용).
    term_blocks, term_old, term_new: 용어 점검용. .tex는 LaTeX 명령을 남긴 산문으로 본다.
    """

    path: Path
    blocks: list
    old: str
    new: str
    text: str
    term_blocks: list
    term_old: str
    term_new: str


def fresh(hits, key, before, after) -> tuple:
    """바뀐 줄의 결과 가운데 새로 생긴 것만 남긴다.

    같은 표현(key)이 바뀌기 전(before)보다 바뀐 뒤(after)에 몇 번 늘었는지 세어 늘어난 만큼만 남긴다.
    Claude가 고친 문단에 원래 있던 표현은 막지 않는다(사용자 글을 요청 범위 밖에서 고치게 되지 않도록).
    """
    extra = Counter(map(key, after)) - Counter(map(key, before))
    kept = []
    for hit in hits:
        if extra[key(hit)] > 0:
            extra[key(hit)] -= 1
            kept.append(hit)
    return tuple(kept)


def style_key(hit) -> tuple:
    return (hit.rule, hit.word)


def term_key(hit) -> tuple:
    return (hit.entry_id, hit.word)


def check_blocks(written: Written, project, warnings: list[str]) -> DocCheck:
    """바뀐 줄의 문체와 용어를 점검한다."""
    declared = project.doc_type_for(written.path) if project else None
    profile = style.profile_for(written.path, project.profile if project else None, declared)
    style_on = project is None or project.style
    style_hits: tuple = ()
    if style_on:
        expected = style.expected_register(written.path, declared) if profile == "academic" else None
        register = (expected or style.dominant_register(written.text)) if profile == "academic" else None
        strict = expected is not None
        find = lambda text: style.find_style_hits(text, profile, register, strict)  # noqa: E731
        changed = find("\n".join(block.lines for block in written.blocks))
        style_hits = fresh(changed, style_key, find(written.old), find(written.new))
    term_hits: tuple = ()
    if project and project.glossary and project.glossary.exists():
        rules = safe_rules(project.glossary, warnings)
        changed = [hit for block in written.term_blocks for hit in find_hits(block.lines, rules)]
        before, after = find_hits(written.term_old, rules), find_hits(written.term_new, rules)
        term_hits = fresh(changed, term_key, before, after)
    return DocCheck(style_on and profile == "academic" and bool(written.blocks), term_hits, style_hits)


def term_lines(hits, path: Path, glossary: Path) -> list[str]:
    lines: list[str] = []
    found = [hit for hit in hits if is_violation(hit.level)]
    review = [hit for hit in hits if hit.level == "R"]
    if found:
        lines.append(f"[용어 위반] {path.name}의 방금 고친 줄에 확정 표기와 다른 말 {len(found)}건. 바로 고쳐라:")
        lines += [f"  - '{hit.word}' → {hit.hint}   (…{hit.context}…)" for hit in found[:SHOWN_MAX]]
    if review:
        lines.append(f"[용어 검토] {len(review)}건. 문맥을 보고 판단하라:")
        lines += [f"  - '{hit.word}' → {hit.hint}" for hit in review[:SHOWN_MAX]]
    if found or review:
        lines.append(f"용어집: {glossary}. 용어집에 없는 새 용어는 임의로 정하지 말고 사용자에게 묻는다.")
    return lines


def style_review_lines(hits, path: Path) -> list[str]:
    review = [hit for hit in hits if hit.level == "R"]
    return [f"{path.name}: '{hit.word}' → {hit.hint}   (…{hit.context}…)" for hit in review[:SHOWN_MAX]]


def style_lines(hits, path: Path) -> list[str]:
    lines: list[str] = []
    found = [hit for hit in hits if hit.level == "V"]
    if found:
        lines.append(f"[문체 위반] {path.name}의 방금 쓴 줄에 보고서·논문 문체 위반 {len(found)}건. 바로 고쳐라:")
        lines += [f"  - '{hit.word}' → {hit.hint}   (…{hit.context}…)" for hit in found[:SHOWN_MAX]]
    review = style_review_lines(hits, path)
    if review:
        lines.append(f"[문체 검토] {len(review)}건. 문맥을 보고 판단하라(근거가 있거나 자연스러우면 둔다):")
        lines += [f"  - {item}" for item in review]
    return lines
