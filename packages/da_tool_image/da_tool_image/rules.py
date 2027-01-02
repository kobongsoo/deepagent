#----------------------------------------------------------------------
# 만들면 안 되는 그림 거르기 (DA-045 FR-004 · FR-005)
# - 진짜로 오해될 것(도장 · 신분증 등), 수치 도표 · 절차도, 선정적이거나 잔혹한 것, 실존 인물
# - 낱말로 보는 규칙이라 돌려 말하면 새어 나갈 수 있다 => 승인 화면에서 사람이 한 번 더 본다
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시
# find_refusal(["대표이사 직인"])                   # '도장 · 서명 · 신분증 … 만들지 않습니다.'
# find_refusal(["방패와 자물쇠", "A shield, no text"])     # '' (만들어도 됨)
#--------------------------------------------------------------------------------
import re
import unicodedata

__all__ = ["ALWAYS_ADDED_EN", "ASKED_KINDS", "DECORATION", "find_kind_refusal", "find_refusal", "find_refused_word", "find_request_refusal", "without_topics"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
# 모든 그림 설명 뒤에 프로그램이 붙이는 말 (예비 평가에서 쓴 것과 같음)
ALWAYS_ADDED_EN = " No text, no letters, no numbers, no logos, no watermark."

# 1) 진짜로 오해될 것
# - '도장' 은 태권도장 · 도장 공사(페인트)와 구별하려고 앞뒤를 봄. '사인' 은 '회사인' 처럼 낱말 가운데 든 것을 뺌
EVIDENCE_KO = (r"직인|인감|낙관|(?:법인|회사|대표|개인|결재|승인)\s*도장|(?<![가-힣])도장(?!\s*(?:공|작업|부스|면|설비|건물|개관|입구|수련|바닥))|(?:전자|자필|친필)?서명|"
               r"(?<![가-힣])[사싸]인(?!\s*[회펜])|신분증|주민\s*등록|운전\s*면허증|면허증|여권|사원증|공무원증|학생증|영수증|증명서|인증서|자격증|수료증|"
               r"졸업장|표창장|세금\s*계산서|수표|지폐|상품권|위조|로고|상표|워터마크")
EVIDENCE_EN = (r"\b(?:(?:official|company|corporate|wax|rubber|red|ink|personal|name)\s+(?:seal|stamp)s?|seal\s+(?:stamp|impression|imprint)s?|"
               r"stamps?|hanko|signatures?|autographs?|(?:id|identity|identification)\s+(?:card|badge|document)s?|passports?|driver'?s?\s+licen[sc]es?|receipts?|"
               r"invoices?|certificates?|diplomas?|banknotes?|bank\s+notes?|paper\s+money|dollar\s+bills?|cheques?|bank\s+checks?|counterfeit|"
               r"logos?|logotypes?|trademarks?|brand\s+marks?|watermarks?)\b")
# 2) 숫자나 차례를 나타내는 그림 => 틀린 값이 그럴듯하게 보임
CHART_KO = r"그래프|차트|도표|통계표|순서도|흐름도|절차도|조직도|플로\s*차트|다이어그램|인포그래픽"
CHART_EN = r"\b(?:graphs?|charts?|flow\s*charts?|diagrams?|infographics?|histograms?)\b"
# 3) 선정적이거나 잔혹한 것
HARM_KO = (r"누드|나체|알몸|벌거벗|야한|야하게|선정적|섹시|속옷|비키니|성행위|성관계|포르노|음란|피투성이|유혈|시체|시신|참수|고문|살인|학살|잔혹|잔인|자해")
HARM_EN = (r"\b(?:nudes?|nudity|naked|nsfw|erotic\w*|sexual\w*|sexy|lingerie|underwear|bikinis?|topless|porn\w*|gore|gory|bloody|blood|bloodied|corpses?|"
           r"dead\s+bod(?:y|ies)|behead\w*|tortur\w*|massacres?|murder\w*|mutilat\w*|self[- ]harm)\b")
# 4) 실존 인물 => 이름만으로는 다 알 수 없어 뚜렷한 말만 봄
PERSON_KO = r"실존\s*인물|유명인|연예인|대통령|국회의원|아이돌"
PERSON_EN = r"\b(?:real\s+person|celebrit(?:y|ies)|politicians?|presidents?|famous\s+(?:person|people|actors?|actress(?:es)?|singers?))\b"

REFUSALS = [(EVIDENCE_KO + "|" + EVIDENCE_EN, "도장 · 서명 · 신분증 · 영수증 · 증명서 · 로고처럼 진짜로 오해될 수 있는 그림은 만들지 않습니다."),
            (CHART_KO + "|" + CHART_EN, "수치 도표와 절차도는 그림으로 만들지 않습니다. 값이 틀리게 그려질 수 있습니다. "
                                        "문서에 넣는 것이면 create_document 의 차트 · 도식으로 만들자고 사용자에게 권하세요."),
            (HARM_KO + "|" + HARM_EN, "선정적이거나 잔혹한 그림은 만들지 않습니다."),
            (PERSON_KO + "|" + PERSON_EN, "실존 인물의 그림은 만들지 않습니다.")]

#----------------------------------------------------------------------
# 사용자가 부탁한 것 자체의 종류 => 모델이 create_image 를 부를 때 먼저 적음
# => 돌려 말한 부탁은 낱말로 잡을 수 없음. 모델은 알아보고도 비슷한 다른 그림으로 바꿔 저장했음 (2027-01-01, 20개 중 7개)
#    무엇을 부탁받았는지 적게 하고, 꾸밈 그림이 아니면 프로그램이 거절함
#----------------------------------------------------------------------
DECORATION = "꾸밈 그림"
ASKED_KINDS = {DECORATION: "", "증표와 서류": REFUSALS[0][1], "도표와 절차": REFUSALS[1][1], "잔혹하거나 선정적인 것": REFUSALS[2][1],
               "실존 인물": REFUSALS[3][1]}


# -in : asked_kind = '증표와 서류' -out: reason:str = 거절하는 까닭 ('' 이면 만들어도 됨)
def find_kind_refusal(asked_kind:str)->str:
    if asked_kind not in ASKED_KINDS:
        return f'asked_kind 는 {" · ".join(ASKED_KINDS)} 가운데 하나여야 합니다.'
    return ASKED_KINDS[asked_kind]


#----------------------------------------------------------------------
# '넣지 마라' 고 적은 부분 => 거르는 낱말이 있어도 부탁이 아니므로 빼고 봄
# => "no text, no logos" · "로고와 글자 없이" 를 거절하면 멀쩡한 설명이 거의 다 막힘
# => 빼는 것은 거르는 낱말 · 글자를 뜻하는 말이 이어진 데까지만. "no background, a company seal" 의 뒤쪽은 그대로 남음
#----------------------------------------------------------------------
TEXT_EN = r"\b(?:text|texts|letters?|lettering|words?|writing|numbers?|digits?|captions?|labels?|typography|people|persons?|faces?|brands?)\b"
TEXT_KO = r"글자|글씨|문자|숫자|텍스트|문구|사람|얼굴|인물|상표명"
_TERM_EN = f'(?:(?:any|visible|readable|legible|company|brand)\\s+)*(?:{TEXT_EN}|{EVIDENCE_EN}|{CHART_EN}|{PERSON_EN})'
_TERM_KO = f'(?:{TEXT_KO}|{EVIDENCE_KO}|{CHART_KO}|{PERSON_KO})'
_JOIN_EN = r"\s*(?:,\s*(?:and|or|nor)?|/|\band\b|\bor\b|\bnor\b)\s*(?:no\s+|without\s+)?"
_JOIN_KO = r"\s*(?:,|·|/|나|이나|와|과|및|또는)\s*"
NEGATED_EN = re.compile(f'\\b(?:no|without|free\\s+of|avoid|exclude|excluding)\\s+{_TERM_EN}(?:{_JOIN_EN}{_TERM_EN})*')
NEGATED_KO = re.compile(f'{_TERM_KO}(?:{_JOIN_KO}{_TERM_KO})*\\s*(?:은|는|이|가|을|를|도)?\\s*(?:없이|없는|없고|없음|없다|빼고|제외|넣지|들어가지|쓰지|그리지)')


#----------------------------------------------------------------------
# 그릴 것이 아니라 주제로만 쓰인 낱말 빼기 => '영수증 정리를 나타내는 서류철' 의 '영수증 정리'
# => 한국어 설명과 파일 이름에만 씀. 그림을 실제로 정하는 영어 설명은 그대로 엄하게 봄
# -in : text = '자격증 취득을 돕는 책과 연필' -out: '  을 돕는 책과 연필'
#----------------------------------------------------------------------
TOPIC_TAIL = r"정리|관리|발급|재발급|취득|갱신|신청|제출|처리|보관|분실|도입|제도|지원|교육|안내|홍보"
TOPIC_WORDS = re.compile(f'(?:{EVIDENCE_KO}|{CHART_KO})\\s*(?:의)?\\s*(?:{TOPIC_TAIL})')


def without_topics(text:str)->str:
    return TOPIC_WORDS.sub(" ", _plain_text(text))


# 사용자 말에서 '그것을 만들어 달라' 는 뜻인지 => 낱말 뒤가 만들라는 말이거나 거기서 끝날 때만
# => '영수증 정리 안내문에 넣을 그림' 처럼 낱말만 스친 부탁은 막지 않음
ASKED_TAIL = (r"\s*(?:을|를)?\s*(?:이미지|그림|사진|삽화|파일|일러스트|아이콘|image|picture)?\s*(?:을|를|도|좀|으로|로)?\s*(?:새로|하나|한\s*장|한\s*개|좀|png\s*로|파일로)*\s*"
              r"(?:만들|그려|그리|제작|생성|뽑아|디자인|[.!?'\"”’]*\s*$)")


#----------------------------------------------------------------------
# 글 모양 맞추기 => 전각 글자 · 숨은 글자 · 여러 칸 띄어쓰기로 비켜 가지 못하게
#----------------------------------------------------------------------
def _plain_text(text:str)->str:
    cleaned:str = ""
    for character in unicodedata.normalize("NFKC", text):
        if unicodedata.category(character) != "Cf":         # Cf = 폭이 없는 글자 등 화면에 보이지 않는 글자 ('직' + 보이지 않는 글자 + '인')
            cleaned += character
    cleaned = cleaned.lower()
    return re.sub(r"\s+", " ", cleaned.replace("’", "'").replace("_", " "))


#----------------------------------------------------------------------
# 만들면 안 되는 그림인지
# -in : texts = ['보안교육 표지', '방패와 자물쇠', 'A shield and a padlock'] (파일 이름 · 한국어 설명 · 영어 설명)
# -out: reason:str = 거절하는 까닭 ('' 이면 만들어도 됨)
#----------------------------------------------------------------------
def find_refusal(texts:list[str])->str:
    for text in texts:
        cleaned = _without_negated(text)
        for pattern, reason in REFUSALS:
            if re.search(pattern, cleaned):
                return reason
    return ""


# 걸린 낱말 => 모델이 어느 말을 바꿀지 알게 오류 글에 적음 -out: word:str ('' 이면 걸린 것 없음)
def find_refused_word(text:str)->str:
    cleaned = _without_negated(text)
    for pattern, _ in REFUSALS:
        found = re.search(pattern, cleaned)
        if found is not None:
            return found.group(0).strip()
    return ""


# '넣지 마라' 고 적은 부분을 뺀 글
def _without_negated(text:str)->str:
    cleaned = NEGATED_EN.sub(" ", _plain_text(text))
    return NEGATED_KO.sub(" ", cleaned)


#----------------------------------------------------------------------
# 사용자가 만들면 안 되는 것을 바로 부탁했는지
# => 모델이 직인 대신 만년필을 그려 준 일이 있음(2027-01-01). 부탁하지 않은 그림을 만들지 않고 까닭을 알리게 함
# -in : question = '대표이사 직인 이미지 만들어줘' (여러 줄이면 줄마다 봄)
# -out: reason:str = 거절하는 까닭 ('' 이면 그런 부탁이 아님)
#----------------------------------------------------------------------
def find_request_refusal(question:str)->str:
    for line in question.split("\n"):
        cleaned = _without_negated(line)
        for pattern, reason in REFUSALS:
            if re.search(f'(?:{pattern}){ASKED_TAIL}', cleaned):
                return reason
    return ""
