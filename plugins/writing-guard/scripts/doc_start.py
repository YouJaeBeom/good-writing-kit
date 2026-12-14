#!/usr/bin/env python3
"""문서 작업을 선언한다. doc-start 스킬이 쓴다.

  python3 doc_start.py TYPE DIR [--root ROOT]     문서 폴더와 종류를 프로젝트 설정에 기록하고 현재 문서를 점검한다
  python3 doc_start.py --remove DIR [--root ROOT]  문서 폴더 선언을 지운다

TYPE은 paper, report, proposal(또는 논문, 보고서, 제안서, 계획서, 연구계획서)이다.
설정은 <ROOT>/.claude/writing-guard.json의 "documents"에 남는다. ROOT를 주지 않으면 DIR 위쪽에서 이미 있는
프로젝트 설정을 찾고, 없으면 현재 폴더를 쓴다. 현재 폴더가 홈이나 홈 바로 아래 모음 폴더면 DIR을 쓴다.
점검 결과는 위반(V)·검토(R) 개수와 대표 사례 몇 개만 보여 준다.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import doc_scan  # noqa: E402
import style_check as style  # noqa: E402
from term_rules import CONFIG_NAME, DEFAULT_GLOSSARY, find_project  # noqa: E402

EXAMPLES_MAX = 3
TYPE_NAMES = {"paper": "논문", "report": "보고서", "proposal": "제안서"}


def normalize_type(raw: str) -> str:
    kind = style.DOC_TYPES.get("".join(raw.split()).lower())
    if kind is None:
        raise ValueError(f"문서 종류를 알 수 없다: {raw} (paper, report, proposal 중 하나)")
    return kind


def inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def choose_root(folder: Path, given: Path | None, cwd: Path, home: Path) -> Path:
    if given is not None:
        return given.resolve()
    project = find_project(folder, home)
    if project is not None and (project.root / ".claude" / CONFIG_NAME).exists():
        return project.root.resolve()
    if doc_scan.project_root(str(cwd), home, None) is None:
        return folder  # 홈이나 모음 폴더에 설정을 두지 않는다
    return cwd.resolve() if inside(folder, cwd.resolve()) else folder


def load_config(path: Path) -> dict:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}가 JSON 객체가 아니다")
    return data


def save_config(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def relative_folder(folder: Path, root: Path) -> str:
    rel = folder.relative_to(root).as_posix()
    return "" if rel == "." else rel


def updated_documents(data: dict, folder: str, kind: str | None) -> list[dict]:
    """같은 폴더 선언은 바꾸고 나머지는 둔다. kind가 None이면 그 폴더 선언을 지운다."""
    kept = [item for item in data.get("documents", []) if isinstance(item, dict) and item.get("path", "").strip("/") != folder]
    return kept + ([{"path": folder, "type": kind}] if kind else [])


def summarize(folder: Path, kind: str) -> list[str]:
    files, truncated = doc_scan.candidates(folder)
    levels: Counter = Counter()
    examples: list[str] = []
    review: list[str] = []
    for path in files:
        try:
            hits = style.check_file(path, "academic", kind)
        except (OSError, ValueError) as exc:
            examples.append(f"{path.name}: 읽지 못함 ({exc})")
            continue
        for no, hit in hits:
            levels[hit.level] += 1
            line = f"{path.relative_to(folder)}:{no} '{hit.word}' → {hit.hint}"
            (examples if hit.level == "V" else review).append(line)
    shown = (examples + review)[:EXAMPLES_MAX]
    lines = [f"문서 {len(files)}개{' (상한에 걸려 일부만)' if truncated else ''}: 위반 {levels['V']}건, 검토 {levels['R']}건"]
    return lines + [f"  - {item}" for item in shown]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("type", nargs="?")
    parser.add_argument("dir", type=Path)
    parser.add_argument("--root", type=Path)
    parser.add_argument("--remove", action="store_true")
    args = parser.parse_args(argv)
    try:
        folder = args.dir.expanduser().resolve()
        if not folder.is_dir():
            raise ValueError(f"폴더가 없다: {args.dir}")
        kind = None if args.remove else normalize_type(args.type or "")
        root = choose_root(folder, args.root, Path.cwd(), Path.home())
        if not inside(folder, root):
            raise ValueError(f"{folder}가 프로젝트 폴더 {root} 안에 있지 않다")
        config_path = root / ".claude" / CONFIG_NAME
        data = load_config(config_path)
        rel = relative_folder(folder, root)
        save_config(config_path, {**data, "documents": updated_documents(data, rel, kind)})
    except (OSError, ValueError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2
    if kind is None:
        print(f"문서 폴더 선언을 지웠다: {rel or '.'}/ (설정: {config_path})")
        return 0
    glossary = root / (data.get("glossary") or DEFAULT_GLOSSARY)
    print(f"문서 작업: {rel or '.'}/ ({TYPE_NAMES[kind]}), 설정: {config_path}")
    print(f"용어집: {glossary if glossary.exists() else '없음'}")
    print("\n".join(summarize(folder, kind)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
