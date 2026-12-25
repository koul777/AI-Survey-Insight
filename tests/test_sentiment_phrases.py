"""낱말만으로는 감정이 정해지지 않는 문형("야근이 줄었다"와 "인력이 줄었다")을 확인한다."""
import unittest
from unittest.mock import patch

from survey_insight.preprocessing import Morpheme, _settle_kiwi, analyze_morphemes, normalize_text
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

    def test_other_splits_by_newer_models_or_machines_give_the_same_reading(self) -> None:
        # 형태소 모델 0.24는 "세심하다"를 '세'로, "업무량"을 '업무'+'량'으로 푼다. 맥의 0.23은 '되게'를 부사로 푼다.
        def split(*parts: tuple[str, str, int, int]):
            return tuple(Morpheme(*part) for part in parts)

        _compiled_lexicon(tokenizer_source())
        cases = [
            ("업무량이 늘었습니다", "negative", split(("업무", "NNG", 0, 2), ("량", "NNG", 2, 3), ("이", "JKS", 3, 4),
                                               ("늘", "VV", 5, 6), ("었", "EP", 6, 7), ("습니다", "EF", 7, 10))),
            ("말도 안 되게 유익한 교육", "positive", split(("말", "NNG", 0, 1), ("도", "JX", 1, 2), ("안", "MAG", 3, 4), ("되게", "MAG", 5, 7),
                                                 ("유익", "NNG", 8, 10), ("하", "XSA", 10, 11), ("\u11ab", "ETM", 10, 11), ("교육", "NNG", 12, 14))),
        ]
        for text, expected, tokens in cases:
            with self.subTest(text=text), patch("survey_insight.sentiment.analyze_morphemes", return_value=tokens):
                self.assertEqual(analyze_text_sentiment(text).polarity_label, expected)

        def shortened(phrase: str):
            return split(("세", "VA", 0, 1)) if phrase == "세심하다" else analyze_morphemes(phrase)

        with patch("survey_insight.sentiment.analyze_morphemes", side_effect=shortened):
            index = _compiled_lexicon.__wrapped__(tokenizer_source())
        self.assertNotIn(("세",), [signature for options in index.values() for signature, _ in options])

    def test_splits_that_changed_in_newer_models_are_brought_back_to_one_shape(self) -> None:
        """0.24의 풀이를 그대로 넣는다. "어려움 없이"가 부정이 되고 "빠른데 불친절해요"의 앞뒤가 나뉘지 않았다."""
        def forms(*parts: tuple[str, str, int, int]) -> list[tuple[str, str]]:
            tokens = _settle_kiwi([Morpheme(*part) for part in parts])
            self.assertEqual([token.start for token in tokens], sorted(token.start for token in tokens))
            return [(token.form, token.tag) for token in tokens]

        self.assertEqual(forms(("어렵", "VA", 0, 3), ("음", "EC", 2, 3), ("없", "VA", 4, 5), ("이", "EC", 5, 6)),
                         [("어렵", "VA"), ("음", "ETN"), ("없", "VA"), ("이", "EC")])
        self.assertEqual(forms(("번거", "XR", 0, 2), ("롭", "XSA", 2, 3), ("지만", "EC", 3, 5)), [("번거롭", "VA"), ("지만", "EC")])
        self.assertEqual(forms(("빠르", "VA", 0, 2), ("ᆫ", "ETM", 1, 2), ("데", "NNB", 2, 3), ("불", "XPN", 4, 5)),
                         [("빠르", "VA"), ("ᆫ데", "EC"), ("불", "XPN")])
        self.assertEqual(forms(("찾", "VV", 0, 1), ("기", "ETN", 1, 2), ("편해", "NNG", 3, 5), ("요", "JX", 5, 6)),
                         [("찾", "VV"), ("기", "ETN"), ("편", "XR"), ("하", "XSA"), ("어", "EF"), ("요", "JX")])
        # 띄어 쓴 '데'와 조사가 붙은 '데'는 곳이나 일을 뜻하는 명사다.
        for untouched in (
            (("쓰", "VV", 0, 1), ("는", "ETM", 1, 2), ("데", "NNB", 3, 4), ("시간", "NNG", 5, 7)),
            (("아프", "VA", 0, 2), ("ᆫ", "ETM", 1, 2), ("데", "NNB", 2, 3), ("가", "JKS", 3, 4)),
            (("심해", "NNG", 0, 2), ("탐사", "NNG", 3, 5)),
        ):
            self.assertEqual(forms(*untouched), [(form, tag) for form, tag, _start, _end in untouched])

        self.check([
            ("어려움 없이 적응했습니다", "positive"), ("절차가 번거롭지만 괜찮습니다", "mixed"),
            ("승인은 빠른데 대신 일할 사람이 없어요", "mixed"), ("최신 정보 찾기 편해요", "positive"), ("냄새가 심해요", "negative"),
        ])


if __name__ == "__main__":
    unittest.main()
