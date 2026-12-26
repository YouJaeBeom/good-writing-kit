#!/usr/bin/env python3
"""보고서·논문 문체 점검. 정규식만 쓴다(모델 호출 없음).

  python3 style_check.py FILE... [--profile academic|general] [--json]

수준
  V  고쳐야 하는 것: 학술 글에 섞인 구어체(잰다, 따져 본다, 엄청, 근데), 해요체·합쇼체 혼입,
     이중 피동(되어진다), 근거 없는 상투 강조(새로운 지평, 게임 체인저)
     도메인에서 쓰지 않는 동사(결과를 센다 → 집계한다, 실험을 돌린다 → 수행한다, 데이터를 모은다 → 수집한다)
  R  문맥을 보고 판단할 것: 과장 수식어(획기적, 혁신적), 흐린 비유(초석, 청사진), 헤지 연쇄,
     번역투(~에 있어서, ~하는 것이 가능하다), '의' 연쇄,
     매우 긴 문장, 'A가 아니라 B' 대구 반복, 요약 표지, 개조식 문서에 섞인 해라체

점검하지 않는 것
  인용문(따옴표 안, 마크다운 '>' 인용 블록), 표 칸의 종결 방식.
  한자어 격식 어휘(측정한다, 분석한다, 규명한다), 개조식 명사형 종결(~함, ~임),
  연결어미 뒤 쉼표. 학술 글에서는 정상 문체라서 고칠 대상이 아니다.

프로파일
  academic  .tex .docx .hwpx, frontmatter에 type: paper·report·proposal(논문, 보고서, 제안서, 계획서)이 있는
            .md. 프로젝트 .claude/writing-guard.json의 "profile"로 바꿀 수 있다.
            type: proposal은 개조식(~함, ~임) 문서로 보고 종결 방식을 그 기준으로 점검한다.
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
from term_rules import find_project  # noqa: E402

ACADEMIC_EXT = frozenset({".tex", ".docx", ".hwpx"})
MARKDOWN_EXT = frozenset({".md", ".markdown", ".mdx"})
# frontmatter의 type 값 → 문서 종류. Obsidian 노트처럼 다른 type(daily, note 등)을 쓰는 문서는 걸리지 않는다.
DOC_TYPES = {
    "paper": "paper", "thesis": "paper", "논문": "paper",
    "report": "report", "보고서": "report",
    "proposal": "proposal", "제안서": "proposal", "계획서": "proposal", "연구계획서": "proposal",
}
FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---[ \t]*(?:\n|$)", re.S)
FRONT_TYPE = re.compile(r"^type:\s*[\"']?([^\"'\n#]+?)[\"']?\s*(?:#.*)?$", re.M)
FRONT_MATTER_BYTES = 16 * 1024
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
# '세다'(수를 헤아리다)의 활용형. 목적격 조사 뒤만 잡는다(힘이 세다, 세 번 같은 말과 겹치지 않게).
_COUNT_FORMS = r"(?:센다|셌다|셌고|셌으며|세었다|세었고|세었으며|세어|세고|세며|세면|세야|세는|세서|센|셈)"
COUNT = r"(?:을|를)\s*" + _COUNT_FORMS + END
OBJ = r"(?:을|를)\s*"
# 실험·데이터 처리를 구어 동사로 쓴 것. 목적격 조사(태우다는 '에'도) 뒤의 활용형만 잡는다.
# (조사, 활용형, 고칠 말). 개조식(-ㅁ/-음)과 관형형(-ㄴ/-은)도 넣는다.
CASUAL_VERBS = (
    (OBJ, r"(?:돌린다|돌렸다|돌려(?:서|야|보|본|봤)?|돌리고|돌리면|돌리는|돌린|돌릴|돌림)", "'실행한다', '수행한다'"),
    (OBJ, r"(?:뽑는다|뽑았다|뽑아(?:서|야|낸다|냈다|내고|내는|낸|냄)?|뽑고|뽑으면|뽑는|뽑은|뽑을|뽑음)", "'추출한다', '표집한다', '선정한다'"),
    (OBJ, r"(?:거른다|걸렀다|걸러(?:서|야|낸다|냈다|내고|내는|낸|냄)?|거르고|거르면|거르는|거른|거를|거름)", "'제외한다', '필터링한다'"),
    (OBJ, r"(?:고른다|골랐다|골라(?:서|야|낸다|냈다|내고|내는|낸|냄)?|고르고|고르면|고르는|고른|고를|고름)", "'선정한다', '선택한다'"),
    (OBJ, r"잡아(?:낸다|냈다|내고|내며|내는|낸|내면|냄)", "'탐지한다', '식별한다'"),
    (OBJ, r"(?:쪼갠다|쪼갰다|쪼개(?:서|어|고|면|는)?|쪼갠|쪼갤|쪼갬)", "'분할한다'"),
    (OBJ, r"(?:먹인다|먹였다|먹여(?:서|야)?|먹이고|먹이면|먹이는|먹인|먹일|먹임)", "'입력한다', '학습시킨다'"),
    (OBJ, r"(?:굴린다|굴렸다|굴려(?:서|야)?|굴리고|굴리면|굴리는|굴린|굴릴|굴림)", "'실행한다', '학습한다'"),
    (OBJ, r"(?:찍는다|찍었다|찍어(?:서|야)?|찍고|찍으면|찍는|찍은|찍을|찍음)", "'기록한다', '출력한다'"),
    (OBJ, r"(?:띄운다|띄웠다|띄워(?:서|야)?|띄우고|띄우면|띄우는|띄운|띄울|띄움)", "'실행한다', '구동한다', '배포한다'"),
    (r"(?:을|를|에)\s*", r"(?:태운다|태웠다|태워(?:서|야)?|태우고|태우면|태우는|태운|태울|태움)", "'적용한다', '입력한다'"),
    (OBJ, r"(?:박는다|박았다|박아(?:서|야|\s?둔|\s?두)?|박고|박으면|박는|박은|박을|박음)", "'고정한다', '설정한다'"),
    (OBJ, r"(?:짠다|짰다|짜(?:서|야)|짜고|짜면|짜는|짠|짤|짬)", "'작성한다', '설계한다'"),
    (OBJ, r"(?:모은다|모았다|모아(?:서|야)?|모으고|모으면|모으는|모은|모을|모음)", "'수집한다'"),
    (OBJ, r"(?:만든다|만들었다|만들어(?:서|야)?|만들고|만들면|만드는|만든|만들|만듦|만듬)", "'구축한다', '개발한다', '생성한다'"),
    (OBJ, r"(?:붙인다|붙였다|붙여(?:서|야)?|붙이고|붙이면|붙이는|붙인|붙일|붙임)", "'부여한다', '레이블링한다'"),
    (OBJ, r"(?:고친다|고쳤다|고쳐(?:서|야)?|고치고|고치면|고치는|고친|고칠|고침)", "'수정한다', '보정한다'"),
    (OBJ, r"(?:잡는다|잡았다|잡아(?:서|야)?|잡고|잡으면|잡는|잡은|잡을|잡음)", "'설정한다'"),
    (OBJ, r"(?:써|해)\s?(?:본다|봤다|보았다|보고|보면|보는|본|볼|봄)", "'적용한다', '시도한다'"),
    (OBJ, r"알아\s?(?:본다|봤다|보았다|보고|보면|보는|본|볼|봄)", "'조사한다', '규명한다'"),
)
# 한 문장에 겹치면 헤지 연쇄로 본다. 능력을 뜻하는 '~할 수 있다'는 넣지 않는다.
# '일 수 있'은 '줄일 수 있'(능력)과 겹칠 수 있어 R(검토)로만 쓴다. '것 같은'(예시)은 넣지 않는다.
HEDGE = re.compile(
    r"것으로\s?(?:보이|보인|판단|사료|예상|추정)|으?로\s?보(?:이|인)|수\s?있을\s?것|일\s?수\s?있|가능성이\s?있"
    r"|것\s?같(?:다|음|아|습)"
)
# 비유로 쓰인 경우만 잡는다. '초석 배관', '나침반 센서'처럼 사물을 가리키는 말은 잡지 않는다.
METAPHOR = (
    NB + r"(?:초석|청사진|나침반|마중물|디딤돌|이정표|밑거름)(?:이|가|을|를|으로|로)?\s?(?:될|되|된|역할|삼|제시|마련|다지|세우|그리)"
    + r"|" + NB + r"(?:날개를\s?달|첫\s?단추|물꼬를\s?트)"
)
HEDGE_MIN = 2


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
    # 도메인에서 쓰지 않는 동사
    _rule("domain-verb", COUNT, "V", "도메인에서 쓰지 않는 동사다. '집계한다', '산출한다'로 쓴다", True),
    *(_rule("domain-verb", particle + forms + END, "V", f"구어 동사다. {hint}로 쓴다", True) for particle, forms, hint in CASUAL_VERBS),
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
        + r"|시사하는\s?바가\s?크|핵심적인\s?역할|결정적인\s?역할)",
        "R",
        "크기만 키운 수식어인지 본다. 같은 문장이나 인용에 근거·수치가 있으면 둔다",
    ),
    _rule(
        "metaphor",
        METAPHOR,
        "R",
        "흐린 비유다. 비유가 가리키는 내용을 직접 쓴다",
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
BIEUP = 17  # 받침 ㅂ의 종성 번호
NOUN_YO = frozenset("개수주소요교")  # 개요, 수요, 주요, 소요, 요요, 교요 같은 명사의 '요' 앞 글자

REGISTER_NAMES = {"haera": "해라체 '~다'", "gaejo": "개조식 '~함, ~임'", "hapsho": "합쇼체 '~습니다'", "haeyo": "해요체 '~요'"}


def doc_type(path: Path) -> str | None:
    """.md 문서 frontmatter의 type을 문서 종류(paper, report, proposal)로 바꾼다. 해당하지 않으면 None."""
    if path.suffix.lower() not in MARKDOWN_EXT:
        return None
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            head = fh.read(FRONT_MATTER_BYTES).replace("\r\n", "\n")
    except OSError:
        return None
    front = FRONT_MATTER.match(head)
    found = FRONT_TYPE.search(front.group(1)) if front else None
    return DOC_TYPES.get(re.sub(r"\s+", "", found.group(1)).lower()) if found else None


def profile_for(path: Path, configured: str | None, declared: str | None = None) -> str:
    """declared: 프로젝트 설정(documents)이 이 문서에 정한 종류. 있으면 보고서·논문 기준이다."""
    if declared:
        return "academic"
    if configured in PROFILES:
        return configured
    return "academic" if path.suffix.lower() in ACADEMIC_EXT or doc_type(path) else "general"


def expected_register(path: Path, declared: str | None = None) -> str | None:
    """문서 종류가 정한 종결 방식. 제안서·계획서는 개조식이다. 정해지지 않았으면 None(문서에서 많이 쓴 방식을 따른다)."""
    return "gaejo" if (declared or doc_type(path)) == "proposal" else None


def collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _mask_quotes(line: str) -> str:
    """인용문을 같은 길이의 공백으로 가린다. 위치가 그대로라 원문에서 문맥을 바로 자를 수 있다."""
    return QUOTED.sub(lambda m: " " * len(m.group(0)), line)


def _context(line: str, start: int, end: int) -> str:
    return line[max(0, start - CONTEXT_CHARS) : end + CONTEXT_CHARS].strip()


def _has_final(char: str) -> bool:
    return HANGUL.match(char) is not None and (ord(char) - 0xAC00) % 28 != 0


def _final(char: str) -> int | None:
    """한글 한 글자의 종성 번호(받침이 없으면 0). 한글이 아니면 None."""
    return (ord(char) - 0xAC00) % 28 if len(char) == 1 and HANGUL.match(char) else None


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
    if tail.endswith(("니다", "니까")) and _final(tail[-3:-2]) == BIEUP:
        return "hapsho"  # 합니다, 했습니다, 입니까. '아니다'처럼 앞 글자에 받침 ㅂ이 없으면 합쇼체가 아니다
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


def _register_hits(line: str, masked: str, register: str | None, strict: bool) -> list[StyleHit]:
    """종결 방식 혼입. strict는 문서 종류(type: proposal)가 종결 방식을 정한 경우다. 그때만 개조식 문서의 해라체를 알린다."""
    hits = []
    target = REGISTER_NAMES.get(register or "", "문서의 종결 방식")
    for start, end in _sentences(masked):
        kind = ending_type(masked[start:end])
        mixed = (kind == "haeyo" and register != "haeyo") or (kind == "hapsho" and register in ("haera", "gaejo"))
        haera_in_gaejo = strict and kind == "haera" and register == "gaejo"
        if not mixed and not haera_in_gaejo:
            continue
        tail_start = max(start, end - 12)
        word = line[tail_start:end].strip()
        if haera_in_gaejo:
            hint = "개조식 문서에 해라체 '~다'가 섞였다. '~함, ~임'으로 끝내거나, 어색하면 명사로 끝낸다"
            hits.append(StyleHit("register", "R", word, hint, _context(line, tail_start, end)))
            continue
        hint = f"{REGISTER_NAMES[kind]}가 섞였다. {target}으로 맞춘다"
        hits.append(StyleHit("register", "V", word, hint, _context(line, tail_start, end)))
    return hits


def _hedge_hits(line: str) -> list[StyleHit]:
    hits = []
    for start, end in _sentences(line):
        found = list(HEDGE.finditer(line, start, end))
        if len(found) >= HEDGE_MIN:
            first, last = found[0], found[-1]
            hint = "헤지가 한 문장에 겹친다. 근거만큼만 한 번 낮추고, 근거가 충분하면 단정한다"
            hits.append(StyleHit("hedge", "R", line[first.start() : last.end()], hint, _context(line, first.start(), last.end())))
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


def _line_hits(line: str, profile: str, register: str | None, strict: bool) -> list[StyleHit]:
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
        hits += _register_hits(line, masked, register, strict)
    if masked.count("—") >= 2:
        hits.append(StyleHit("em-dash", "R", "—", "em dash(—)가 한 줄에 여러 번 나온다. 쉼표나 괄호, 문장 분리로 바꾼다", line[:30]))
    hits += _of_chain_hits(masked) + _hedge_hits(masked)
    return hits + _long_sentence_hits(masked)


def check_lines(
    lines: list[str], profile: str, register: str | None = None, strict: bool = False
) -> list[tuple[int, StyleHit]]:
    """(줄 번호, 결과) 목록. 줄 번호는 1부터. 대구와 당위 반복은 전체 줄을 보고 센다."""
    found: list[tuple[int, StyleHit]] = []
    contrasts: list[tuple[int, StyleHit]] = []
    musts: list[tuple[int, StyleHit]] = []
    for no, raw in enumerate(lines, 1):
        line = collapse(raw)
        if not line:
            continue
        found += [(no, hit) for hit in _line_hits(line, profile, register, strict)]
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


def find_style_hits(text: str, profile: str, register: str | None = None, strict: bool = False) -> list[StyleHit]:
    return [hit for _no, hit in check_lines(text.split("\n"), profile, register, strict)]


def check_file(path: Path, profile: str, declared: str | None = None) -> list[tuple[int, StyleHit]]:
    text = read_prose(path)
    expected = expected_register(path, declared) if profile == "academic" else None
    register = (expected or dominant_register(text)) if profile == "academic" else None
    return check_lines(text.split("\n"), profile, register, strict=expected is not None)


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
            project = find_project(path)
            declared = project.doc_type_for(path) if project else None
            profile = args.profile or profile_for(path, project.profile if project else None, declared)
            for no, hit in check_file(path, profile, declared):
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
