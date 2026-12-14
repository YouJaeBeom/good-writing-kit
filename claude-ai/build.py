#!/usr/bin/env python3
"""claude.ai(웹, 데스크톱 앱, 모바일)용 글쓰기 기준을 writing-guard 규칙에서 만든다.

  python3 claude-ai/build.py

만드는 것
  claude-ai/personal-preferences.txt  claude.ai 설정의 개인 설정(personal preferences)에 붙여 넣을 채팅 기준.
                                      rules/chat-rules.md에서 훅 안내를 뺀 것이다.
  claude-ai/good-writing/SKILL.md     보고서·논문·제안서 기준 스킬. rules/doc-rules.md에서 훅 설명을 빼고
                                      스스로 점검하는 절차를 붙인 것이다.
  claude-ai/good-writing.zip          claude.ai에 올릴 스킬 묶음.

claude.ai에 올린 스킬은 Claude Code로도 동기화된다. Claude Code에서는 writing-guard가 같은 일을 하므로
스킬 설명과 본문 첫머리에 "Claude Code에서는 쓰지 않는다"를 넣어 겹치지 않게 한다.
규칙을 고치면 이 스크립트를 다시 돌려 claude.ai 쪽도 맞춘다.
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
RULES = HERE.parent / "plugins" / "writing-guard" / "rules"
SKILL_DIR = HERE / "good-writing"

# 훅·스킬처럼 claude.ai에 없는 것을 설명하는 절
DROP_SECTIONS = ("## 훅이 하는 일", "## 우선순위")

PREFERENCES_TAIL = """
보고서·논문·제안서를 쓰거나 고칠 때는 good-writing 스킬의 기준을 따른다. 이 기준(해요체, 불릿, 짧은 문장)은 그 문서 본문에 적용하지 않는다.
"""

SKILL_HEAD = """---
name: good-writing
description: 보고서·논문·제안서(연구계획서) 기준. claude.ai 채팅과 데스크톱·모바일 앱 전용이다. Claude Code에서는 writing-guard 플러그인(doc-start, academic-style, term-unify)이 같은 일을 하므로 이 스킬을 쓰지 않는다. 사용자가 보고서·논문·제안서를 올리거나 붙여 넣고 문장 수정, 윤문, 논리 수정, 초안 작성, 용어 통일을 요청할 때 먼저 읽는다. 종결 방식, 한자어 격식 어휘, 근거 없는 강조, 흐린 비유, 모호한 명사 나열, 도메인에서 쓰지 않는 동사, 용어 표기 기준과 보내기 전 점검표를 담는다.
---

# 보고서·논문 작성 기준

Claude Code에서 writing-guard 플러그인이 켜져 있으면 이 스킬을 쓰지 않는다. 그쪽 기준과 훅을 따른다.

claude.ai에는 훅이 없다. 아래 기준을 Claude가 글을 내보내기 전에 직접 점검한다. 채팅 말투(해요체, 불릿, 짧은 문장)는 개인 설정을 따르고, 문서 문장(수정안, 초안)은 이 기준을 따른다.
"""

SKILL_TAIL = """
## 보내기 전 점검

문서 문장을 내보내기 직전에 확인한다. 걸리면 그 문장을 고친 뒤 보낸다.

1. 문서의 종결 방식(논문 ~다, 제안서 ~함·~임)과 다른 문장이 섞였는가?
2. 위 목록의 동사(센다, 돌린다, 모은다, 만든다 등)나 구어(잰다, 따져 본다, 근데)가 있는가?
3. 근거 없는 강조, 흐린 비유, 헤지 연쇄, 출처 없는 단정이 있는가?
4. '의'가 세 번 이상 이어지거나 관계가 모호한 명사 나열이 있는가?
5. 같은 개념을 두 표기로 썼는가? 사실, 수치, 인용, 고유명사를 바꿨는가?

수정안은 채팅에 원문과 함께 인용 블록(`>`)으로 보여 준다. 사용자가 직접 쓴 글은 요청 범위를 넘겨 다시 쓰지 않는다.
"""


def drop_sections(text: str) -> str:
    """'## 제목'으로 시작하는 절 가운데 claude.ai에 해당하지 않는 절을 뺀다."""
    parts = re.split(r"(?m)^(?=## )", text)
    return "".join(part for part in parts if not part.startswith(DROP_SECTIONS))


# Claude Code의 프로젝트 개념을 claude.ai에 맞게 바꾼다
WEB_WORDS = (("프로젝트 용어집", "사용자가 준 용어집"), ("문서 본문, 코드, 커밋 메시지", "문서 본문과 코드"))


def body_of(rules: str) -> str:
    """첫 제목과 훅 안내 괄호 문단을 뺀 본문."""
    lines = rules.splitlines()
    body = [line for line in lines[1:] if not (line.startswith("(writing-guard") and line.endswith(")"))]
    text = drop_sections("\n".join(body)).strip() + "\n"
    for old, new in WEB_WORDS:
        text = text.replace(old, new)
    return text


def doc_body(rules: str) -> str:
    """보고서·논문 기준에서 Claude Code 전용 대상(설정 파일 선언)과 스킬 이름을 claude.ai에 맞게 바꾼다."""
    body = body_of(rules)
    body = "\n".join(line for line in body.splitlines() if "writing-guard.json" not in line)
    body = body.replace("## 대상\n\n", "## 대상\n\n- 사용자가 보고서·논문·제안서라고 밝힌 글(올린 파일, 붙여 넣은 글 모두)\n", 1)
    return body.replace("해라체 문장이 섞이면 훅이 알린다.", "해라체 문장을 섞지 않는다.")


def build() -> list[Path]:
    chat = (RULES / "chat-rules.md").read_text(encoding="utf-8")
    doc = (RULES / "doc-rules.md").read_text(encoding="utf-8")
    preferences = HERE / "personal-preferences.txt"
    preferences.write_text(body_of(chat).strip() + "\n" + PREFERENCES_TAIL, encoding="utf-8")
    SKILL_DIR.mkdir(exist_ok=True)
    skill = SKILL_DIR / "SKILL.md"
    skill.write_text(SKILL_HEAD + "\n" + doc_body(doc).strip() + "\n" + SKILL_TAIL, encoding="utf-8")
    archive = HERE / "good-writing.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(skill, "good-writing/SKILL.md")
    return [preferences, skill, archive]


if __name__ == "__main__":
    for path in build():
        print(f"만듦: {path.relative_to(HERE.parent)} ({path.stat().st_size} bytes)")
