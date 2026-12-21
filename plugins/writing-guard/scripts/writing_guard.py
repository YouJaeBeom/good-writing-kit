#!/usr/bin/env python3
"""good-writing-kit의 글쓰기 점검 훅. 플러그인 hooks/hooks.json에서 서브커맨드로 호출한다.

채팅 답변과 문서 작업을 나눠 다룬다.
  채팅  세션 시작 때 rules/chat-rules.md를 넣고, 응답이 끝날 때 답변을 정규식으로 점검해 다음 턴에 알린다(막지 않음).
  문서  보고서·논문 문서를 처음 고칠 때 rules/doc-rules.md를 넣고, 새로 쓴 줄의 문체·용어 위반은 고칠 때까지 막는다.
윤문 스킬 실행은 강제하지 않는다.

  session-start  SessionStart: 채팅 기준(rules/chat-rules.md)을 세션 맥락에 넣는다.
                 ~/.claude/CLAUDE.md에 같은 규칙이 이미 있으면 겹치지 않게 건너뛴다.
  prompt      UserPromptSubmit: 직전 응답의 채팅 답변·문서 점검 결과를 알린다. 첫 턴에는 프로젝트 용어집 경로를
              알린다. 프로젝트 문서의 본문 스냅숏을 찍는다(doc_scan.py). "그대로 써줘", "원문 유지" 같은 요청이
              있으면 그 턴의 문서 점검을 끈다.
  post-edit   PostToolUse(Edit|Write|MultiEdit): 문서 파일(.md .tex .txt 등)에 새로 쓴 줄을 문체(style_check.py)와
              프로젝트 용어집으로 점검한다. 보고서·논문 문서면 그 세션에 처음 한 번 문서 기준을 넣는다.
  stop        Stop: Edit/Write를 거치지 않고 바뀐 문서(스크립트로 고친 .hwpx .docx 등)를 스냅숏과 비교해 같은
              점검을 한다. 문체 위반·용어 위반이 고쳐지지 않았으면 응답 종료를 막는다. 두 번까지만 막고 세 번째는
              사용자에게 알리고 통과시킨다. 채팅 답변은 정규식으로 점검해(chat_check.py) 결과를 다음 턴에 넘긴다.

끄는 법
  ~/.claude/writing-guard.off            훅 전체를 끈다.
  ~/.claude/writing-guard-chat.off       채팅 답변 점검만 끈다.
  ~/.claude/writing-guard-known-terms.txt  약어로 보지 않을 이름(프로젝트·학회 이름 등)을 공백으로 나열한다.
  <프로젝트>/.claude/writing-guard.json  {"style": false}, {"profile": "academic"}, {"exclude": ["drafts/**"]}로
                                         프로젝트 단위 조정.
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
from chat_check import ABBR, find_issues, read_transcript  # noqa: E402
from prose import added_blocks, extract, is_prose_path, read_prose  # noqa: E402
from term_rules import collapse, find_project  # noqa: E402

CLAUDE_HOME = Path.home() / ".claude"
RULES_DIR = Path(__file__).resolve().parent.parent / "rules"
CHAT_RULES = RULES_DIR / "chat-rules.md"
DOC_RULES = RULES_DIR / "doc-rules.md"
USER_CLAUDE_MD = CLAUDE_HOME / "CLAUDE.md"
STATE_DIR = CLAUDE_HOME / "state" / "writing-guard"
OFF_SWITCH = CLAUDE_HOME / "writing-guard.off"
CHAT_OFF = CLAUDE_HOME / "writing-guard-chat.off"
KNOWN_TERMS = CLAUDE_HOME / "writing-guard-known-terms.txt"
CODEX_MODE = False

MAX_BLOCKS = 2
TIME_LIMIT_SECONDS = 15  # hooks.json의 훅 timeout(20초)보다 먼저 스스로 멈춘다
STALE_SECONDS = 3 * 24 * 3600

# 글을 손대지 말라는 명시적 요청만 잡는다. "그대로 둬", "그대로 쓰고", "as is"처럼 흔한 말은 넣지 않는다.
# 따옴표로 감싼 인용("원문 유지"라고 하면…)은 skip_requested()에서 뺀다.
SKIP_REQUEST = re.compile(
    r"그대로\s*(?:써\s*(?:줘|주세요|주라|달라)|옮겨\s*(?:줘|주세요))|원문\s*(?:유지|그대로)|윤문\s*(?:하지|말|없이|생략|빼)"
    r"|(?:AI\s*말투|문체)\s*점검\s*(?:생략|하지\s*마|빼)|humaniz\w*\s*(?:하지|말|생략|빼|skip)"
    r"|\b(?:don'?t|do\s+not|no|skip)\s+humaniz",
    re.I,
)

FEEDBACK_HEAD = "[지난 답변 점검] 직전 채팅 답변에서 다음이 보였다. 이번 답변부터 고친다:"
DOC_FEEDBACK_HEAD = "[지난 응답 문서 점검] 직전 응답에서 고친 문서에 문맥을 보고 판단할 곳이 있다. 그 문서를 다시 다룰 때 검토한다:"
SKIP_NOTE = "이번 요청은 원문 유지 요청으로 보고 문서 점검을 건너뛴다."
DOC_MODE_NOTE = (
    "[문서 작업] 이 프로젝트의 문서 폴더: {dirs}. 이 폴더의 문서는 아래 보고서·논문 기준을 따르고, "
    "작업 방식(문장 수정, 논리 수정, 초안 작성)은 doc-start 스킬을 따른다."
)
DOC_TYPE_NAMES = {"paper": "논문", "report": "보고서", "proposal": "제안서"}
GLOSSARY_NOTE = (
    "이 프로젝트 용어집: {path}. 답변에서도 이 표기를 쓰고, 용어집에 없는 새 용어는 임의로 정하지 말고 사용자에게 묻는다."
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
    """한 응답 동안의 문서 점검 상태. 막을 것이 없으면 응답이 끝날 때 비운다.

    edited_files: 이번 턴에 Edit/Write로 점검한 파일(Stop의 스냅숏 비교에서 뺀다).
    term_open: 아직 고쳐지지 않은 용어 위반 (파일, 문맥). style_open: 아직 고쳐지지 않은 문체 위반 (파일, 문맥, 설명).
    """

    blocks: int = 0
    skip_turn: bool = False
    edited_files: tuple[str, ...] = ()
    term_open: tuple[tuple[str, str], ...] = ()
    style_open: tuple[tuple[str, str, str], ...] = ()
    glossaries: tuple[str, ...] = ()
    continuation: str = ""


TUPLE_FIELDS = ("edited_files", "glossaries")
NESTED_FIELDS = ("term_open", "style_open")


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
    """세션 내내 유지하는 상태(턴 수, 턴 시작 시각, 다음 턴에 알릴 결과, 문서 기준을 넣었는지)."""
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


def safe_project(start: Path, warnings: list[str]):
    """프로젝트 설정을 찾는다. 설정 파일이 깨졌으면 경고만 남기고 프로젝트가 없는 것으로 본다."""
    try:
        return find_project(start)
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        warnings.append(f"[writing-guard] 프로젝트 설정(.claude/writing-guard.json)을 읽지 못해 무시한다: {exc}")
        return None


def scan_root(payload: dict, warnings: list[str]):
    """(훑을 폴더, 프로젝트 설정). 훑지 않을 곳이면 폴더가 None이다.

    문서 폴더를 하나만 선언했고 프로젝트 폴더를 훑을 수 없으면(홈 바로 아래 모음 폴더 등) 그 문서 폴더를 훑는다.
    """
    cwd = payload.get("cwd")
    project = safe_project(Path(cwd), warnings) if cwd else None
    root = doc_scan.project_root(cwd, Path.home(), project.root if project else None)
    if root is None and project and len(project.documents) == 1:
        root = doc_scan.project_root(str(project.document_dirs()[0]), Path.home(), None)
    return root, project


def scan_filter(project):
    return project.scan_excludes if project else None


def doc_rules_once(chat_file: Path) -> list[str]:
    """보고서·논문 기준을 세션에 아직 넣지 않았으면 그 본문을 돌려주고 넣었다고 기록한다."""
    chat = load_chat(chat_file)
    if chat.get("doc_rules_sent") or not DOC_RULES.exists():
        return []
    save_chat(chat_file, {**chat, "doc_rules_sent": True})
    return [DOC_RULES.read_text(encoding="utf-8")]


# ---------------------------------------------------------------- session-start


def chat_rules() -> list[str]:
    if not CHAT_RULES.exists():
        return []
    rules = CHAT_RULES.read_text(encoding="utf-8")
    first_heading = next((line for line in rules.splitlines() if line.startswith("# ")), "")
    if first_heading and USER_CLAUDE_MD.exists() and first_heading in USER_CLAUDE_MD.read_text(encoding="utf-8"):
        return []  # 사용자가 CLAUDE.md에 같은 규칙을 이미 두었다
    return [rules]


def on_session_start(payload: dict) -> None:
    """채팅 기준을 넣는다. 문서 폴더를 선언한 프로젝트면 보고서·논문 기준도 처음부터 넣는다."""
    lines = chat_rules()
    cwd = payload.get("cwd")
    project = safe_project(Path(cwd), lines) if cwd else None
    with locked_state(payload) as (path, _state):
        chat_file = chat_path(path)
        if payload.get("source") in ("compact", "clear") and chat_file.exists():
            save_chat(chat_file, {**load_chat(chat_file), "doc_rules_sent": False})  # 대화를 줄이면 넣었던 기준도 사라진다
        if project and project.documents:
            dirs = ", ".join(f"{folder or '.'}/ ({DOC_TYPE_NAMES[kind]})" for folder, kind in project.documents)
            rules = doc_rules_once(chat_file)
            lines += [DOC_MODE_NOTE.format(dirs=dirs), *rules] if rules else []
    context_output("SessionStart", lines)


# ---------------------------------------------------------------- prompt


def take_snapshots(payload: dict, lines: list[str]) -> None:
    root, project = scan_root(payload, lines)
    if root is None:
        return
    lines += doc_scan.take(snap_dir(payload), root, scan_filter(project))


def on_prompt(payload: dict) -> None:
    prune_stale()
    prompt = str(payload.get("prompt", ""))
    skip = skip_requested(prompt)
    with locked_state(payload) as (path, state):
        # Codex can feed a Stop reason back as a prompt. Keep the baseline and retry count.
        if CODEX_MODE and state and state.continuation and prompt == state.continuation:
            return
        if CODEX_MODE and state is not None:
            save_state(path, State(skip_turn=skip))
        elif state is not None or skip:
            save_state(path, replace(state or State(), skip_turn=skip, blocks=0, edited_files=()))
        chat = load_chat(chat_path(path))
        if CODEX_MODE:
            user_terms = set(chat.get("user_terms", []))
            user_terms.update(match.group(1) for match in ABBR.finditer(prompt))
            chat["user_terms"] = sorted(user_terms)
        turns = int(chat.get("turns", 0)) + 1
        feedback = [str(item) for item in chat.get("feedback", [])]
        doc_feedback = [str(item) for item in chat.get("doc_feedback", [])]
        pending_rules = bool(chat.get("doc_rules_pending"))
        save_chat(
            chat_path(path),
            {**chat, "turns": turns, "turn_start": time.time(), "feedback": [], "doc_feedback": [], "doc_rules_pending": False},
        )
        rules = doc_rules_once(chat_path(path)) if pending_rules else []
    lines: list[str] = []
    if turns == 1 or feedback:
        project = safe_project(Path(payload.get("cwd") or "."), lines)
        if project and project.glossary and project.glossary.exists():
            lines.append(GLOSSARY_NOTE.format(path=project.glossary))
    if feedback:
        lines += [FEEDBACK_HEAD, *(f"  - {item}" for item in feedback)]
    if doc_feedback:
        lines += [DOC_FEEDBACK_HEAD, *(f"  - {item}" for item in doc_feedback)]
    lines += rules
    if skip:
        lines.append(SKIP_NOTE)
    try:
        take_snapshots(payload, lines)
    except (Exception, HookTimeout) as exc:  # 큰 프로젝트에서 시간이 모자라도 이미 꺼낸 알림과 문서 기준은 내보낸다
        traceback.print_exc(file=sys.stderr)
        lines.append(f"[writing-guard] 문서 스냅숏을 찍지 못해 이번 턴의 스크립트 수정 점검을 건너뛴다: {exc}")
    context_output("UserPromptSubmit", lines)


# ---------------------------------------------------------------- 공통 점검


def merge(state: State, path: Path, result: DocCheck, glossary: str | None) -> State:
    """점검 결과에서 아직 고쳐야 할 위반을 상태에 더한다."""
    terms = tuple((str(path), hit.context) for hit in result.term_hits if is_violation(hit.level))
    styles = tuple((str(path), hit.context, f"'{hit.word}' → {hit.hint}") for hit in result.style_hits if hit.level == "V")
    return replace(
        state,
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
        result = check_blocks(written, project, warnings)
        glossary = project.glossary if project and project.glossary and project.glossary.exists() else None
        state = merge(state, path, result, str(glossary) if glossary else None)
        state = replace(state, edited_files=tuple(dict.fromkeys((*state.edited_files, str(path)))))
        save_state(state_path, state)
        rules = doc_rules_once(chat_path(state_path)) if result.academic else []
    lines = rules + warnings + (term_lines(result.term_hits, path, glossary) if result.term_hits and glossary else [])
    lines += style_lines(result.style_hits, path)
    context_output("PostToolUse", lines)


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
    """응답 종료 때 스냅숏과 비교한 결과. academic: 보고서·논문 문서가 바뀌었는지."""

    state: State
    review: list
    warnings: list
    paths: list  # 이번에 점검한 문서. 응답을 끝낼 때 이 문서의 스냅숏을 갱신한다
    root: Path | None
    academic: bool = False


def scan_changed(payload: dict, state: State, chat: dict) -> Scan:
    """Edit/Write를 거치지 않고 바뀐 문서를 점검한다."""
    warnings: list[str] = []
    root, project = scan_root(payload, warnings)
    if root is None:
        return Scan(state, [], warnings, [], None)
    turn_start = float(chat.get("turn_start") or time.time())
    found, scan_warnings = doc_scan.changes(snap_dir(payload), root, turn_start, set(state.edited_files), scan_filter(project))
    warnings += scan_warnings
    review: list[str] = []
    academic = False
    for change in found:
        doc_project = safe_project(change.path, warnings)
        blocks = added_blocks(change.old, change.new)
        written = Written(change.path, blocks, change.old, change.new, change.new, blocks, change.old, change.new)
        result = check_blocks(written, doc_project, warnings)
        academic = academic or result.academic
        glossary = str(doc_project.glossary) if doc_project and doc_project.glossary else None
        state = merge(state, change.path, result, glossary)
        review += style_review_lines(result.style_hits, change.path)
    return Scan(state, review, warnings, [change.path for change in found], root, academic)


def settle(payload: dict, scan: Scan, state: State) -> None:
    """응답을 끝내도록 통과시킬 때 점검한 문서의 스냅숏을 지금 본문으로 바꾼다.

    상태를 비운 뒤에도 같은 턴에 Stop이 다시 돌면(다른 훅이 막은 경우) 같은 글을 다시 점검하지 않게 한다.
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
    chat = load_chat(chat_file)
    if CODEX_MODE:
        user_texts = chat.get("user_terms", [])
    elif transcript and Path(transcript).exists():
        reply, user_texts = read_transcript(Path(transcript))
    if not reply and isinstance(payload.get("last_assistant_message"), str):
        reply = payload["last_assistant_message"]
    issues = find_issues(reply, [*user_texts, known_terms()], cwd=str(payload.get("cwd") or ""))
    save_chat(chat_file, {**chat, "feedback": issues})


def open_files(open_terms, open_style) -> str:
    return ", ".join(dict.fromkeys(Path(item[0]).name for item in (*open_style, *open_terms)))


def give_up_message(open_terms, open_style) -> str:
    pending = []
    if open_style:
        pending.append(f"문체 위반 {len(open_style)}건 미수정")
    if open_terms:
        pending.append(f"용어 위반 {len(open_terms)}건 미수정")
    return (
        f"writing-guard: {', '.join(pending)} 상태로 종료합니다. "
        f"{MAX_BLOCKS}회 막았지만 해결되지 않았습니다 (대상: {open_files(open_terms, open_style)})."
    )


def block_reasons(state: State, open_terms, open_style, review: list[str]) -> str:
    reasons = []
    if open_style:
        spots = " / ".join(f"{Path(f).name}: {label} (…{ctx}…)" for f, ctx, label in open_style[:SHOWN_MAX])
        reasons.append(BLOCK_STYLE.format(spots=spots))
    if open_terms:
        spots = " / ".join(f"{Path(file).name}: …{ctx}…" for file, ctx in open_terms[:SHOWN_MAX])
        reasons.append(BLOCK_TERMS.format(glossary=", ".join(state.glossaries), spots=spots))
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
        chat = load_chat(chat_file)
        scan = scan_changed(payload, state, chat)
        state = scan.state
        for warning in scan.warnings:
            print(warning, file=sys.stderr)
        # 스크립트로 고친 보고서·논문은 문서 기준을 쓰기 전에 넣을 수 없다. 막을 때는 사유에 붙이고, 아니면 다음 턴에 넣는다
        needs_rules = scan.academic and not chat.get("doc_rules_sent")
        open_terms = still_open(state.term_open, keep_commands=True)
        open_style = still_open(state.style_open, keep_commands=False)
        if not open_terms and not open_style:
            updates = {"doc_feedback": scan.review[:SHOWN_MAX]} if scan.review else {}
            if needs_rules:
                updates = {**updates, "doc_rules_pending": True}
            if updates:
                save_chat(chat_file, {**load_chat(chat_file), **updates})
            settle(payload, scan, state)
            drop_state(path)
            return
        if state.blocks >= MAX_BLOCKS:
            if needs_rules:
                save_chat(chat_file, {**load_chat(chat_file), "doc_rules_pending": True})
            settle(payload, scan, state)
            drop_state(path)
            emit({"systemMessage": give_up_message(open_terms, open_style)})
            return
        rules = doc_rules_once(chat_file) if needs_rules else []
        reason = "\n\n".join([block_reasons(state, open_terms, open_style, scan.review), *rules])
        save_state(path, replace(
            state, blocks=state.blocks + 1, term_open=open_terms, style_open=open_style,
            continuation=reason if CODEX_MODE else "",
        ))
    emit({"decision": "block", "reason": reason})


HANDLERS = {
    "session-start": on_session_start,
    "prompt": on_prompt,
    "post-edit": on_post_edit,
    "stop": on_stop,
}


def main(argv: list[str]) -> int:
    global CODEX_MODE, STATE_DIR, OFF_SWITCH, CHAT_OFF, KNOWN_TERMS, USER_CLAUDE_MD
    if argv[2:] == ["--codex"]:
        CODEX_MODE = True
        codex_home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        plugin_data = os.environ.get("PLUGIN_DATA")
        STATE_DIR = (Path(plugin_data) if plugin_data else codex_home / "state") / "writing-guard"
        OFF_SWITCH = codex_home / "writing-guard.off"
        CHAT_OFF = codex_home / "writing-guard-chat.off"
        KNOWN_TERMS = codex_home / "writing-guard-known-terms.txt"
        USER_CLAUDE_MD = codex_home / "AGENTS.md"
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
