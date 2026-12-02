#!/usr/bin/env python3
"""good-writing-kit의 글쓰기 점검 훅. 플러그인 hooks/hooks.json에서 서브커맨드로 호출한다.

  session-start  SessionStart: 플러그인의 rules/writing-rules.md(글쓰기 규칙)를 세션 맥락에 넣는다.
                 ~/.claude/CLAUDE.md에 같은 규칙이 이미 있으면 겹치지 않게 건너뛴다.

  prompt      UserPromptSubmit: 세션 첫 턴에 설명 기준을 한 번 알린다. 직전 응답의 채팅 답변·문서 점검 결과가
              있으면 함께 알린다. 프로젝트 문서의 본문 스냅숏을 찍는다(doc_scan.py). "그대로 써줘",
              "원문 유지" 같은 요청이 있으면 그 턴의 문서 점검을 끈다.
  post-edit   PostToolUse(Edit|Write|MultiEdit): 문서 파일(.md .tex .txt 등)에 새로 쓴 분량을 누적하고,
              새로 쓴 줄을 보고서·논문 문체(style_check.py)와 프로젝트 용어집으로 점검한다.
  post-skill  PostToolUse(Skill): 문체 점검 스킬(academic-style, humanize-scan, humanize-korean, humanizer)이
              실행되면 그 언어의 누적분을 점검한 것으로 기록한다.
  stop        Stop: Edit/Write를 거치지 않고 바뀐 문서(스크립트로 고친 .hwpx .docx 등)를 스냅숏과 비교해 같은
              점검을 한다. 기준(국문 300자, 영문 60단어)을 넘긴 글이 점검 없이 남았거나, 문체 위반·용어 위반이
              고쳐지지 않았으면 응답 종료를 막는다. 두 번까지만 막고 세 번째는 사용자에게 알리고 통과시킨다.
              채팅 답변은 정규식으로 점검해(chat_check.py) 결과를 다음 턴에 넘긴다.

끄는 법
  ~/.claude/writing-guard.off            훅 전체를 끈다.
  ~/.claude/writing-guard-reminder.off   설명 기준 안내만 끈다.
  ~/.claude/writing-guard-chat.off       채팅 답변 점검만 끈다.
  ~/.claude/writing-guard-known-terms.txt  약어로 보지 않을 이름(프로젝트·학회 이름 등)을 공백으로 나열한다.
  <프로젝트>/.claude/writing-guard.json  {"humanize": false}, {"style": false}, {"profile": "academic"},
                                         {"exclude": ["drafts/**"]}로 프로젝트 단위 조정.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import signal
import sys
import time
import traceback
from contextlib import contextmanager
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import doc_scan  # noqa: E402
from doc_check import (  # noqa: E402
    SHOWN_MAX,
    DocCheck,
    Written,
    check_blocks,
    is_violation,
    style_lines,
    style_review_lines,
    term_lines,
)
import office  # noqa: E402
from chat_check import find_issues, read_transcript  # noqa: E402
from prose import added_blocks, extract, is_prose_path, read_prose  # noqa: E402
from term_rules import collapse, find_project  # noqa: E402

CLAUDE_HOME = Path.home() / ".claude"
RULES_FILE = Path(__file__).resolve().parent.parent / "rules" / "writing-rules.md"
USER_CLAUDE_MD = CLAUDE_HOME / "CLAUDE.md"
STATE_DIR = CLAUDE_HOME / "state" / "writing-guard"
OFF_SWITCH = CLAUDE_HOME / "writing-guard.off"
REMINDER_OFF = CLAUDE_HOME / "writing-guard-reminder.off"
CHAT_OFF = CLAUDE_HOME / "writing-guard-chat.off"
KNOWN_TERMS = CLAUDE_HOME / "writing-guard-known-terms.txt"

KO_CHAR_LIMIT = 300  # 국문 한 문단
EN_WORD_LIMIT = 60  # 영문 한 문단
MAX_BLOCKS = 2
TIME_LIMIT_SECONDS = 15  # hooks.json의 훅 timeout(20초)보다 먼저 스스로 멈춘다
STALE_SECONDS = 3 * 24 * 3600

EN_SKILLS = frozenset({"humanizer"})
KO_SKILLS = frozenset({"academic-style", "humanize-scan", "humanize-korean", "humanize", "humanize-redo"})

# 글을 손대지 말라는 명시적 요청만 잡는다. "그대로 둬", "그대로 쓰고", "as is"처럼 흔한 말은 넣지 않는다.
# 따옴표로 감싼 인용("원문 유지"라고 하면…)은 skip_requested()에서 뺀다.
SKIP_REQUEST = re.compile(
    r"그대로\s*(?:써\s*(?:줘|주세요|주라|달라)|옮겨\s*(?:줘|주세요))|원문\s*(?:유지|그대로)|윤문\s*(?:하지|말|없이|생략|빼)"
    r"|(?:AI\s*말투|문체)\s*점검\s*(?:생략|하지\s*마|빼)|humaniz\w*\s*(?:하지|말|생략|빼|skip)"
    r"|\b(?:don'?t|do\s+not|no|skip)\s+humaniz",
    re.I,
)

REMINDER = (
    "[설명 기준] 사용자가 이 대화에서 먼저 쓰지 않은 약어와 내부 라벨(버전명, 단계 번호, 임시로 붙인 이름)은 "
    "처음 나올 때 풀어 쓴다. 용어는 프로젝트 문서와 사용자가 쓰는 도메인 용어를 따르고 새 이름을 만들지 않는다. "
    "앞에서 나온 대상은 '그거', '위 2번' 대신 이름과 한 줄 설명으로 가리킨다. 자세한 기준은 clear-explain 스킬."
)
FEEDBACK_HEAD = "[지난 답변 점검] 직전 채팅 답변에서 다음이 보였다. 이번 답변부터 고친다:"
DOC_FEEDBACK_HEAD = "[지난 응답 문서 점검] 직전 응답에서 고친 문서에 문맥을 보고 판단할 곳이 있다. 그 문서를 다시 다룰 때 검토한다:"
SKIP_NOTE = "이번 요청은 원문 유지 요청으로 보고 문서 점검을 건너뛴다."
GLOSSARY_NOTE = (
    "이 프로젝트 용어집: {path}. 답변에서도 이 표기를 쓰고, 용어집에 없는 새 용어는 임의로 정하지 말고 사용자에게 묻는다."
)
SKILL_GUIDE = {
    "academic": "보고서·논문은 academic-style",
    "ko": "국문은 humanize-scan(손볼 곳이 많다고 나오면 humanize-korean)",
    "en": "영문은 humanizer",
}
INSTRUCTION = (
    "[문체 점검 필요] 이번 응답에서 문서({files})에 새로 쓴 글이 기준(국문 {ko_limit}자, 영문 {en_limit}단어)을 "
    "넘었다(국문 {ko}자, 영문 {en}단어). 응답을 끝내기 전에 {skills} 스킬로 점검하고 고친 글을 문서에 반영하라. "
    "프로젝트 문체 규칙(프로젝트 CLAUDE.md, check_style.py 등)이 스킬보다 우선하고, 사실·수치·인용·고유명사·"
    "LaTeX 명령·코드는 바꾸지 않는다. 점검 없이 끝내면 Stop 훅이 막는다."
)
BLOCK_HUMANIZE = (
    "문서({files})에 국문 {ko}자, 영문 {en}단어를 새로 썼지만 문체 점검이 실행되지 않았다. "
    "{skills} 스킬로 점검하고 고친 글을 문서에 반영하라. 사용자가 원문 유지나 점검 생략을 명시적으로 요청한 경우에만 "
    "그 사실을 밝히고 종료하라."
)
BLOCK_TERMS = (
    "방금 고친 줄에 프로젝트 용어집({glossary})과 다른 표기가 남아 있다: {spots}. 확정 표기로 고친 뒤 종료하라. "
    "확정 표기가 문맥에 맞지 않으면 바꾸지 말고 사용자에게 알린다."
)
BLOCK_STYLE = (
    "방금 쓴 글에 보고서·논문 문체 위반이 남아 있다: {spots}. 고친 뒤 종료하라. "
    "인용문이거나 원문 그대로 두어야 하는 표현이면 바꾸지 말고 그 사실을 사용자에게 알린다."
)


@dataclass(frozen=True)
class State:
    """세션별 상태. 점검할 것이 없으면 응답이 끝날 때 비우므로 사실상 한 응답 동안의 누적이다.

    ko_chars, en_words: Edit/Write로 새로 쓴 분량. scan_counts: Stop에서 스냅숏과 비교해 센 (파일, 국문, 영문).
    files: 그 글이 들어간 파일. checked_files: 이번 턴에 스킬 점검을 마친 파일(교정본 반영을 다시 세지 않는다).
    edited_files: 이번 턴에 Edit/Write로 점검한 파일(Stop의 스냅숏 비교에서 뺀다).
    term_open: 아직 고쳐지지 않은 용어 위반 (파일, 문맥). style_open: 아직 고쳐지지 않은 문체 위반 (파일, 문맥, 설명).
    academic: 보고서·논문 문서에 쓴 글이 있는지. 점검 스킬 안내에 academic-style을 넣는다.
    skill_times: 이번 턴에 점검 스킬을 실행한 (언어, 시각). 스크립트로 고친 문서는 Stop에서야 보이므로,
    문서 수정 시각이 스킬 실행 시각보다 이르면 점검을 마친 것으로 본다.
    """

    ko_chars: int = 0
    en_words: int = 0
    blocks: int = 0
    notified: bool = False
    skip_turn: bool = False
    academic: bool = False
    files: tuple[str, ...] = ()
    checked_files: tuple[str, ...] = ()
    edited_files: tuple[str, ...] = ()
    scan_counts: tuple[tuple[str, int, int], ...] = ()
    term_open: tuple[tuple[str, str], ...] = ()
    style_open: tuple[tuple[str, str, str], ...] = ()
    glossaries: tuple[str, ...] = ()
    skill_times: tuple[tuple[str, float], ...] = ()

    def skill_time(self, lang: str) -> float:
        return max((t for name, t in self.skill_times if name == lang), default=0.0)

    def total(self) -> tuple[int, int]:
        return (
            self.ko_chars + sum(ko for _f, ko, _en in self.scan_counts),
            self.en_words + sum(en for _f, _ko, en in self.scan_counts),
        )

    def pending_languages(self) -> tuple[str, ...]:
        ko, en = self.total()
        langs = []
        if ko >= KO_CHAR_LIMIT:
            langs.append("ko")
        if en >= EN_WORD_LIMIT:
            langs.append("en")
        return tuple(langs)

    def file_names(self) -> str:
        return ", ".join(Path(file).name for file in self.files)


TUPLE_FIELDS = ("files", "checked_files", "edited_files", "glossaries")
NESTED_FIELDS = ("scan_counts", "term_open", "style_open", "skill_times")


class HookTimeout(BaseException):
    """훅 시간 제한. OSError를 잡는 곳에 삼켜지지 않도록 BaseException에서 바로 파생한다."""


def read_payload() -> dict:
    raw = sys.stdin.read()
    return json.loads(raw) if raw.strip() else {}


def emit(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False))


def context_output(event: str, lines: list[str]) -> None:
    if lines:
        emit({"hookSpecificOutput": {"hookEventName": event, "additionalContext": "\n".join(lines)}})


def session_key(payload: dict) -> str:
    return re.sub(r"[^\w.-]", "_", str(payload.get("session_id") or "nosession"))


def snap_dir(payload: dict) -> Path:
    return STATE_DIR / f"{session_key(payload)}.snap"


@contextmanager
def locked_state(payload: dict):
    """세션 상태 파일을 잠근 채 (경로, 현재 상태)를 넘긴다. 병렬 Edit 훅이 서로 덮어쓰지 않게 한다."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    key = session_key(payload)
    path = STATE_DIR / f"{key}.json"
    with open(STATE_DIR / f"{key}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield path, load_state(path)


def load_state(path: Path) -> State | None:
    """상태를 읽는다. 시간 초과로 쓰다 만 파일처럼 읽을 수 없으면 지우고 새로 시작한다."""
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        known = {f.name for f in fields(State)}
        data = {k: v for k, v in data.items() if k in known}
        for name in TUPLE_FIELDS:
            data[name] = tuple(data.get(name, ()))
        for name in NESTED_FIELDS:
            data[name] = tuple(tuple(item) for item in data.get(name, ()))
        return State(**data)
    except (ValueError, TypeError, AttributeError) as exc:
        print(f"writing-guard: 손상된 상태 파일을 지움 {path}: {exc!r}", file=sys.stderr)
        path.unlink(missing_ok=True)
        return None


def save_state(path: Path, state: State) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(state), ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def drop_state(path: Path) -> None:
    path.unlink(missing_ok=True)  # 잠금 파일은 다른 훅이 기다리고 있을 수 있어 남기고, prune_stale이 지운다


def prune_stale() -> None:
    if not STATE_DIR.exists():
        return
    cutoff = time.time() - STALE_SECONDS
    for old in STATE_DIR.iterdir():
        try:
            if old.stat().st_mtime >= cutoff:
                continue
            if old.is_dir():
                shutil.rmtree(old, ignore_errors=True)
            else:
                old.unlink(missing_ok=True)
        except OSError:
            continue  # 다른 세션이 방금 지운 파일


def skip_requested(prompt: str) -> bool:
    """원문 유지 요청이 있는지. 따옴표로 감싼 인용은 요청으로 보지 않는다."""
    quotes = "\"'“”‘’「」`"
    for match in SKIP_REQUEST.finditer(prompt):
        before = prompt[match.start() - 1] if match.start() else ""
        after = prompt[match.end() : match.end() + 4]
        if (before and before in quotes) or any(q in after for q in quotes):
            continue
        return True
    return False


def chat_path(state_path: Path) -> Path:
    return state_path.with_suffix(".chat.json")


def load_chat(path: Path) -> dict:
    """세션 내내 유지하는 상태(턴 수, 턴 시작 시각, 다음 턴에 알릴 결과)."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except ValueError:
        path.unlink(missing_ok=True)
        return {}


def save_chat(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".chattmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def known_terms() -> str:
    if not KNOWN_TERMS.exists():
        return ""
    lines = KNOWN_TERMS.read_text(encoding="utf-8", errors="replace").splitlines()
    return " ".join(line.split("#", 1)[0] for line in lines)


def skills_for(langs: tuple[str, ...], academic: bool) -> str:
    guides = []
    for lang in langs:
        if lang == "ko" and academic:
            guides.append(SKILL_GUIDE["academic"])
        guides.append(SKILL_GUIDE[lang])
    return ", ".join(guides)


def safe_project(start: Path, warnings: list[str]):
    """프로젝트 설정을 찾는다. 설정 파일이 깨졌으면 경고만 남기고 프로젝트가 없는 것으로 본다."""
    try:
        return find_project(start)
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        warnings.append(f"[writing-guard] 프로젝트 설정(.claude/writing-guard.json)을 읽지 못해 무시한다: {exc}")
        return None


def scan_root(payload: dict, warnings: list[str]):
    """(훑을 폴더, 프로젝트 설정). 훑지 않을 곳이면 폴더가 None이다."""
    cwd = payload.get("cwd")
    project = safe_project(Path(cwd), warnings) if cwd else None
    root = doc_scan.project_root(cwd, Path.home(), project.root if project else None)
    return root, project


# ---------------------------------------------------------------- session-start


def on_session_start(_payload: dict) -> None:
    if not RULES_FILE.exists():
        return
    rules = RULES_FILE.read_text(encoding="utf-8")
    first_heading = next((line for line in rules.splitlines() if line.startswith("# ")), "")
    if first_heading and USER_CLAUDE_MD.exists() and first_heading in USER_CLAUDE_MD.read_text(encoding="utf-8"):
        return  # 사용자가 CLAUDE.md에 같은 규칙을 이미 두었다
    context_output("SessionStart", [rules])


# ---------------------------------------------------------------- prompt


def take_snapshots(payload: dict, lines: list[str]) -> None:
    root, project = scan_root(payload, lines)
    if root is None:
        return
    lines += doc_scan.take(snap_dir(payload), root, project.excludes if project else None)


def on_prompt(payload: dict) -> None:
    prune_stale()
    skip = skip_requested(str(payload.get("prompt", "")))
    with locked_state(payload) as (path, state):
        if state is not None or skip:
            fresh = replace(
                state or State(),
                skip_turn=skip,
                blocks=0,
                notified=False,
                checked_files=(),
                edited_files=(),
                scan_counts=(),
                skill_times=(),
            )
            save_state(path, fresh)
        chat = load_chat(chat_path(path))
        turns = int(chat.get("turns", 0)) + 1
        feedback = [str(item) for item in chat.get("feedback", [])]
        doc_feedback = [str(item) for item in chat.get("doc_feedback", [])]
        save_chat(chat_path(path), {"turns": turns, "turn_start": time.time(), "feedback": [], "doc_feedback": []})
    lines: list[str] = []
    if not REMINDER_OFF.exists() and (turns == 1 or feedback):
        lines.append(REMINDER)
        project = safe_project(Path(payload.get("cwd") or "."), lines)
        if project and project.glossary and project.glossary.exists():
            lines.append(GLOSSARY_NOTE.format(path=project.glossary))
    if feedback:
        lines += [FEEDBACK_HEAD, *(f"  - {item}" for item in feedback)]
    if doc_feedback:
        lines += [DOC_FEEDBACK_HEAD, *(f"  - {item}" for item in doc_feedback)]
    if skip:
        lines.append(SKIP_NOTE)
    take_snapshots(payload, lines)
    context_output("UserPromptSubmit", lines)


# ---------------------------------------------------------------- 공통 점검


def merge(state: State, path: Path, result: DocCheck, glossary: str | None) -> State:
    """점검 결과를 상태에 더한다. 분량은 ko_chars/en_words에 누적한다."""
    terms = tuple((str(path), hit.context) for hit in result.term_hits if is_violation(hit.level))
    styles = tuple((str(path), hit.context, f"'{hit.word}' → {hit.hint}") for hit in result.style_hits if hit.level == "V")
    return replace(
        state,
        ko_chars=state.ko_chars + result.ko,
        en_words=state.en_words + result.en,
        academic=state.academic or result.academic,
        files=tuple(dict.fromkeys((*state.files, str(path)))) if (result.ko or result.en) else state.files,
        term_open=tuple(dict.fromkeys((*state.term_open, *terms))),
        style_open=tuple(dict.fromkeys((*state.style_open, *styles))),
        glossaries=tuple(dict.fromkeys((*state.glossaries, glossary))) if terms and glossary else state.glossaries,
    )


# ---------------------------------------------------------------- post-edit


def before_after(tool_name: str, tool_input: dict, tool_response: dict) -> tuple[str, str]:
    if tool_name == "Edit":
        return tool_input.get("old_string", ""), tool_input.get("new_string", "")
    if tool_name == "MultiEdit":
        edits = tool_input.get("edits", [])
        return (
            "\n".join(edit.get("old_string", "") for edit in edits),
            "\n".join(edit.get("new_string", "") for edit in edits),
        )
    original = tool_response.get("originalFile") if isinstance(tool_response, dict) else None
    return (original if isinstance(original, str) else ""), tool_input.get("content", "")


def target_path(payload: dict) -> Path | None:
    tool_input = payload.get("tool_input", {})
    response = payload.get("tool_response") if isinstance(payload.get("tool_response"), dict) else {}
    raw = tool_input.get("file_path") or response.get("filePath")
    if not raw:
        return None
    path = Path(raw)
    return (path if path.is_absolute() else Path(payload.get("cwd") or ".") / path).resolve()


def file_text(path: Path, fallback: str) -> str:
    try:
        return read_prose(path)
    except (OSError, ValueError):
        return fallback


def edit_written(path: Path, old: str, new: str) -> Written:
    """Edit/Write 한 번으로 바뀐 글. .tex는 용어 점검용으로 LaTeX 명령을 남긴 산문을 따로 비교한다."""
    old_prose, new_prose = extract(old, path.suffix), extract(new, path.suffix)
    blocks = added_blocks(old_prose, new_prose)
    term = (blocks, old_prose, new_prose)
    if path.suffix.lower() == ".tex":
        term_old, term_new = extract(old, path.suffix, keep_commands=True), extract(new, path.suffix, keep_commands=True)
        term = (added_blocks(term_old, term_new), term_old, term_new)
    return Written(path, blocks, old_prose, new_prose, file_text(path, new_prose), *term)


def instruction(state: State) -> str:
    ko, en = state.total()
    return INSTRUCTION.format(
        files=state.file_names(),
        ko_limit=KO_CHAR_LIMIT,
        en_limit=EN_WORD_LIMIT,
        ko=ko,
        en=en,
        skills=skills_for(state.pending_languages(), state.academic),
    )


def on_post_edit(payload: dict) -> None:
    path = target_path(payload)
    if path is None or office.is_office(path) or not is_prose_path(path):
        return  # 한글·워드 문서는 Stop에서 스냅숏과 비교한다
    warnings: list[str] = []
    project = safe_project(path, warnings)
    if project and project.excludes(path):
        return
    tool_input, response = payload.get("tool_input") or {}, payload.get("tool_response") or {}
    old, new = before_after(payload.get("tool_name", ""), tool_input, response)
    written = edit_written(path, old or "", new or "")
    if not written.blocks and not written.term_blocks:
        context_output("PostToolUse", warnings)
        return
    with locked_state(payload) as (state_path, prev):
        state = prev or State()
        if state.skip_turn:
            context_output("PostToolUse", warnings)
            return
        result = check_blocks(written, project, warnings, counted=str(path) not in state.checked_files)
        glossary = project.glossary if project and project.glossary and project.glossary.exists() else None
        state = merge(state, path, result, str(glossary) if glossary else None)
        state = replace(state, edited_files=tuple(dict.fromkeys((*state.edited_files, str(path)))))
        lines = warnings + (term_lines(result.term_hits, path, glossary) if result.term_hits and glossary else [])
        lines += style_lines(result.style_hits, path)
        if state.pending_languages() and not state.notified:
            lines.append(instruction(state))
            state = replace(state, notified=True)
        save_state(state_path, state)
    context_output("PostToolUse", lines)


# ---------------------------------------------------------------- post-skill


def on_post_skill(payload: dict) -> None:
    skill = str(payload.get("tool_input", {}).get("skill", "")).split(":")[-1]
    if skill not in EN_SKILLS | KO_SKILLS:
        return
    lang = "en" if skill in EN_SKILLS else "ko"
    with locked_state(payload) as (path, prev):
        state = prev or State()  # 스크립트로 고친 문서는 Stop 전까지 상태가 없을 수 있다
        if lang == "en":
            counts = tuple((f, ko, 0) for f, ko, _en in state.scan_counts)
            state = replace(state, en_words=0, scan_counts=counts)
        else:
            counts = tuple((f, 0, en) for f, _ko, en in state.scan_counts)
            state = replace(state, ko_chars=0, scan_counts=counts)
        checked = tuple(dict.fromkeys((*state.checked_files, *state.files)))
        files = () if not state.pending_languages() else state.files
        times = (*state.skill_times, (lang, time.time()))
        save_state(path, replace(state, files=files, checked_files=checked, notified=False, skill_times=times))


# ---------------------------------------------------------------- stop


def still_open(items: tuple, keep_commands: bool) -> tuple:
    """고쳐지지 않고 파일에 그대로 남은 항목만 돌려준다. 항목의 앞 두 값은 (파일, 문맥)이다."""
    cache: dict[str, str] = {}
    remaining = []
    for item in items:
        file, context = item[0], item[1]
        if file not in cache:
            target = Path(file)
            try:
                text = read_prose(target, keep_commands=keep_commands) if target.exists() else ""
            except (OSError, ValueError):
                text = ""
            cache[file] = collapse(text)
        if context in cache[file]:
            remaining.append(item)
    return tuple(remaining)


@dataclass(frozen=True)
class Scan:
    """응답 종료 때 스냅숏과 비교한 결과."""

    state: State
    review: list
    warnings: list
    paths: list  # 이번에 점검한 문서. 응답을 끝낼 때 이 문서의 스냅숏을 갱신한다
    root: Path | None


def mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return time.time()


def scan_changed(payload: dict, state: State, chat: dict) -> Scan:
    """Edit/Write를 거치지 않고 바뀐 문서를 점검한다.

    분량은 파일마다 스냅숏 대비 값으로 덮어쓴다. 같은 턴에 Stop이 여러 번 돌아도 두 번 세지 않는다.
    문서를 마지막으로 고친 뒤에 점검 스킬을 실행했으면 그 언어의 분량은 세지 않는다.
    """
    warnings: list[str] = []
    root, project = scan_root(payload, warnings)
    if root is None:
        return Scan(state, [], warnings, [], None)
    turn_start = float(chat.get("turn_start") or time.time())
    excluded = project.excludes if project else None
    found, scan_warnings = doc_scan.changes(snap_dir(payload), root, turn_start, set(state.edited_files), excluded)
    warnings += scan_warnings
    review: list[str] = []
    counts = {f: (ko, en) for f, ko, en in state.scan_counts}
    for change in found:
        doc_project = safe_project(change.path, warnings)
        blocks = added_blocks(change.old, change.new)
        written = Written(change.path, blocks, change.old, change.new, change.new, blocks, change.old, change.new)
        result = check_blocks(written, doc_project, warnings, counted=str(change.path) not in state.checked_files)
        modified = mtime(change.path)
        ko = 0 if state.skill_time("ko") >= modified else result.ko
        en = 0 if state.skill_time("en") >= modified else result.en
        counts[str(change.path)] = (ko, en)
        glossary = str(doc_project.glossary) if doc_project and doc_project.glossary else None
        state = merge(state, change.path, replace(result, ko=0, en=0), glossary)
        if ko or en:
            state = replace(state, files=tuple(dict.fromkeys((*state.files, str(change.path)))))
        review += style_review_lines(result.style_hits, change.path)
    state = replace(state, scan_counts=tuple((f, ko, en) for f, (ko, en) in counts.items()))
    return Scan(state, review, warnings, [change.path for change in found], root)


def settle(payload: dict, scan: Scan, state: State) -> None:
    """응답을 끝내도록 통과시킬 때 점검한 문서의 스냅숏을 지금 본문으로 바꾼다.

    상태를 비운 뒤에도 같은 턴에 Stop이 다시 돌면(다른 훅이 막은 경우) 같은 글을 다시 세지 않게 한다.
    """
    if scan.root is None:
        return
    try:
        doc_scan.refresh(snap_dir(payload), [*scan.paths, *map(Path, state.edited_files)])
    except OSError as exc:
        print(f"writing-guard: 스냅숏 갱신 실패: {exc!r}", file=sys.stderr)


def record_chat_feedback(payload: dict, chat_file: Path) -> None:
    """방금 쓴 채팅 답변을 점검해 다음 턴에 알릴 결과를 저장한다. 응답 종료는 막지 않는다."""
    if CHAT_OFF.exists():
        return
    transcript = payload.get("transcript_path")
    reply, user_texts = "", []
    if transcript and Path(transcript).exists():
        reply, user_texts = read_transcript(Path(transcript))
    if not reply and isinstance(payload.get("last_assistant_message"), str):
        reply = payload["last_assistant_message"]
    issues = find_issues(reply, [*user_texts, known_terms()], cwd=str(payload.get("cwd") or ""))
    save_chat(chat_file, {**load_chat(chat_file), "feedback": issues})


def give_up_message(state: State, langs, open_terms, open_style) -> str:
    pending = []
    if langs:
        pending.append(f"문체 점검 미실행({skills_for(langs, state.academic)})")
    if open_style:
        pending.append(f"문체 위반 {len(open_style)}건 미수정")
    if open_terms:
        pending.append(f"용어 위반 {len(open_terms)}건 미수정")
    return (
        f"writing-guard: {', '.join(pending)} 상태로 종료합니다. "
        f"{MAX_BLOCKS}회 막았지만 해결되지 않았습니다 (대상: {state.file_names() or '위반이 남은 문서'})."
    )


def block_reasons(state: State, langs, open_terms, open_style, review: list[str]) -> str:
    reasons = []
    if open_style:
        spots = " / ".join(f"{Path(f).name}: {label} (…{ctx}…)" for f, ctx, label in open_style[:SHOWN_MAX])
        reasons.append(BLOCK_STYLE.format(spots=spots))
    if open_terms:
        spots = " / ".join(f"{Path(file).name}: …{ctx}…" for file, ctx in open_terms[:SHOWN_MAX])
        reasons.append(BLOCK_TERMS.format(glossary=", ".join(state.glossaries), spots=spots))
    if langs:
        ko, en = state.total()
        reasons.append(
            BLOCK_HUMANIZE.format(files=state.file_names(), ko=ko, en=en, skills=skills_for(langs, state.academic))
        )
    if review:
        reasons.append("문맥을 보고 판단할 곳(근거가 있거나 자연스러우면 둔다): " + " / ".join(review[:SHOWN_MAX]))
    return " ".join(reasons)


def on_stop(payload: dict) -> None:
    with locked_state(payload) as (path, prev):
        chat_file = chat_path(path)
        try:
            record_chat_feedback(payload, chat_file)
        except Exception as exc:  # 채팅 점검 실패가 문서 점검까지 막지 않게 한다. 원인은 로그로 남긴다
            traceback.print_exc(file=sys.stderr)
            print(f"writing-guard: 채팅 답변 점검 실패: {exc!r}", file=sys.stderr)
        state = prev or State()
        if state.skip_turn:
            drop_state(path)
            return
        scan = scan_changed(payload, state, load_chat(chat_file))
        state = scan.state
        for warning in scan.warnings:
            print(warning, file=sys.stderr)
        open_terms = still_open(state.term_open, keep_commands=True)
        open_style = still_open(state.style_open, keep_commands=False)
        langs = state.pending_languages()
        if not langs and not open_terms and not open_style:
            if scan.review:
                save_chat(chat_file, {**load_chat(chat_file), "doc_feedback": scan.review[:SHOWN_MAX]})
            settle(payload, scan, state)
            drop_state(path)
            return
        if state.blocks >= MAX_BLOCKS:
            settle(payload, scan, state)
            drop_state(path)
            emit({"systemMessage": give_up_message(state, langs, open_terms, open_style)})
            return
        save_state(path, replace(state, blocks=state.blocks + 1, term_open=open_terms, style_open=open_style))
    emit({"decision": "block", "reason": block_reasons(state, langs, open_terms, open_style, scan.review)})


HANDLERS = {
    "session-start": on_session_start,
    "prompt": on_prompt,
    "post-edit": on_post_edit,
    "post-skill": on_post_skill,
    "stop": on_stop,
}


def main(argv: list[str]) -> int:
    if OFF_SWITCH.exists():
        return 0
    command = argv[1] if len(argv) > 1 else ""
    handler = HANDLERS.get(command)
    if handler is None:
        print(f"usage: {Path(argv[0]).name} {{{'|'.join(HANDLERS)}}}", file=sys.stderr)
        return 1

    def give_up(_signum, _frame):
        raise HookTimeout(f"{TIME_LIMIT_SECONDS}초 안에 끝나지 않아 이번 점검을 건너뜀")

    signal.signal(signal.SIGALRM, give_up)
    signal.alarm(TIME_LIMIT_SECONDS)
    try:
        handler(read_payload())
    except HookTimeout as exc:
        emit({"systemMessage": f"writing-guard ({command}): {exc}"})
    except Exception as exc:  # 훅 오류로 작업을 멈추지 않되, 숨기지 않고 사용자에게 보인다
        traceback.print_exc(file=sys.stderr)
        emit({"systemMessage": f"writing-guard 오류 ({command}): {exc!r}"})
    finally:
        signal.alarm(0)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
