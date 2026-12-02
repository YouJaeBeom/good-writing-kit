"""훅 통합 테스트: 보고서·논문 문체 점검과 Edit/Write를 거치지 않은 문서(hwpx, docx) 점검.

실행: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest -q tests
"""
from __future__ import annotations

import json
import pytest  # noqa: F401
import os
import re
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import office  # noqa: E402
import test_writing_guard as base  # noqa: E402  isolated 픽스처와 도우미를 함께 쓴다
from test_office import HP, make_docx, make_hwpx  # noqa: E402

import writing_guard as guard  # noqa: E402

isolated = base.isolated
run = base.run
edit = base.edit

LONG_GAEJO = "본 연구는 검색 증강 생성 파이프라인의 단계별 편향 증폭률을 산출하고 증폭 지점을 규명함. " * 10


def section(*paragraphs: str) -> str:
    body = "".join(f"<hp:p><hp:run><hp:t>{p}</hp:t></hp:run></hp:p>" for p in paragraphs)
    return f'<?xml version="1.0" encoding="UTF-8"?><hs:sec {HP}>{body}</hs:sec>'


def touch_later(path: Path) -> None:
    """스냅숏과 수정 시각이 확실히 달라지게 한다."""
    stamp = time.time() + 5
    os.utime(path, (stamp, stamp))


def project(tmp_path: Path, config: dict | None = None) -> Path:
    root = tmp_path / "proj"
    (root / ".claude").mkdir(parents=True)
    if config is not None:
        (root / ".claude" / "writing-guard.json").write_text(json.dumps(config), encoding="utf-8")
    return root


def prompt(capsys, root: Path, text: str = "1장 다듬어줘"):
    return run(capsys, guard.on_prompt, {"session_id": "s1", "prompt": text, "cwd": str(root)})


def stop(capsys, root: Path):
    return run(capsys, guard.on_stop, {"session_id": "s1", "cwd": str(root)})


def test_hwpx_changed_by_script_is_checked_at_stop(tmp_path, capsys):
    root = project(tmp_path)
    doc = make_hwpx(root / "1장.hwpx", section("기존 문단은 그대로 둠"))
    prompt(capsys, root)
    make_hwpx(doc, section("기존 문단은 그대로 둠", LONG_GAEJO, "단계마다 편향을 재야 함"))
    touch_later(doc)

    blocked = stop(capsys, root)
    assert blocked["decision"] == "block"
    reason = blocked["reason"]
    assert "문체 위반" in reason and "재야" in reason and "1장.hwpx" in reason
    assert "academic-style" in reason

    run(capsys, guard.on_post_skill, {"session_id": "s1", "tool_input": {"skill": "writing-guard:academic-style"}})
    office.replace_text(doc, re.compile("재야"), "측정해야", apply=True, backup=True)
    touch_later(doc)
    assert stop(capsys, root) is None


def test_stop_does_not_double_count_on_repeated_blocks(tmp_path, capsys):
    root = project(tmp_path)
    doc = make_hwpx(root / "a.hwpx", section("짧은 문단"))
    prompt(capsys, root)
    make_hwpx(doc, section("짧은 문단", LONG_GAEJO))
    touch_later(doc)
    first = stop(capsys, root)["reason"]
    second = stop(capsys, root)["reason"]
    count = re.compile(r"국문 (\d+)자")
    assert count.search(first).group(1) == count.search(second).group(1)


def test_new_docx_created_this_turn_counts_whole_text(tmp_path, capsys):
    root = project(tmp_path)
    prompt(capsys, root)
    paragraph = f"<w:p><w:r><w:t>{LONG_GAEJO}</w:t></w:r></w:p>"
    document = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
        f"{paragraph}</w:body></w:document>"
    )
    make_docx(root / "새원고.docx", document)
    blocked = stop(capsys, root)
    assert blocked["decision"] == "block" and "새원고.docx" in blocked["reason"]


def test_backups_lock_files_and_unchanged_docs_are_ignored(tmp_path, capsys):
    root = project(tmp_path)
    doc = make_hwpx(root / "a.hwpx", section(LONG_GAEJO))
    prompt(capsys, root)
    shutil.copy(doc, root / "a.bak-20261202.hwpx")
    (root / "_backup").mkdir()
    shutil.copy(doc, root / "_backup" / "a.hwpx")
    shutil.copy(doc, root / "~$a.docx")
    assert stop(capsys, root) is None


def test_review_hits_without_violation_go_to_next_prompt(tmp_path, capsys):
    root = project(tmp_path)
    doc = make_hwpx(root / "a.hwpx", section("짧은 문단"))
    prompt(capsys, root)
    make_hwpx(doc, section("짧은 문단", "획기적인 방법을 제안함"))
    touch_later(doc)
    assert stop(capsys, root) is None
    context = prompt(capsys, root, "다음")["hookSpecificOutput"]["additionalContext"]
    assert guard.DOC_FEEDBACK_HEAD in context and "획기적" in context


def test_markdown_with_academic_profile_blocks_until_violation_is_fixed(tmp_path, capsys):
    root = project(tmp_path, {"profile": "academic"})
    doc = root / "draft.md"
    out = run(capsys, guard.on_post_edit, edit(doc, "", "각 단계의 편향을 잰다."))
    assert "[문체 위반]" in out["hookSpecificOutput"]["additionalContext"]
    blocked = stop(capsys, root)
    assert blocked["decision"] == "block" and "잰다" in blocked["reason"]
    doc.write_text("각 단계의 편향을 측정한다.", encoding="utf-8")
    assert stop(capsys, root) is None


def test_general_markdown_is_not_held_to_academic_register(tmp_path, capsys):
    root = project(tmp_path)
    out = run(capsys, guard.on_post_edit, edit(root / "README.md", "", "이 도구는 결과를 잰다. 근데 빠르다."))
    assert out is None
    assert stop(capsys, root) is None


def test_tex_paragraph_routes_to_academic_style_skill(tmp_path, capsys):
    root = project(tmp_path)
    out = run(capsys, guard.on_post_edit, edit(root / "intro.tex", "", LONG_GAEJO))
    context = out["hookSpecificOutput"]["additionalContext"]
    assert "academic-style" in context and "humanize-scan" in context


def test_project_can_turn_style_check_off(tmp_path, capsys):
    root = project(tmp_path, {"style": False, "profile": "academic"})
    assert run(capsys, guard.on_post_edit, edit(root / "draft.md", "", "편향을 잰다.")) is None
    assert stop(capsys, root) is None


def test_home_folder_is_never_scanned(tmp_path, capsys):
    home = Path.home()
    prompt(capsys, home)
    assert not (guard.STATE_DIR / "s1.snap").exists()


def test_skip_request_skips_scanned_documents_too(tmp_path, capsys):
    root = project(tmp_path)
    doc = make_hwpx(root / "a.hwpx", section("짧은 문단"))
    prompt(capsys, root, "이 문단 원문 유지해서 넣어줘")
    make_hwpx(doc, section("짧은 문단", LONG_GAEJO, "편향을 재야 함"))
    touch_later(doc)
    assert stop(capsys, root) is None


def test_stale_snapshot_folders_are_pruned(tmp_path, capsys):
    root = project(tmp_path)
    make_hwpx(root / "a.hwpx", section("문단"))
    prompt(capsys, root)
    snap = guard.STATE_DIR / "s1.snap"
    assert snap.is_dir() and any(snap.iterdir())
    old = time.time() - guard.STALE_SECONDS - 10
    os.utime(snap, (old, old))
    guard.prune_stale()
    assert not snap.exists()


# ---------------------------------------------------------------- 코드 리뷰에서 찾은 문제의 재현 테스트

import doc_scan  # noqa: E402


def test_no_reblock_after_a_clean_stop_in_the_same_turn(tmp_path, capsys):
    root = project(tmp_path)
    doc = make_hwpx(root / "a.hwpx", section("짧은 문단"))
    prompt(capsys, root)
    make_hwpx(doc, section("짧은 문단", LONG_GAEJO))
    touch_later(doc)
    assert stop(capsys, root)["decision"] == "block"
    run(capsys, guard.on_post_skill, {"session_id": "s1", "tool_input": {"skill": "academic-style"}})
    assert stop(capsys, root) is None
    assert stop(capsys, root) is None  # 다른 훅이 막아 Stop이 다시 돌아도 같은 글을 다시 세지 않는다


def test_no_reblock_for_edited_markdown_after_clean_stop(tmp_path, capsys):
    root = project(tmp_path)
    doc = root / "a.md"
    doc.write_text("", encoding="utf-8")
    prompt(capsys, root)
    run(capsys, guard.on_post_edit, edit(doc, "", base.KO_PARAGRAPH))
    run(capsys, guard.on_post_skill, {"session_id": "s1", "tool_input": {"skill": "humanize-scan"}})
    assert stop(capsys, root) is None
    assert stop(capsys, root) is None


def test_skill_run_before_first_stop_counts_for_script_edited_docs(tmp_path, capsys):
    root = project(tmp_path)
    doc = make_hwpx(root / "a.hwpx", section("짧은 문단"))
    prompt(capsys, root)
    make_hwpx(doc, section("짧은 문단", LONG_GAEJO))
    old = time.time() - 30
    os.utime(doc, (old, old))
    run(capsys, guard.on_post_skill, {"session_id": "s1", "tool_input": {"skill": "academic-style"}})
    assert stop(capsys, root) is None


def test_broken_office_file_does_not_stop_other_checks(tmp_path, capsys):
    root = project(tmp_path)
    (root / "a_bad.docx").write_bytes(b"PK\x03\x04 broken")
    doc = root / "z.md"
    doc.write_text("시작 문단.", encoding="utf-8")
    prompt(capsys, root)
    assert doc_scan.load_meta(guard.STATE_DIR / "s1.snap", doc) is not None
    doc.write_text("시작 문단.\n" + base.KO_PARAGRAPH, encoding="utf-8")
    touch_later(doc)
    blocked = stop(capsys, root)
    assert blocked["decision"] == "block" and "z.md" in blocked["reason"]


def test_missed_snapshot_is_not_treated_as_a_new_document(tmp_path, capsys):
    root = project(tmp_path)
    doc = root / "long.md"
    doc.write_text("문장이다. " * 200, encoding="utf-8")
    snap = guard.STATE_DIR / "s1.snap"
    doc_scan.take(snap, root, deadline=0)  # 시간이 모자라 아무것도 찍지 못한 경우
    prompt_time = time.time()
    doc.write_text("문장이다. " * 200 + "\n한 줄 추가.", encoding="utf-8")
    touch_later(doc)
    found, _warnings = doc_scan.changes(snap, root, prompt_time - 60, set())
    assert found == []


def test_preexisting_violation_in_a_touched_paragraph_does_not_block(tmp_path, capsys):
    root = project(tmp_path)
    doc = make_hwpx(root / "a.hwpx", section("단계마다 편향을 재야 하며 데이터 분포를 봄"))
    prompt(capsys, root)
    office.replace_text(doc, re.compile("데이터"), "자료", apply=True, backup=False)
    touch_later(doc)
    assert stop(capsys, root) is None


def test_prompt_resets_block_count(tmp_path, capsys):
    root = project(tmp_path, {"profile": "academic"})
    doc = root / "draft.md"
    run(capsys, guard.on_post_edit, edit(doc, "", "편향을 잰다."))
    assert stop(capsys, root)["decision"] == "block"
    prompt(capsys, root, "다음")
    run(capsys, guard.on_post_edit, edit(doc, "편향을 잰다.", "편향을 잰다.\n분포를 잰다."))
    assert stop(capsys, root)["decision"] == "block"
    assert stop(capsys, root)["decision"] == "block"


def test_home_collection_folders_are_not_scanned(tmp_path):
    home = Path.home()
    (home / "Desktop").mkdir(exist_ok=True)
    assert doc_scan.project_root(str(home / "Desktop"), home, None) is None
    (home / "Desktop" / "proj").mkdir()
    assert doc_scan.project_root(str(home / "Desktop" / "proj"), home, None) is not None


def test_hook_timeout_is_not_swallowed_by_oserror_handlers():
    assert not issubclass(guard.HookTimeout, Exception)
    try:
        try:
            raise guard.HookTimeout("x")
        except OSError:
            pytest.fail("HookTimeout이 OSError 처리에 잡혔다")
    except guard.HookTimeout:
        pass
