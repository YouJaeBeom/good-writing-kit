#!/usr/bin/env python3
"""보고서·논문 문체 점검. 정규식만 쓴다(모델 호출 없음).

  python3 style_check.py FILE... [--profile academic|general] [--json]

수준
  V  고쳐야 하는 것: 학술 글에 섞인 구어체(잰다, 따져 본다, 엄청, 근데), 해요체·합쇼체 혼입,
     이중 피동(되어진다), 근거 없는 상투 강조(새로운 지평, 게임 체인저)
  R  문맥을 보고 판단할 것: 과장 수식어(획기적, 혁신적), 번역투(~에 있어서, ~하는 것이 가능하다),
     '의' 연쇄, 매우 긴 문장, 'A가 아니라 B' 대구 반복, 요약 표지

점검하지 않는 것
  인용문(따옴표 안, 마크다운 '>' 인용 블록), 표 칸의 종결 방식.
  한자어 격식 어휘(측정한다, 분석한다, 규명한다), 개조식 명사형 종결(~함, ~임),
  연결어미 뒤 쉼표. 학술 글에서는 정상 문체라서 고칠 대상이 아니다.

프로파일
  academic  .tex .docx .hwpx 기본값. 프로젝트 .claude/writing-guard.json의 "profile"로 바꿀 수 있다.
  general   그 밖의 문서(README 등). 구어체와 종결 혼입은 보지 않는다.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from prose import read_prose  # noqa: E402

ACADEMIC_EXT = frozenset({".tex", ".docx", ".hwpx"})
PROFILES = ("academic", "general")
LONG_SENTENCE = 200  # 공백을 뺀 글자 수
CONTEXT_CHARS = 15
REGISTER_MIN_SENTENCES = 3
REGISTER_SHARE = 0.6
SENTENCE_MIN_HANGUL = 8

NB = r"(?<![가-힣])"  # 앞이 한글이 아님 (낱말 시작)
END = r"(?![가-힣(])"  # 뒤에 한글이나 괄호가 이어지지 않음 (낱말 끝)
# '재다'(측정하다)의 활용형. 재고(在庫·再考), 재보정, 재보험처럼 '재'로 시작하는 한자어와 겹치지 않도록
# 목적격 조사 뒤의 활용형만 잡고, 낱말이 끝나는지 확인한다.
_MEASURE_FORMS = r"(?:잰다|잰|재야|재는|재어야|재어|재서|잴|쟀다|쟀고|쟀으며|재면|재므로|재며|재봤)"
MEASURE = (
    r"(?:을|를)\s*" + _MEASURE_FORMS + END
    + r"|(?:을|를)\s*재어?\s보"  # 띄어 쓴 '재 보다', '재어 보다' (붙여 쓴 재보정·재보험은 잡지 않는다)
    + r"|" + NB + r"(?:잰다|쟀다|재므로|재어야)" + END
    + r"|" + NB + r"재야\s?(?:함|한다|하며|하고|할)"
)


@dataclass(frozen=True)
class StyleRule:
    rule: str
    rx: re.Pattern
    level: str
    hint: str
    academic_only: bool


@dataclass(frozen=True)
class StyleHit:
    rule: str
    level: str
    word: str
    hint: str
    context: str


def _rule(rule: str, pattern: str, level: str, hint: str, academic_only: bool = False) -> StyleRule:
    return StyleRule(rule, re.compile(pattern), level, hint, academic_only)


RULES: tuple[StyleRule, ...] = (
    # 학술 글에 섞인 구어체 (V)
    _rule("colloquial", MEASURE, "V", "구어체다. '측정한다', '산출한다'로 쓴다", academic_only=True),
    _rule("colloquial", NB + r"따(?:져\s?(?:보|봐|본|봤)|진다|지면)", "V", "구어체다. '검토한다', '분석한다'로 쓴다", True),
    _rule("colloquial", NB + r"짚(?:어\s?(?:보|봐|본|봤|낸)|는다)", "V", "구어체다. '검토한다', '지적한다'로 쓴다", True),
    _rule("colloquial", NB + r"들여다\s?(?:보|봐|본|봤)", "V", "구어체다. '분석한다', '조사한다'로 쓴다", True),
    _rule("colloquial", NB + r"훑(?:어\s?(?:보|봐|본|봤)|는다)", "V", "구어체다. '검토한다', '조사한다'로 쓴다", True),
    _rule("colloquial", NB + r"(?:엄청|되게)(?=\s)", "V", "구어체 강조다. '매우'로 쓰거나 정도를 수치로 밝힌다", True),
    _rule("colloquial", NB + r"근데(?![가-힣])", "V", "구어체다. '그런데', '그러나'로 쓴다", True),
    _rule(
        "colloquial",
        r"(?:거든|잖아|는데요|같아요|거예요|건데)(?=[.?!,\s]|$)",
        "V",
        "구어 종결이다. 문서의 종결 방식(~다, ~함)으로 맞춘다",
        True,
    ),
    _rule(
        "colloquial",
        NB + r"(?:엄청난|엄청나게|진짜로|정말로?|굉장히|너무)(?=\s)",
        "R",
        "구어체 강조다. '매우', '크게'로 쓰거나 정도를 수치로 밝힌다",
        True,
    ),
    _rule("colloquial", r"(?:하|보|쓰)면\s?된다", "R", "구어 표현이다. '~하면 충분하다', '~로 볼 수 있다'로 쓴다", True),
    # 모든 문서 (V)
    _rule("double-passive", r"되어(?:진|져|지[다는고며면게기]|짐)", "V", "이중 피동이다. '된다', '되었다'로 쓴다"),
    _rule(
        "cliche",
        r"새로운\s?지평|아무리\s?강조해도\s?지나치지\s?않|게임\s?체인저|귀추가\s?주목",
        "V",
        "근거 없는 상투적 강조다. 구체적 근거나 수치로 바꾸거나 지운다",
    ),
    # 모든 문서 (R)
    _rule(
        "puffery",
        NB
        + r"(?:획기적|혁신적|전례\s?없는|괄목할|지대한|중추적|필수\s?불가결|패러다임\s?(?:전환|변화|시프트)"
        + r"|초석을\s?(?:다지|마련)|시사하는\s?바가\s?크|핵심적인\s?역할|결정적인\s?역할)",
        "R",
        "크기만 키운 수식어인지 본다. 같은 문장이나 인용에 근거·수치가 있으면 둔다",
    ),
    _rule("translationese", r"(?:에|함에|하는\s?데)\s?있어(?:서)?(?=\s)", "R", "번역투다. '~에서', '~할 때'로 쓴다"),
    _rule("translationese", r"하는\s?것이\s?가능(?:하|해)", "R", "번역투다. '~할 수 있다'로 쓴다"),
    _rule("translationese", r"(?:을|를)\s?가지고\s?있(?:다|으며|는|고|음)", "R", "번역투다. '~이 있다', '~을 지닌다'로 쓴다"),
    _rule("translationese", NB + r"(?:그들|그녀)(?:은|는|이|가|의|을|를|에게)", "R", "번역투 대명사다. 가리키는 대상을 명사로 쓴다"),
    _rule(
        "summary-marker",
        NB + r"(?:결론적으로|요약하자면|종합하자면|요컨대)",
        "R",
        "요약 표지다. 앞 내용을 되풀이하는 문장이면 지운다",
    ),
)

# '의'로 끝나지만 소유격이 아닌 낱말
OF_NOUNS = frozenset(
    "회의 정의 논의 동의 주의 합의 협의 의의 강의 질의 건의 결의 모의 창의 호의 이의 유의 대의 민의 성의 문의 심의 "
    "편의 수의 임의 부주의 민주주의 자본주의 사회주의 개인주의".split()
)
OF_TOKEN = re.compile(r"^[가-힣A-Za-z0-9()\[\]·-]+의$")
CONTRAST = re.compile(r"(?:이|가|게|것이)\s*아니라")
MUST_ENDING = re.compile(r"해야\s*(?:한다|합니다)\.?\s*$")
QUOTED = re.compile(r'"[^"\n]{1,200}"|“[^”\n]{1,200}”|‘[^’\n]{1,200}’|「[^」\n]{1,200}」|『[^』\n]{1,200}』')
SENTENCE_SPLIT = re.compile(r"(?<=[.?!])\s+")
TRAILING = " .?!\"'”’」』)]"
HANGUL = re.compile(r"[가-힣]")
MIEUM = 16  # 받침 ㅁ의 종성 번호
NOUN_YO = frozenset("개수주소요교")  # 개요, 수요, 주요, 소요, 요요, 교요 같은 명사의 '요' 앞 글자

REGISTER_NAMES = {"haera": "해라체 '~다'", "gaejo": "개조식 '~함, ~임'", "hapsho": "합쇼체 '~습니다'", "haeyo": "해요체 '~요'"}


def profile_for(path: Path, configured: str | None) -> str:
    if configured in PROFILES:
        return configured
    return "academic" if path.suffix.lower() in ACADEMIC_EXT else "general"


def collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _mask_quotes(line: str) -> str:
    """인용문을 같은 길이의 공백으로 가린다. 위치가 그대로라 원문에서 문맥을 바로 자를 수 있다."""
    return QUOTED.sub(lambda m: " " * len(m.group(0)), line)


def _context(line: str, start: int, end: int) -> str:
    return line[max(0, start - CONTEXT_CHARS) : end + CONTEXT_CHARS].strip()


def _has_final(char: str) -> bool:
    return HANGUL.match(char) is not None and (ord(char) - 0xAC00) % 28 != 0


def _is_haeyo(tail: str) -> bool:
    """'~요'로 끝나도 필요, 중요, 개요, 주요 같은 명사는 해요체가 아니다.

    해요체는 '요' 앞 글자가 받침 없는 어미(좋아요, 해요, 세요, 네요, 까요)다.
    """
    if len(tail) < 2:
        return False
    before = tail[-2]
    return HANGUL.match(before) is not None and not _has_final(before) and before not in NOUN_YO


def ending_type(sentence: str) -> str | None:
    tail = sentence.rstrip(TRAILING)
    if not tail or not HANGUL.match(tail[-1]):
        return None
    if tail.endswith("요") and _is_haeyo(tail):
        return "haeyo"
    if tail.endswith(("니다", "니까")):
        return "hapsho"
    if tail.endswith("다"):
        return "haera"
    if (ord(tail[-1]) - 0xAC00) % 28 == MIEUM:
        return "gaejo"
    return None


def _sentences(line: str) -> list[tuple[int, int]]:
    """줄 안의 문장 구간 (시작, 끝)."""
    spans, start = [], 0
    for match in SENTENCE_SPLIT.finditer(line):
        spans.append((start, match.start()))
        start = match.end()
    if start < len(line):
        spans.append((start, len(line)))
    return spans


def dominant_register(text: str) -> str | None:
    """문서 전체에서 가장 많이 쓴 종결 방식. 표본이 적거나 한쪽이 우세하지 않으면 None."""
    counts: Counter = Counter()
    for raw in text.split("\n"):
        line = _mask_quotes(collapse(raw))
        for start, end in _sentences(line):
            sentence = line[start:end]
            if len(HANGUL.findall(sentence)) < SENTENCE_MIN_HANGUL:
                continue
            kind = ending_type(sentence)
            if kind:
                counts[kind] += 1
    total = sum(counts.values())
    if total < REGISTER_MIN_SENTENCES:
        return None
    kind, n = counts.most_common(1)[0]
    return kind if n / total >= REGISTER_SHARE else None


def _register_hits(line: str, masked: str, register: str | None) -> list[StyleHit]:
    hits = []
    target = REGISTER_NAMES.get(register or "", "문서의 종결 방식")
    for start, end in _sentences(masked):
        kind = ending_type(masked[start:end])
        mixed = (kind == "haeyo" and register != "haeyo") or (kind == "hapsho" and register in ("haera", "gaejo"))
        if not mixed:
            continue
        tail_start = max(start, end - 12)
        word = line[tail_start:end].strip()
        hint = f"{REGISTER_NAMES[kind]}가 섞였다. {target}으로 맞춘다"
        hits.append(StyleHit("register", "V", word, hint, _context(line, tail_start, end)))
    return hits


def _of_chain_hits(line: str) -> list[StyleHit]:
    tokens = [(m.group(0), m.start(), m.end()) for m in re.finditer(r"\S+", line)]
    hits, run = [], []
    for token in [*tokens, ("", 0, 0)]:
        if token[0] and OF_TOKEN.match(token[0]) and token[0] not in OF_NOUNS:
            run.append(token)
            continue
        if len(run) >= 3:
            start, end = run[0][1], run[-1][2]
            hits.append(
                StyleHit("of-chain", "R", line[start:end], "'의'가 세 번 이상 이어진다. 명사구를 풀어 쓴다", _context(line, start, end))
            )
        run = []
    return hits


def _long_sentence_hits(line: str) -> list[StyleHit]:
    hits = []
    for start, end in _sentences(line):
        size = len(re.sub(r"\s+", "", line[start:end]))
        if size >= LONG_SENTENCE:
            word = line[start : start + 15] + "…"
            hint = f"문장이 {size}자다. 주장이 둘 이상 들어 있으면 나누고, 한 흐름이면 둔다"
            hits.append(StyleHit("long-sentence", "R", word, hint, line[start : start + 2 * CONTEXT_CHARS].strip()))
    return hits


def _line_hits(line: str, profile: str, register: str | None) -> list[StyleHit]:
    masked = _mask_quotes(line)
    if masked.lstrip().startswith(">"):
        return []  # 마크다운 인용 블록: 남의 글이나 검토 코멘트
    hits: list[StyleHit] = []
    for rule in RULES:
        if rule.academic_only and profile != "academic":
            continue
        for match in rule.rx.finditer(masked):
            hits.append(StyleHit(rule.rule, rule.level, match.group(0), rule.hint, _context(line, match.start(), match.end())))
    if profile == "academic" and not masked.lstrip().startswith("|"):  # 표 칸은 문장이 아니다
        hits += _register_hits(line, masked, register)
    if masked.count("—") >= 2:
        hits.append(StyleHit("em-dash", "R", "—", "em dash(—)가 한 줄에 여러 번 나온다. 쉼표나 괄호, 문장 분리로 바꾼다", line[:30]))
    hits += _of_chain_hits(masked)
    return hits + _long_sentence_hits(masked)


def check_lines(lines: list[str], profile: str, register: str | None = None) -> list[tuple[int, StyleHit]]:
    """(줄 번호, 결과) 목록. 줄 번호는 1부터. 대구와 당위 반복은 전체 줄을 보고 센다."""
    found: list[tuple[int, StyleHit]] = []
    contrasts: list[tuple[int, StyleHit]] = []
    musts: list[tuple[int, StyleHit]] = []
    for no, raw in enumerate(lines, 1):
        line = collapse(raw)
        if not line:
            continue
        found += [(no, hit) for hit in _line_hits(line, profile, register)]
        masked = _mask_quotes(line)
        for match in CONTRAST.finditer(masked):
            hint = "'A가 아니라 B' 대구가 반복된다. 대비가 꼭 필요한 곳만 남기고 나머지는 직접 서술한다"
            contrasts.append((no, StyleHit("contrast", "R", match.group(0), hint, _context(line, match.start(), match.end()))))
        must = MUST_ENDING.search(masked)
        if must:
            hint = "문단 끝 당위('~해야 한다')가 반복된다. 근거를 대거나 사실 서술로 바꾼다"
            musts.append((no, StyleHit("must", "R", must.group(0), hint, _context(line, must.start(), must.end()))))
    if len(contrasts) >= 2:
        found += contrasts
    if len(musts) >= 2:
        found += musts
    return sorted(found, key=lambda item: item[0])


def find_style_hits(text: str, profile: str, register: str | None = None) -> list[StyleHit]:
    return [hit for _no, hit in check_lines(text.split("\n"), profile, register)]


def check_file(path: Path, profile: str) -> list[tuple[int, StyleHit]]:
    text = read_prose(path)
    register = dominant_register(text) if profile == "academic" else None
    return check_lines(text.split("\n"), profile, register)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", type=Path, nargs="+")
    parser.add_argument("--profile", choices=PROFILES)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    has_violation = False
    report: list[dict] = []
    try:
        for path in args.files:
            profile = profile_for(path, args.profile)
            for no, hit in check_file(path, profile):
                has_violation = has_violation or hit.level == "V"
                report.append({"file": str(path), "line": no, **asdict(hit)})
    except (OSError, ValueError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    elif report:
        for item in report:
            print(f"{item['file']}:{item['line']} [{item['level']}] '{item['word']}' → {item['hint']}   (…{item['context']}…)")
    else:
        print("걸린 곳 없음")
    return 1 if has_violation else 0


if __name__ == "__main__":
    sys.exit(main())
