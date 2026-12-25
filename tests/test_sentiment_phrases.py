"""낱말만으로는 감정이 정해지지 않는 문형("야근이 줄었다"와 "인력이 줄었다")을 확인한다."""
import unittest

from survey_insight.preprocessing import normalize_text
from survey_insight.sentiment import _compiled_lexicon, analyze_text_sentiment, load_sentiment_lexicon
from survey_insight.preprocessing import tokenizer_source


class SentimentPhraseTests(unittest.TestCase):
    def check(self, cases: list[tuple[str, str]]) -> None:
        for text, expected in cases:
            with self.subTest(text=text):
                result = analyze_text_sentiment(text)
                self.assertEqual(result.polarity_label, expected, [(e.term, e.weight) for e in result.evidence_spans])
                for evidence in result.evidence_spans:
                    self.assertEqual(normalize_text(text)[evidence.start:evidence.end], evidence.text)

    def test_same_verb_reads_differently_for_burdens_and_resources(self) -> None:
        self.check([
            ("야근이 줄었습니다", "positive"), ("인력이 줄었습니다", "negative"),
            ("업무량이 작년보다 많이 늘었습니다", "negative"), ("교육 기회가 늘었습니다", "positive"),
            ("회의가 너무 많습니다", "negative"), ("급여가 동종 기관보다 적습니다", "negative"),
            ("회의 시간이 줄었습니다", "positive"), ("휴식 시간이 줄었습니다", "negative"),
            ("야근이 줄지 않았습니다", "negative"), ("업무 부담을 줄였습니다", "positive"),
        ])

    def test_decrease_reverses_a_dictionary_word(self) -> None:
        self.check([
            ("스트레스가 많이 줄었습니다", "positive"), ("스트레스가 줄지 않았습니다", "negative"),
            ("불편한 점이 사라졌습니다", "positive"), ("인사에 불만이 적지 않습니다", "negative"),
            ("도움이 적습니다", "negative"), ("신뢰가 떨어졌습니다", "negative"),
            ("복지가 좋기는커녕 최악입니다", "negative"), ("도움은커녕 방해만 됩니다", "negative"),
        ])

    def test_things_that_should_have_happened(self) -> None:
        self.check([
            ("의견이 반영되지 않습니다", "negative"), ("소통이 잘 되지 않습니다", "negative"),
            ("성과를 내도 인정받지 못합니다", "negative"), ("개선될 기미가 보이지 않습니다", "negative"),
            ("건의해도 바뀌는 게 없습니다", "negative"), ("약속이 지켜지지 않습니다", "negative"),
            ("개선할 점이 없습니다", "neutral"), ("의견이 반영되지 않는 것은 아닙니다", "neutral"),
            ("예약이 정리돼 실험이 끊기지 않습니다", "neutral"),
        ])

    def test_absence_depends_on_what_is_absent(self) -> None:
        self.check([
            ("쉴 곳이 없습니다", "negative"), ("평가 기준이 없습니다", "negative"), ("상의 없이 결정합니다", "negative"),
            ("업무에 지장이 없습니다", "positive"), ("나무랄 데 없습니다", "positive"), ("야근이 거의 없습니다", "positive"),
            ("작년과 차이가 없습니다", "neutral"), ("이용한 적이 없습니다", "neutral"),
        ])

    def test_favours_and_refusals(self) -> None:
        self.check([
            ("팀장이 의견을 잘 들어 줍니다", "positive"), ("교육 시간을 근무로 인정해 줍니다", "positive"),
            ("요청해도 들어 주지 않습니다", "negative"), ("인원을 늘려 줘요", "neutral"),
        ])

    def test_wishes_requests_and_plans_are_not_experience(self) -> None:
        self.check([
            ("야근을 줄여 주세요", "neutral"), ("인력을 늘려 주세요", "neutral"), ("업무가 줄었으면 좋겠습니다", "neutral"),
            ("공정한 평가가 필요합니다", "neutral"), ("좋은 인재를 뽑아야 합니다", "neutral"),
            ("평가 기준이 공개되어야 합니다", "neutral"), ("문제를 해결해야 합니다", "negative"),
        ])

    def test_program_names_are_not_feelings(self) -> None:
        self.check([
            ("직장 내 괴롭힘 예방 교육을 받았습니다", "neutral"), ("스트레스 관리 프로그램을 운영합니다", "neutral"),
            ("위험성 평가를 실시했습니다", "neutral"), ("종합감사를 준비하고 있습니다", "neutral"),
            ("감사 부서에서 근무합니다", "neutral"), ("승진 추천 기준이 바뀌었습니다", "neutral"),
            ("안전 장비를 지급받았습니다", "neutral"), ("유연근무를 이용하고 있습니다", "neutral"),
            ("도와주셔서 감사합니다", "positive"), ("동료에게 추천합니다", "positive"),
        ])

    def test_changes_count_only_when_they_happened(self) -> None:
        self.check([
            ("예산이 삭감되었습니다", "negative"), ("급여가 인상되었습니다", "positive"), ("재택근무가 폐지되었습니다", "negative"),
            ("급여 인상", "neutral"), ("인력 확대가 필요합니다", "neutral"), ("개선된 제도를 안내합니다", "neutral"),
            ("인력 충원이 이루어졌습니다", "positive"), ("방음이 안 됩니다", "negative"), ("입사한 지 1년이 안 됐습니다", "neutral"),
        ])

    def test_idioms(self) -> None:
        self.check([
            ("이보다 좋을 수 없습니다", "positive"), ("이보다 나쁠 수 없습니다", "negative"), ("더 바랄 것이 없습니다", "positive"),
            ("예전만 못합니다", "negative"), ("예전보다 낫습니다", "positive"), ("예전이 낫습니다", "negative"),
            ("말뿐입니다", "negative"), ("기대 이상입니다", "positive"), ("일할 맛이 안 납니다", "negative"),
        ])

    def test_personal_facts_are_not_complaints(self) -> None:
        self.check([("배우자가 없습니다", "neutral"), ("자격증이 없습니다", "neutral"), ("제약이 없지는 않습니다", "negative")])

    def test_dictionary_words_do_not_match_inside_other_words(self) -> None:
        # "과다"가 '과'+'이다'로, "세심"이 '세 시'로 풀려 등록되면 아래 문장에 감정이 생긴다.
        self.check([
            ("인사이동은 1월과 7월에 있습니다", "neutral"), ("회의는 오후 세 시에 시작합니다", "neutral"),
            ("교통비는 5천 원만 지급합니다", "neutral"), ("종이로 준비하고 있습니다", "neutral"),
        ])
        registered = {entry.term for options in _compiled_lexicon(tokenizer_source()).values() for _, entry in options}
        self.assertEqual(registered, {entry.term for entry in load_sentiment_lexicon()})


if __name__ == "__main__":
    unittest.main()
