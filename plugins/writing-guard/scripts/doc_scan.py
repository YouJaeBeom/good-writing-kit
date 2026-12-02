"""한 턴 동안 바뀐 문서를 찾는다.

Edit/Write 도구를 거치지 않고 바뀐 문서가 있다. 스크립트로 고친 한글(.hwpx)·워드(.docx) 문서와
셸 명령으로 쓴 .md 파일이 그렇다. 이런 문서를 잡으려고 사용자 메시지가 들어올 때(UserPromptSubmit)
프로젝트 문서의 본문 스냅숏을 남기고, 응답이 끝날 때(Stop) 스냅숏과 지금 본문을 비교한다.

스냅숏 폴더 구성
  manifest.json   스냅숏을 찍을 때 있던 문서 목록. 여기 없는 문서만 이번 턴에 새로 생긴 문서로 본다.
  <해시>.json     문서마다 경로, 수정 시각, 크기. 본문을 읽지 못했으면 "text": false.
  <해시>.txt      문서 본문(산문만).
수정 시각과 크기가 그대로인 문서는 다시 읽지 않으므로 두 번째 턴부터는 바뀐 문서만 읽는다.
스냅숏은 이 컴퓨터의 ~/.claude/state/writing-guard 아래에만 남고 3일 뒤 지워진다.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import office
from prose import is_prose_path, read_prose

MAX_FILES = 300
MAX_DEPTH = 4
DEADLINE_SECONDS = 6.0
TEXT_MAX_BYTES = 2 * 1024 * 1024
OFFICE_MAX_BYTES = 50 * 1024 * 1024
# 홈 폴더 바로 아래의 이런 폴더는 프로젝트가 아니라 모음 폴더라서 통째로 훑지 않는다
HOME_COLLECTIONS = frozenset({"Desktop", "Documents", "Downloads", "Library", "Movies", "Music", "Pictures", "Public"})
# 백업과 옛 판은 원고가 아니다. office.replace_text가 남기는 백업(이름.bak-날짜.hwpx)도 여기에 걸린다.
SKIP_DIR = re.compile(r"^(?:_?backups?|_?old|_?archive|bak)$", re.I)
SKIP_FILE = re.compile(r"\.bak\b|\.bak-|~$|^\.", re.I)
MANIFEST = "manifest.json"


@dataclass(frozen=True)
class Change:
    path: Path
    old: str
    new: str


def project_root(cwd: str | None, home: Path, configured: Path | None) -> Path | None:
    """훑을 폴더. 프로젝트 설정이 있으면 그 폴더, 없으면 작업 폴더.

    홈 폴더, 홈 바로 아래 모음 폴더(Desktop, Documents, Downloads 등), 파일 시스템 루트는 훑지 않는다.
    """
    if configured is not None:
        root = configured
    elif cwd:
        root = Path(cwd)
    else:
        return None
    try:
        root, home = root.resolve(), home.resolve()
    except OSError:
        return None
    if not root.is_dir() or root == home or root == root.parent:
        return None
    if root.parent == home and root.name in HOME_COLLECTIONS:
        return None
    return root


def candidates(root: Path, excluded: Callable[[Path], bool] | None = None) -> tuple[list[Path], bool]:
    """(훑을 문서, 상한에 걸려 일부만 모았는지)."""
    found: list[Path] = []
    base_depth = len(root.parts)
    for folder, dirs, names in os.walk(root):
        depth = len(Path(folder).parts) - base_depth
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not SKIP_DIR.match(d)) if depth < MAX_DEPTH else []
        for name in sorted(names):
            if SKIP_FILE.search(name):
                continue
            path = Path(folder) / name
            if not is_prose_path(path) or (excluded and excluded(path)):
                continue
            found.append(path)
            if len(found) >= MAX_FILES:
                return found, True
    return found, False


def _limit(path: Path) -> int:
    return OFFICE_MAX_BYTES if office.is_office(path) else TEXT_MAX_BYTES


def _key(path: Path) -> str:
    return hashlib.sha1(str(path).encode("utf-8")).hexdigest()


def _meta_path(snap_dir: Path, path: Path) -> Path:
    return snap_dir / f"{_key(path)}.json"


def load_meta(snap_dir: Path, path: Path) -> dict | None:
    target = _meta_path(snap_dir, path)
    if not target.exists():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except ValueError:
        target.unlink(missing_ok=True)
        return None


def load_text(snap_dir: Path, path: Path) -> str | None:
    target = snap_dir / f"{_key(path)}.txt"
    try:
        return target.read_text(encoding="utf-8")
    except OSError:
        return None


def _write(target: Path, text: str) -> None:
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, target)


def _save(snap_dir: Path, path: Path, stat: os.stat_result, text: str | None) -> None:
    snap_dir.mkdir(parents=True, exist_ok=True)
    if text is not None:
        _write(snap_dir / f"{_key(path)}.txt", text)
    meta = {"path": str(path), "mtime_ns": stat.st_mtime_ns, "size": stat.st_size, "text": text is not None}
    _write(_meta_path(snap_dir, path), json.dumps(meta, ensure_ascii=False))


def _same(meta: dict | None, stat: os.stat_result) -> bool:
    return bool(meta) and meta.get("mtime_ns") == stat.st_mtime_ns and meta.get("size") == stat.st_size


def _snapshot_one(snap_dir: Path, path: Path) -> str | None:
    """문서 하나의 스냅숏을 갱신한다. 읽지 못하면 본문 없이 남기고 경고를 돌려준다."""
    stat = path.stat()
    if _same(load_meta(snap_dir, path), stat):
        return None
    text, warning = None, None
    if stat.st_size <= _limit(path):
        try:
            text = read_prose(path)
        except Exception as exc:  # 문서 하나가 깨져도 나머지 스냅숏은 찍는다
            warning = f"[writing-guard] {path.name}을 읽지 못해 이번 턴 점검에서 뺀다: {exc}"
    _save(snap_dir, path, stat, text)
    return warning


def load_manifest(snap_dir: Path) -> set[str]:
    try:
        return set(json.loads((snap_dir / MANIFEST).read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return set()


def take(snap_dir: Path, root: Path, excluded: Callable[[Path], bool] | None = None, deadline: float | None = None) -> list[str]:
    """문서 목록을 남기고 바뀐 문서의 스냅숏을 새로 찍는다. 경고 목록을 돌려준다."""
    deadline = deadline if deadline is not None else time.monotonic() + DEADLINE_SECONDS
    warnings: list[str] = []
    paths, capped = candidates(root, excluded)
    if capped:
        warnings.append(f"[writing-guard] 문서가 {MAX_FILES}개를 넘어 앞의 {MAX_FILES}개만 점검한다 ({root}).")
    snap_dir.mkdir(parents=True, exist_ok=True)
    _write(snap_dir / MANIFEST, json.dumps(sorted({*load_manifest(snap_dir), *map(str, paths)}), ensure_ascii=False))
    for path in paths:
        if time.monotonic() > deadline:
            warnings.append(f"[writing-guard] 문서가 많아 스냅숏을 일부만 찍었다 ({root}). 나머지 문서는 이번 턴에 점검하지 않는다.")
            break
        try:
            warning = _snapshot_one(snap_dir, path)
        except OSError:
            continue  # 방금 지워진 파일
        if warning:
            warnings.append(warning)
    return warnings


def refresh(snap_dir: Path, paths) -> None:
    """점검을 마친 문서의 스냅숏을 지금 본문으로 바꾼다. 같은 턴에 응답 종료 점검이 다시 돌아도 다시 세지 않는다."""
    if not snap_dir.exists():
        return
    known = load_manifest(snap_dir)
    for path in paths:
        path = Path(path)
        try:
            _snapshot_one(snap_dir, path)
        except Exception:  # 갱신 실패는 다음 턴 스냅숏에서 다시 찍힌다
            continue
        known.add(str(path))
    _write(snap_dir / MANIFEST, json.dumps(sorted(known), ensure_ascii=False))


def _baseline(snap_dir: Path, path: Path, stat: os.stat_result, known: set[str], turn_start: float) -> str | None:
    """비교 기준 본문. 바뀌지 않았거나 기준이 없으면 None."""
    meta = load_meta(snap_dir, path)
    if _same(meta, stat):
        return None
    if meta is None:
        # 목록에 있던 문서인데 스냅숏이 없다: 시간이 모자라 못 찍었다. 기준이 없으니 점검하지 않는다
        if str(path) in known or stat.st_mtime < turn_start:
            return None
        return ""  # 이번 턴에 새로 생긴 문서
    if not meta.get("text"):
        return None  # 기준 본문을 읽지 못했던 문서
    return load_text(snap_dir, path)


def changes(
    snap_dir: Path,
    root: Path,
    turn_start: float,
    skip: set[str],
    excluded: Callable[[Path], bool] | None = None,
) -> tuple[list[Change], list[str]]:
    """스냅숏을 찍은 뒤 바뀐 문서와 이번 턴에 새로 생긴 문서. skip에 든 파일(Edit로 이미 점검한 파일)은 뺀다."""
    found: list[Change] = []
    warnings: list[str] = []
    known = load_manifest(snap_dir)
    for path in candidates(root, excluded)[0]:
        if str(path) in skip:
            continue
        try:
            stat = path.stat()
            old = _baseline(snap_dir, path, stat, known, turn_start)
            if old is None or stat.st_size > _limit(path):
                continue
            new = read_prose(path)
        except Exception as exc:  # 문서 하나가 깨져도 나머지는 점검한다
            warnings.append(f"[writing-guard] {path.name}을 읽지 못해 점검하지 못했다: {exc}")
            continue
        if new != old:
            found.append(Change(path, old, new))
    return found, warnings


def clear(snap_dir: Path) -> None:
    shutil.rmtree(snap_dir, ignore_errors=True)
