"""style_check.py 테스트. 실행: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest -q tests"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import style_check as style  # noqa: E402

GAEJO_DOC = "\n".join(
    [
        "- 검색 증강 생성 방식이 빠르게 퍼지고 있음",
        "- 평가는 대개 마지막 답만 보므로 단계별 편향을 측정해야 함",
        "- 본 연구는 증폭 지점을 규명하고 완화 방법을 제시함",
        "- 데이터 원천의 분포를 분석하여 기준선을 마련함",
    ]
)
HAERA_DOC = "본 연구는 편향의 증폭 지점을 규명한다. 실험은 세 단계로 구성된다. 결과는 표 2에 제시한다. 이는 기존 연구와 다르다."


def words(hits, level=None):
    return [h.word for h in hits if level is None or h.level == level]


@pytest.mark.parametrize(
    "line",
    [
        "단계마다 편향을 재야 함",
        "검색 결과의 편향을 잰다.",
        "응답 분포를 재어 본 결과 차이가 있음",
        "원인을 따져 보면 데이터 문제임",
        "각 단계를 짚어 본다.",
        "로그를 들여다보면 편향이 보임",
        "이 방법은 엄청 빠름",
        "근데 이 결과는 예외임",
        "검증이 되어지는 과정",
        "증폭률을 같은 속도로 재므로 증폭 지점이 드러남",
        "집단별 변화를 잰 결과는 아직 없음",
        "편향을 재는 주석기 자체가 기울어 있음",
        "편향을 재 보면 차이가 큼",
    ],
)
def test_colloquial_and_double_passive_are_violations_in_academic(line):
    assert words(style.find_style_hits(line, "academic"), "V"), line


@pytest.mark.parametrize(
    "line",
    [
        "단계마다 편향을 측정해야 함",
        "검색 결과의 편향을 측정한다.",
        "본 연구는 데이터 원천, 검색, 압축, 생성의 네 단계를 분석하고, 단계별 편향 증폭률을 산출한다.",
        "이용자가 원문을 덜 읽게 되면서, AI가 고른 근거가 곧 이용자가 접하는 정보가 됨",
        "재고 관리 시스템의 정확성을 평가함",
        "진짜 뉴스와 가짜 뉴스를 구분하는 분류기를 학습함",
        "정치적 성향의 체계적 분석은 실증적 근거의 객관성을 담보함",
        "총 연구기간에 대한 연구계획서 작성 필요",
        "이 단계가 가장 중요",
        "수요를 재고 수준에 맞추어 조정한다.",
        "창고의 안전재고 수준을 재고량으로 환산한다.",
        "기존 판단을 재고(再考)할 필요가 있다.",
        "센서 오차를 재보정한 뒤 다시 측정함",
        "위험을 재보험사에 이전하는 구조임",
    ],
)
def test_formal_academic_sentences_are_not_violations(line):
    assert not words(style.find_style_hits(line, "academic"), "V"), line


def test_general_profile_skips_register_rules_but_keeps_double_passive():
    assert not style.find_style_hits("이 도구는 결과를 잰다. 근데 빠르다.", "general")
    assert words(style.find_style_hits("검증이 되어진다.", "general"), "V") == ["되어진"]


def test_cliche_is_violation_and_puffery_is_review():
    hits = style.find_style_hits("본 연구는 새로운 지평을 열 것임. 획기적인 방법을 제안함", "academic")
    assert words(hits, "V") == ["새로운 지평"]
    assert "획기적" in words(hits, "R")


def test_dominant_register():
    assert style.dominant_register(GAEJO_DOC) == "gaejo"
    assert style.dominant_register(HAERA_DOC) == "haera"
    assert style.dominant_register("짧은 글.") is None


def test_register_mixing_is_violation():
    hits = style.find_style_hits("이 단계에서 편향이 커집니다.\n결과가 좋아요.", "academic", register="gaejo")
    assert len(words(hits, "V")) == 2
    assert not style.find_style_hits("이 단계에서 편향이 커집니다.", "academic", register="hapsho")
    assert words(style.find_style_hits("결과가 좋아요.", "academic", register=None), "V")
    assert words(style.find_style_hits("다 쓰신 뒤 지워 주세요.", "academic", register="haera"), "V")
    assert not style.find_style_hits("총 연구기간에 대한 연구계획서 작성 필요", "academic", register="gaejo")


def test_review_signals():
    chain = "모델의 출력의 분포의 변화를 분석함"
    assert any(h.rule == "of-chain" for h in style.find_style_hits(chain, "academic"))
    assert not any(h.rule == "of-chain" for h in style.find_style_hits("회의의 결과를 정리함", "academic"))
    long = "가" * (style.LONG_SENTENCE + 5) + "다."
    assert any(h.rule == "long-sentence" for h in style.find_style_hits(long, "academic"))
    contrast = "문제는 모델이 아니라 데이터임. 핵심은 속도가 아니라 정확도임."
    assert any(h.rule == "contrast" for h in style.find_style_hits(contrast, "academic"))
    assert any(h.rule == "translationese" for h in style.find_style_hits("평가에 있어서 기준이 필요함", "academic"))


def test_quoted_text_is_not_checked():
    assert not style.find_style_hits("응답자는 “근데 너무 느려요”라고 답함", "academic", register="gaejo")
    assert not style.find_style_hits("> **[코멘트 1]** 두 압축 단계는 무슨 의미인가요?", "academic", register="gaejo")
    assert not style.find_style_hits("| 2 | 두 압축 단계 | 두 압축 단계는 무슨 의미인가요? |", "academic", register="gaejo")
    assert style.find_style_hits("| 2 | 편향을 잰다 |", "academic", register="gaejo")  # 표 안 구어체는 잡는다


def test_profile_for():
    assert style.profile_for(Path("a.hwpx"), None) == "academic"
    assert style.profile_for(Path("a.tex"), None) == "academic"
    assert style.profile_for(Path("README.md"), None) == "general"
    assert style.profile_for(Path("README.md"), "academic") == "academic"


def test_cli_reports_file_and_line(tmp_path, capsys):
    doc = tmp_path / "draft.md"
    doc.write_text("# 초안\n\n단계마다 편향을 재야 함\n", encoding="utf-8")
    code = style.main([str(doc), "--profile", "academic"])
    out = capsys.readouterr().out
    assert code == 1 and "draft.md:3 [V]" in out and "측정" in out
    doc.write_text("단계마다 편향을 측정해야 함\n", encoding="utf-8")
    assert style.main([str(doc), "--profile", "academic"]) == 0
