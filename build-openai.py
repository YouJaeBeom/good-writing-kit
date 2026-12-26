#!/usr/bin/env python3
"""Build the ChatGPT plugin from the writing-guard rules."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "claude-ai"))

from build import RULES, SKILL_TAIL, body_of, doc_body  # noqa: E402

OUTPUT = ROOT / "chatgpt"
MANIFEST = {
    "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
    "name": "good-writing-kit",
    "version": "1.1.0",
    "description": "한국어 채팅 답변을 다듬고 논문·보고서·연구계획서의 문체와 용어를 점검합니다.",
    "author": {
        "name": "YouJaeBeom",
        "url": "https://github.com/YouJaeBeom",
    },
    "homepage": "https://github.com/YouJaeBeom/good-writing-kit",
    "repository": "https://github.com/YouJaeBeom/good-writing-kit",
    "license": "MIT",
    "extensions": {
        "com.openai": {
            "interface": {
                "displayName": "Good Writing Kit",
                "shortDescription": "한국어 채팅과 연구 문서 문체 점검",
                "longDescription": "한국어 답변은 결론부터 읽기 쉽게 쓰고, 논문·보고서·연구계획서는 문서의 종결 방식과 학술 어휘를 유지하며 다듬습니다.",
                "developerName": "YouJaeBeom",
                "category": "Productivity",
                "websiteURL": "https://github.com/YouJaeBeom/good-writing-kit",
            }
        }
    },
}

CHAT_DESCRIPTION = "한국어 채팅 답변, 설명, 진행 보고의 문체를 다듬는다. 답변을 쉽게 설명하거나 채팅 말투를 정리해 달라는 요청에 사용한다."
DOC_DESCRIPTION = "한국어 논문·보고서·연구계획서를 작성하거나 윤문할 때 사용한다. 문서별 종결 방식과 학술 어휘를 유지하며, 의미·수치·인용을 보존하고 용어 표기를 통일한다."
CHAT_SCOPE = (
    "아래 기준은 채팅 답변과 설명에 적용한다. 논문·보고서·제안서의 본문은 "
    "문서 종류에 맞는 종결 방식과 학술 어휘를 사용한다."
)
DOC_SCOPE = (
    "사용자가 붙여 넣거나 올린 문서에 적용한다. 초안을 쓸 때는 문서 종류를 확인하고, "
    "기존 글을 고칠 때는 요청한 범위와 원문의 사실·수치·인용을 지킨다. "
    "용어집이 있으면 우선 적용한다. 확정 표기가 없고 의미가 달라질 수 있으면 후보를 제시한다."
)


def skill(name: str, description: str, body: str) -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\n\n{body}"


def build() -> Path:
    chat = body_of((RULES / "chat-rules.md").read_text(encoding="utf-8"))
    doc = doc_body((RULES / "doc-rules.md").read_text(encoding="utf-8"))
    chat_body = f"# 채팅 답변 기준\n\n{CHAT_SCOPE}\n\n{chat}"
    doc_body_text = f"# 보고서·논문 작성 기준\n\n{DOC_SCOPE}\n\n{doc.rstrip()}\n{SKILL_TAIL}"
    contents = {
        "plugin.json": json.dumps(MANIFEST, ensure_ascii=False, indent=2) + "\n",
        "skills/chat-style/SKILL.md": skill("chat-style", CHAT_DESCRIPTION, chat_body),
        "skills/academic-style/SKILL.md": skill("academic-style", DOC_DESCRIPTION, doc_body_text),
        "LICENSE": (ROOT / "LICENSE").read_text(encoding="utf-8"),
    }
    OUTPUT.mkdir(exist_ok=True)
    archive = OUTPUT / "good-writing-kit.zip"
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as bundle:
        for name, data in contents.items():
            bundle.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
    instructions = (RULES / "account.txt").read_text(encoding="utf-8")
    if len(instructions) > 1500:
        raise ValueError("Shorten the account instructions to 1500 characters or fewer")
    (OUTPUT / "custom-instructions.txt").write_text(instructions, encoding="utf-8")
    (OUTPUT / "project-instructions.md").write_text(f"{chat_body}\n{doc_body_text}", encoding="utf-8")
    return archive


if __name__ == "__main__":
    print(build().relative_to(ROOT))
