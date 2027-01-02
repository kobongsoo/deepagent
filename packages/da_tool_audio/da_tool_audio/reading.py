#----------------------------------------------------------------------
# 글 속의 숫자 · 기호 · 약어를 소리 내어 읽는 말로 (DA-049 FR-003)
# - '예산 42,000,000원' → '예산 사천이백만 원', '14:30~16:00' → '오후 두 시 삼십 분부터 네 시까지'
# - 왜 프로그램이 하나 : 숫자를 그대로 넣으면 음성 모델이 8문장 중 3개를 틀리게 읽었고, Qwen4 에 바꾸게 하면 12개 중 4개를 틀렸음 (2027-01-02)
# - 반대 방향(읽은 수 → 숫자)은 da_recording 의 spoken.py
#
# 호출 예시
# spoken, numbers = to_spoken('예산 42,000,000원')          # '예산 사천이백만 원', ['사천이백만']
# spoken, _ = to_spoken('MPower 안내', readings={'MPower': '엠파워'})
#----------------------------------------------------------------------
import re

__all__ = ["native_number", "read_digits", "read_readings", "sino_number", "to_spoken"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
DIGITS = "영일이삼사오육칠팔구"
PHONE_DIGITS = "공일이삼사오육칠팔구"                    # 전화번호의 0 은 '공'
BIG_UNITS = ["", "만", "억", "조", "경"]
NATIVE_ONES = ["", "한", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉"]      # 단위 앞에서의 모양
NATIVE_TENS = ["", "열", "스물", "서른", "마흔", "쉰", "예순", "일흔", "여든", "아흔"]
MONTHS = {6: "유월", 10: "시월"}                        # 그 밖은 한자어 그대로
MAX_NATIVE = 99                                       # 이보다 크면 '이백십오 개' 처럼 한자어로 읽음
MAX_DIGITS = 16                                       # 이보다 긴 숫자는 한 자씩 (번호)

LETTER_NAMES = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ",
                        "에이 비 씨 디 이 에프 지 에이치 아이 제이 케이 엘 엠 엔 오 피 큐 알 에스 티 유 브이 더블유 엑스 와이 제트".split()))
# 글자대로 읽지 않거나 음성 모델이 잘못 읽는 말
WORDS = {"ChatGPT": "챗 지피티", "NASA": "나사", "KOTRA": "코트라", "LAN": "랜", "RAM": "램", "PIN": "핀", "OK": "오케이", "3D": "쓰리디", "2D": "투디",
         "5G": "파이브지", "4G": "포지", "B2B": "비투비", "B2C": "비투씨", "No.": "넘버 ", "vs": "대"}
LATIN_UNITS = {"Gbps": "기가비피에스", "Mbps": "메가비피에스", "km/h": "킬로미터", "㎞/h": "킬로미터", "kWh": "킬로와트시", "kW": "킬로와트", "MW": "메가와트", "km": "킬로미터", "cm": "센티미터", "mm": "밀리미터", "kg": "킬로그램", "mg": "밀리그램",
               "ml": "밀리리터", "mL": "밀리리터", "GB": "기가바이트", "MB": "메가바이트", "TB": "테라바이트", "KB": "킬로바이트", "GHz": "기가헤르츠", "MHz": "메가헤르츠",
               "Hz": "헤르츠", "dB": "데시벨", "m²": "제곱미터", "m2": "제곱미터", "㎡": "제곱미터", "㎥": "세제곱미터", "㎞": "킬로미터", "㎝": "센티미터", "㎜": "밀리미터",
               "㎏": "킬로그램", "℃": "도", "°C": "도", "%p": "퍼센트포인트", "%P": "퍼센트포인트", "%": "퍼센트", "％": "퍼센트", "‰": "퍼밀", "m": "미터", "g": "그램",
               "t": "톤", "L": "리터", "ℓ": "리터", "W": "와트", "V": "볼트", "A": "암페어"}

# 고유어로 세는 단위 (뒤에 다른 글자가 이어져 딴 말이 되는 것은 아래 정규식에서 거름)
NATIVE_UNITS = ("시간", "군데", "가지", "사람", "마리", "켤레", "그루", "송이", "자루", "차례", "묶음", "상자", "박스", "꾸러미", "번째", "개", "명", "건", "대", "번", "곳",
                "권", "장", "살", "벌", "잔", "병", "통", "배", "척", "채", "쌍", "달", "줄", "칸", "팀", "시")
# 위 단위로 시작하지만 한자어로 읽는 말 : 3개월 · 2개년 · 20대 직원 · 3번 출구 · 2장 총칙 · 1시즌 · 제3장
SINO_AFTER = re.compile(r"개월|개년|개\s?연도|대\s?(?:직원|고객|남성|여성|남녀|초반|중반|후반|인구|청년)|번\s?(?:출구|항목|문항|문제|창구|버스|국도|안건|게이트|선수|자리|회의실|방|부터)"
                        r"|장\s?(?:총칙|보칙|부칙|제)|시즌|건강|명령|통계|배당|팀장|장관|대비|대로|번지|번호|병동|병상|권역|채널|차원")
# 길이 · 횟수 · 차례를 나타내는 한자어 단위 (앞의 수와 한 칸 띄움)
SINO_UNITS = ("개월", "개년", "퍼센트포인트", "퍼센트", "페이지", "학년", "분기", "단계", "교시", "주년", "주차", "주간", "일간", "년간", "년도", "년차", "년", "일", "분", "초", "원", "달러", "유로", "엔",
              "위안", "회차", "회", "차례", "차", "주", "층", "쪽", "호선", "호", "인분", "인", "세", "위", "점", "도", "부", "평", "톤", "리터", "미터", "킬로", "조", "항", "절", "편", "장", "번", "대",
              "명", "개", "건", "배", "권", "통", "병", "곳", "시")

NUMBER = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
AMOUNT = rf"(?:(?:{NUMBER})\s?(?:천만|백만|십만|만|억|조)\s?)*(?:{NUMBER})(?:천만|백만|십만|[조억만천백십])?"      # '3억 2,000만' · '5천만' · '1,287,500'
DATE_DOT = r"(?:\.(?=[가-힣(]|\s?[~∼～〜]|\s(?:부터|까지|자|에)))?"            # 날짜 뒤의 점 => 문장을 끝내는 마침표는 남김
DAY_NAME = r"(?:\s?\(([월화수목금토일])(?:요일)?\))?"
FULL_DATE = re.compile(rf"(?<![\d.\-])((?:19|20)\d\d)\s?[.\-/]\s?(0?[1-9]|1[0-2])\s?[.\-/]\s?(3[01]|[12]\d|0?[1-9])(?!\d){DATE_DOT}{DAY_NAME}")
SHORT_DATE = re.compile(rf"(?<![\d./\-])(1[0-2]|0?[1-9])[/.](3[01]|[12]\d|0?[1-9])\.?\s?\(([월화수목금토일])(?:요일)?\)")
SLASH_DATE = re.compile(r"(?<![\d./\-])(1[0-2]|0?[1-9])/(3[01]|[12]\d|0?[1-9])(?=\s?(?:까지|부터|에\s|자\s|일자|~))")
YEAR_MONTH = re.compile(rf"(?<![\d.\-])((?:19|20)\d\d)\s?[.\-/]\s?(0[1-9]|1[0-2])(?![\d\-/]|\.\d){DATE_DOT}")
KOREAN_DAY = re.compile(r"(\d{1,2})일\s?\(([월화수목금토일])\)")
CLOCK = r"(?<![\d:])([01]?\d|2[0-4]):([0-5]\d)(?::([0-5]\d))?(?![\d:])"
CLOCK_ONE = re.compile(rf"(오전|오후|낮|밤|새벽|저녁|아침)?\s?{CLOCK}")
CLOCK_RANGE = re.compile(rf"(오전|오후|낮|밤|새벽|저녁|아침)?\s?{CLOCK}\s?[~∼～〜\-–]\s?(오전|오후|낮|밤|새벽|저녁|아침)?\s?{CLOCK}(?:\s?까지)?")
PHONE = re.compile(r"(?<![\d\-])(?:\(?(0\d{1,2})\)?[\-.\s)]\s?(\d{3,4})[\-.](\d{4})|(1[5-9]\d\d)-(\d{4})|(\d{3})-(\d{2})-(\d{5})|(\d{6})-([\d*]{7}))(?![\d\-])")
QUANTITY_RANGE = re.compile(rf"({AMOUNT})(\s?[가-힣a-zA-Z%℃㎡]{{0,4}}?)\s?[~∼～〜]\s?({AMOUNT})(\s?(?:{'|'.join(re.escape(unit) for unit in LATIN_UNITS)}|{'|'.join(SINO_UNITS)}|{'|'.join(NATIVE_UNITS)}))?(?:\s?까지)?")
TILDE = re.compile(r"(\S)\s?[~∼～〜]\s?(?=\S)")
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩"
ORDINALS = ["첫째", "둘째", "셋째", "넷째", "다섯째", "여섯째", "일곱째", "여덟째", "아홉째", "열째"]
ARTICLE_CIRCLED = re.compile(rf"(조(?:의\s?\d+)?)\s?([{CIRCLED}])")
ARTICLE = re.compile(r"(제\s?)?(\d+)(조|항|호|절|편|장)의\s?(\d+)(?!\d)")
ORDER_NUMBER = re.compile(rf"제\s?(\d+)(?:\s?({'|'.join(SINO_UNITS)}))?")
AMOUNT_UNIT = re.compile(rf"(?<![\d.])({AMOUNT})(\s?)({'|'.join(re.escape(unit) for unit in LATIN_UNITS)}|{'|'.join(NATIVE_UNITS)}|{'|'.join(SINO_UNITS)})?")
SCALES = ("천만", "백만", "십만", "조", "억", "만", "천", "백", "십")
# [bong][2027-01-02] 가린 자리의 모양 → 읽는 말 (위에서부터). 가린 말은 모두 받침 없이 끝나므로 뒤의 조사도 맞춤
MASKED_SHAPES = [(r"[A-Za-z0-9]○{2,}@[A-Za-z0-9.\-]*[A-Za-z0-9]", "가린 메일 주소"),
                 (r"(?<![가-힣A-Za-z\d○\-])(?=[\d\-]*○{2})(?=[○\-]*\d)[\d○]+(?:[\- ]?[\d○]+)*", "가린 번호"),
                 (r"(?<=[시군구읍면동리로길도] )○{3}(?!○)", "가린 주소"),
                 (r"(?<![가-힣○])([가-힣])○{1,3}(?![○\d])", r"\1 모")]
PARTICLE = r"(?P<particle>(?:으로|은|이|을|과)(?![가-힣]))?"
PARTICLES = {"으로": "로", "은": "는", "이": "가", "을": "를", "과": "와"}
ACRONYM = re.compile(r"(?<![A-Za-z])([A-Z]{1,5})(?![A-Za-z])")


#----------------------------------------------------------------------
# 한자어 수 -in : 42000000 -out: '사천이백만' (0 → '영')
#----------------------------------------------------------------------
def _small_number(value:int)->str:
    words = ""
    for size, unit in [(1000, "천"), (100, "백"), (10, "십"), (1, "")]:
        digit = value // size % 10
        if digit == 0:
            continue
        words += unit if digit == 1 and unit != "" else DIGITS[digit] + unit      # '일천' 이 아니라 '천'
    return words


def sino_number(value:int)->str:
    if value == 0:
        return DIGITS[0]
    parts:list = []
    place = 0
    while value > 0:
        chunk = value % 10_000
        if chunk > 0:
            words = _small_number(chunk)
            is_just_man = chunk == 1 and place == 1 and value < 10_000       # '일만' 이 아니라 '만'
            parts.insert(0, ("" if is_just_man else words) + BIG_UNITS[place])
        value //= 10_000
        place += 1
    return " ".join(parts)


# 고유어 수 (단위 앞의 모양) -in : 48 -out: '마흔여덟', 20 → '스무', 21 → '스물한'
def native_number(value:int)->str:
    assert 1 <= value <= MAX_NATIVE, f'value is wrong:{value}'
    if value == 20:
        return "스무"
    return NATIVE_TENS[value // 10] + NATIVE_ONES[value % 10]


# 한 자씩 -in : '345' -out: '삼사오' -option : names = PHONE_DIGITS 면 0 을 '공' 으로
def read_digits(text:str, names:str=PHONE_DIGITS)->str:
    return "".join(names[int(letter)] if letter.isdigit() else "" for letter in text)


# '12.5' → '십이 점 오', '1,005' → '천오', '007' → '공공칠'
def _plain_number(text:str)->str:
    whole, _, tail = text.replace(",", "").partition(".")
    if len(whole) > MAX_DIGITS or (len(whole) > 1 and whole.startswith("0")):      # 번호라서 한 자씩
        words = read_digits(whole)
    else:
        words = sino_number(int(whole))
    if tail != "":
        words += " 점 " + read_digits(tail, names=DIGITS)
    return words


#----------------------------------------------------------------------
# 만 · 억이 섞인 수 -in : '3억 2,000만' -out: '삼억 이천만', '5천만' → '오천만', '1만' → '만'
#----------------------------------------------------------------------
def _amount(text:str)->str:
    words:list = []
    for number, scale in re.findall(rf"({NUMBER})\s?({'|'.join(SCALES)})?", text):
        is_hidden_one = number == "1" and scale in ("만", "천", "백", "십", "천만", "백만", "십만")       # '일만' 이 아니라 '만'
        words.append(("" if is_hidden_one else _plain_number(number)) + scale)
    return " ".join(words)


#----------------------------------------------------------------------
# 바꾸는 일 한 번 => 바꾼 수를 따로 모아 둠 (되받아 적은 글과 견줄 때 씀, FR-018)
#----------------------------------------------------------------------
class _Reader:

    def __init__(self):
        self.numbers:list = []

    # 수 적어 두기 -out: 받은 말 그대로
    def note(self, words:str)->str:
        self.numbers.append(words)
        return words

    def month(self, number:str)->str:
        value = int(number)
        return MONTHS.get(value, sino_number(value) + "월")

    def date(self, year:str, month:str, day:str, name)->str:
        words = [] if year == "" else [sino_number(int(year)) + "년"]
        words += [self.month(month), sino_number(int(day)) + "일"]
        text = self.note(" ".join(words))
        return f'{text} {name}요일' if name else text

    def clock(self, half, hour:str, minute:str, second, skip_half:bool=False)->str:
        value = int(hour)
        if not half and not skip_half:
            half = "오후" if 12 <= value < 24 else "오전"
        if value > 12:
            value -= 12
        name = "영" if value == 0 else native_number(value)
        words = f'{name} 시'
        if int(minute) > 0:
            words += f' {sino_number(int(minute))} 분'
        if second and int(second) > 0:
            words += f' {sino_number(int(second))} 초'
        self.note(words)
        return f'{half} {words}' if half else words

    def clock_range(self, found:re.Match)->str:
        half, hour, minute, second, end_half, end_hour, end_minute, end_second = found.groups()
        start = self.clock(half, hour, minute, second)
        is_same_half = not end_half and (half is not None or (int(hour) < 12) == (int(end_hour) < 12))
        end = self.clock(end_half, end_hour, end_minute, end_second, skip_half=is_same_half)
        return f' {start}부터 {end}까지'

    # 전화 · 사업자 · 주민등록번호 => 한 자씩, 묶음 사이를 쉼
    def phone(self, found:re.Match)->str:
        groups = [read_digits(group) for group in found.groups() if group]
        for group in groups:
            self.note(group)
        return ", ".join(group for group in groups if group != "")

    # 수 하나와 단위 -in : '48', '켤레', 뒤에 이어지는 글
    def quantity(self, amount:str, unit:str, after:str)->str:
        is_whole = re.fullmatch(r"\d+", amount) is not None
        value = int(amount) if is_whole and len(amount) <= 2 and not (len(amount) == 2 and amount.startswith("0")) else 0
        is_native = unit in NATIVE_UNITS and 1 <= value <= MAX_NATIVE and SINO_AFTER.match(unit + after) is None
        if unit == "시" and value > 12:                         # '14시' 는 십사 시
            is_native = False
        if unit == "시간" and value >= 20:                      # '24시간' 은 이십사 시간
            is_native = False
        if unit == "대" and value >= 20 and value % 10 == 0 and re.match(r"\s?(?:이상|이하|가|는|의|에서|와|를)", after) and value < 100:
            is_native = is_native and False                    # '30대가' 는 나이
        if unit == "번" and value == 1:
            is_native = is_native and re.match(r"\s?(?:더|씩|만|에|도|의|이상)", after) is not None      # '1번' 은 일 번, '1번 더' 는 한 번 더
        words = native_number(value) if is_native else _amount(amount)
        return self.note(words)

    # 수 + 단위 바꾸기 (정규식이 찾은 것 하나)
    def amount_unit(self, found:re.Match)->str:
        amount, unit = found.group(1).rstrip(), found.group(3) or ""
        after = found.string[found.end():]
        # 영어 단위 바로 뒤에 영어가 이어지면 단위가 아님 ('3Mbps', '5Apple')
        if unit in LATIN_UNITS and re.match(r"[A-Za-z]", unit[-1]) and re.match(r"[A-Za-z0-9]", after):
            return self.quantity(amount, "", after) + " " + unit
        words = self.quantity(amount, unit, after)
        if unit == "":
            return words + (" " if re.match(r"[A-Za-z]", after) else found.group(2))
        if unit in ["km/h", "㎞/h"]:
            return f'시속 {words} {LATIN_UNITS[unit]}'
        if unit in LATIN_UNITS:
            # 단위 뒤의 낱말이 붙어 있으면('3%인상') 조사인지 낱말인지 모르므로 그대로 둠
            return f'{words} {LATIN_UNITS[unit]}'
        return f'{words} {unit}'


#----------------------------------------------------------------------
# 읽는 법 파일의 글 → 목록 (US5) -in : 'MPower = 엠파워\n# 설명' -out: {'MPower': '엠파워'}
# => 한 줄에 하나. '#' 으로 시작하는 줄과 빈 줄은 건너뛰고, 모양이 틀린 줄이 있으면 ValueError
#----------------------------------------------------------------------
def read_readings(text:str)->dict[str, str]:
    readings:dict = {}
    for number, line in enumerate(text.lstrip("\ufeff").splitlines(), start=1):
        clean = line.strip()
        if clean == "" or clean.startswith("#"):
            continue
        written, mark, spoken = clean.partition("=")
        if mark == "" or written.strip() == "" or spoken.strip() == "":
            raise ValueError(f'{number}번째 줄은 "적힌 말 = 읽는 말" 모양이어야 합니다')
        readings[written.strip()] = spoken.strip()
    return readings


# 정해 둔 말 바꾸기 (긴 말 먼저. 영어는 낱말 전체가 같을 때만 => 'AI' 가 'AIR' 를 바꾸지 않게)
def _apply_words(text:str, words:dict)->str:
    for written in sorted(words, key=len, reverse=True):
        head = r"(?<![A-Za-z0-9])" if re.match(r"[A-Za-z0-9]", written) else ""
        tail = r"(?![A-Za-z0-9])" if re.search(r"[A-Za-z0-9]$", written) else ""
        text = re.sub(head + re.escape(written) + tail, lambda found, spoken=words[written]: spoken, text)
    return text


#----------------------------------------------------------------------
# 글 → 읽는 말
# -in : text = '예산 42,000,000원 (2027-01-15까지)'
# -option : readings = 사용자가 정한 읽는 법 {'MPower': '엠파워'} => 가장 먼저 씀 (FR-020)
# -out: (spoken:str, numbers:list = 바꾼 수들 ['사천이백만', …] 나온 차례)
#----------------------------------------------------------------------
def to_spoken(text:str, readings:dict | None=None)->tuple[str, list[str]]:
    reader = _Reader()
    # 0) [bong][2027-01-02] 가린 자리 ('홍○○' · '010-○○○○-5678') => 기호를 빼면 '공일공-마이너스 …' 처럼 엉뚱하게 읽힘 (DA-048)
    spoken = _read_masked(text)
    # 1) 정해 둔 읽는 법 → 흔한 말
    spoken = _apply_words(spoken, readings or {})
    spoken = _apply_words(spoken, WORDS)
    spoken = re.sub(r"([A-Za-z0-9._\-]+)@([A-Za-z0-9.\-]+)", lambda found: found.group(0).replace("@", " 골뱅이 ").replace(".", " 점 "), spoken)
    spoken = re.sub(r"\(주\)|㈜", "주식회사 ", spoken)

    # 2) 모양이 정해진 것 : 전화 → 시각 → 날짜 (뒤의 규칙이 쪼개지 않게 먼저)
    spoken = PHONE.sub(reader.phone, spoken)
    spoken = CLOCK_RANGE.sub(reader.clock_range, spoken)
    spoken = re.sub(r"까지에(?=\s)", "까지", spoken)                                     # '14:30~16:00에' → '…까지'
    spoken = CLOCK_ONE.sub(lambda found: " " + reader.clock(*found.groups()), spoken)
    spoken = FULL_DATE.sub(lambda found: reader.date(*found.groups()), spoken)
    spoken = SHORT_DATE.sub(lambda found: reader.date("", *found.groups()), spoken)
    spoken = SLASH_DATE.sub(lambda found: reader.date("", found.group(1), found.group(2), None), spoken)
    spoken = YEAR_MONTH.sub(lambda found: reader.note(f'{sino_number(int(found.group(1)))}년 {reader.month(found.group(2))}'), spoken)
    spoken = KOREAN_DAY.sub(r"\1일 \2요일", spoken)
    spoken = re.sub(r"(?<!\d)'(\d\d)\s?년", lambda found: reader.note(sino_number(int(found.group(1)))) + "년", spoken)

    # 3) 조항 번호 · 동그라미 숫자
    spoken = ARTICLE_CIRCLED.sub(lambda found: f'{found.group(1)} 제{CIRCLED.index(found.group(2)) + 1}항', spoken)
    spoken = re.sub(rf"([{CIRCLED}])\s?", lambda found: ORDINALS[CIRCLED.index(found.group(1))] + ", ", spoken)
    spoken = ARTICLE.sub(lambda found: f'{"제" if found.group(1) else ""}{reader.note(sino_number(int(found.group(2))))}{found.group(3)}의 {reader.note(sino_number(int(found.group(4))))}', spoken)
    spoken = ORDER_NUMBER.sub(lambda found: f'제{reader.note(_plain_number(found.group(1)))}{found.group(2) or ""}', spoken)

    # 4) 범위 '3~5명' → '세 명에서 다섯 명', '10~15%' → '십에서 십오 퍼센트'
    spoken = QUANTITY_RANGE.sub(_split_range, spoken)

    # 5) 부호 · 분수 · 비율 · 금액 기호
    spoken = re.sub(r"(?<![\d가-힣A-Za-z\-])[-−–△]\s?(?=\d)", "마이너스 ", spoken)
    spoken = re.sub(r"(?<![\d가-힣A-Za-z])[+](?=\d)", "플러스 ", spoken)
    spoken = re.sub(r"(?:₩|￦)\s?(\d[\d,]*)", r"\1원", spoken)
    spoken = re.sub(rf"\$\s?({AMOUNT})", r"\1달러", spoken)
    spoken = re.sub(r"(?<![\d/])([1-4])/4\s?분기", lambda found: f'{reader.note(sino_number(int(found.group(1))))} 사분기', spoken)      # '1/4분기' 는 분수가 아님
    spoken = re.sub(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])(?=\s?(?:분기|수준|이상|이하|정도|로\s))", _fraction(reader), spoken)
    spoken = re.sub(r"(?<![\d:])(\d{1,2})\s?:\s?(\d{1,2})(?![\d:])", lambda found: f'{reader.note(sino_number(int(found.group(1))))} 대 {reader.note(sino_number(int(found.group(2))))}', spoken)

    # 6) 달 · 나이 같은 붙는 단위, 그 밖의 수
    spoken = re.sub(r"(?<!\d)(1[0-2]|0?[1-9])월(?![가-힣]*급)", lambda found: reader.note(reader.month(found.group(1))), spoken)
    spoken = re.sub(r"(?<![\d.])(\d+)((?:\.\d+){2,})(?!\d)", lambda found: reader.note(" 점 ".join(sino_number(int(part)) for part in found.group(0).split("."))), spoken)      # 판 번호 1.2.3
    spoken = re.sub(r"(?<=\d)[-–/](?=\d)", ", ", spoken)                                # '3-2' → '삼, 이'
    spoken = re.sub(r"(?<=[A-Za-z])-(?=\d)", " ", spoken)                               # 'A-204' → '에이 이백사'
    spoken = re.sub(r"(?<=[A-Za-z])(?=\d)", " ", spoken)
    spoken = AMOUNT_UNIT.sub(reader.amount_unit, spoken)
    spoken = re.sub(r"[0-9]", lambda found: reader.note(DIGITS[int(found.group(0))]), spoken)        # 남은 숫자가 없게

    # 7) 약어와 기호
    spoken = ACRONYM.sub(lambda found: "".join(LETTER_NAMES[letter] for letter in found.group(1)), spoken)
    spoken = re.sub(r"(?<=[가-힣])&(?=[가-힣])", "앤", spoken).replace("&", " 앤 ")
    spoken = TILDE.sub(r"\1에서 ", spoken)
    spoken = re.sub(r"\s?[·ㆍ∙/→⇒]\s?", ", ", spoken)
    spoken = spoken.replace("※", "참고로, ").replace("×", " 곱하기 ")
    spoken = re.sub(r"\s?[(\[{〈《「『]\s?", ", ", spoken)
    spoken = re.sub(r"\s?[)\]}〉》」』]\s?(?=[.,!?]|$|[은는이가을를의에와과도로])", "", spoken, flags=re.MULTILINE)
    spoken = re.sub(r"\s?[)\]}〉》」』]\s?", ", ", spoken)
    spoken = re.sub(r"[*_`#|■□●○◆◇▶▷▲▼△◦~^<>\"“”‘’]", "", spoken)

    # 8) 겹친 쉼표와 빈칸 정리
    spoken = re.sub(r"(?:\s*,){2,}", ",", spoken)
    spoken = re.sub(r"[ \t]+", " ", spoken)
    spoken = re.sub(r" ([.,!?])", r"\1", spoken)
    spoken = re.sub(r"^[ ,]+|[ ,]+$", "", spoken, flags=re.MULTILINE)
    return spoken, reader.numbers


#----------------------------------------------------------------------
# [bong][2027-01-02] 개인정보를 가린 자리를 말로 => '홍○○은' → '홍 모는', '010-○○○○-5678' → '가린 번호' (남은 숫자도 읽지 않음)
#----------------------------------------------------------------------
def _read_masked(text:str)->str:
    if "○" not in text:
        return text
    for pattern, words in MASKED_SHAPES:
        text = re.sub(pattern + PARTICLE, lambda found, words=words: found.expand(words) + PARTICLES.get(found.group("particle"), ""), text)
    return text


# 범위의 앞쪽에도 단위를 붙여 두 수로 나눔 (단위를 읽는 것은 다음 규칙이 함)
def _split_range(found:re.Match)->str:
    start, start_unit, end, end_unit = found.group(1), found.group(2) or "", found.group(3), found.group(4) or ""
    unit = end_unit.strip()
    if start_unit.strip() != "":                                # '3개월~6개월', '1월~3월'
        return f'{start}{start_unit}에서 {end}{end_unit}'
    if unit in LATIN_UNITS or unit == "":                       # '10~15%' → '십에서 십오 퍼센트'
        return f'{start}에서 {end}{end_unit}'
    return f'{start}{unit}에서 {end}{end_unit}'


# '3/4분기' → '사분의 삼 분기'
def _fraction(reader:_Reader):
    def read(found:re.Match)->str:
        top, bottom = sino_number(int(found.group(1))), sino_number(int(found.group(2)))
        return reader.note(f'{bottom} 분의 {top}') + " "
    return read
