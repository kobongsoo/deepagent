#----------------------------------------------------------------------
# 개인정보 찾기 · 가리기 (DA-048)
# - 설치 : 없음 (표준 라이브러리만)
# - 출처 : 찾기 규칙은 cli_decide src/server/sensitive_types.py (MD-038) 를 2027-01-01 복사.
#          더한 것은 MORE_LABELS 와 맨 아래 '표의 이름 열 · 가리기' 부분
#----------------------------------------------------------------------
# 왜 규칙(정규식)으로만 찾나:
#   => 글을 다른 곳으로 보내지 않고 1ms 안에 끝난다. 형식이 있는 값(주민번호 · 카드 …)은 규칙으로 충분하다
#   => 인명은 '성명 칸' · '직함 앞' · '표의 이름 열' 만 잡는다 (문장 속 이름은 놓칠 수 있음 => 사람이 미리보기로 확인)
# 주의 : 찾은 값(value)은 메모리에서만 쓴다. 로그 · 기록에 넣지 말 것
#----------------------------------------------------------------------
# 호출 예시
# from da_core import count_private, mask_private
# count_private("담당자: 홍길동 010-1234-5678")          # {'phone': 1, 'person': 1}
# mask_private("담당자: 홍길동 010-1234-5678")           # ('담당자: 홍○○ 010-○○○○-5678', ['홍○○', '010-○○○○-5678'], {'phone': 1, 'person': 1})
#----------------------------------------------------------------------
import re
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

__all__ = ["MASK_MARK", "PRIVATE_LABELS", "count_private", "counts_text", "mask_private", "private_names", "private_values"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
# 붙임표로 쓰이는 글자들 (문서 변환 · OCR 에서 여러 모양이 나옴)
DASH = r"[-‐‑‒–—−－]"
MASK_CHARS = r"*＊xX●■○"      # 이미 가린 자리에 쓰는 글자

# 우리나라 성씨 (인구가 많은 순 + 드문 성 일부). 이 글자로 시작할 때만 이름 후보로 봄
SURNAMES = set("라김이박최정강조윤장임한오서신권황안송류유전홍고문양손배백허남심노하곽성차주우구민진지엄채원천방공현함변염여추도소석선설마길연위표명기반왕금옥육인맹제모탁국어은편용예경봉사부가복태목형피두감음빈동온호범좌팽승간상시갈단견당화창")
COMPOUND_SURNAMES = ("남궁", "황보", "제갈", "사공", "선우", "서문", "독고", "동방")

# 이름 칸을 알리는 말
NAME_LABELS = ("성명", "성 명", "이름", "이 름", "담당자", "작성자", "신청인", "신청자", "피의자", "피해자", "피고인",
               "참고인", "진술인", "예금주", "대표자", "보호자", "환자명", "수신인", "발신인", "대상자", "징계대상자",
               "성함", "기안자", "검토자", "결재자", "설계자", "승인자", "도면작성자")

MORE_LABELS = "출장자|참석자|참가자|예약자|수령인|수령자|신고자|발표자|강사|회원명|직원명"

# [bong][2027-01-01] 공문에서 놓치던 것들 : '담당: 김동욱' (표 머리글의 '담당' 은 부서가 많아 뺌) · '대표이사 김인수'
COLON_LABELS = MORE_LABELS + "|담당|담당자명|대표"
# 지역번호 없이 적은 번호는 이 말 뒤에서만 전화번호로 봄 ('전화: 2141-4141', 'FAX 2141-4119')
PHONE_LABELS = r"(?:전화(?:번호)?|팩스(?:번호)?|연락처|휴대폰|대표번호|직통|(?<![A-Za-z])(?:TEL|FAX|Tel|Fax|tel|fax|T|F)(?![A-Za-z]))"
# 주소 : 시 · 도와 시 · 군 · 구까지는 남기고 그 뒤(도로 이름 · 동 · 번지 · 건물 · 층 · 호)를 가림
REGIONS = (r"(?:서울|부산|대구|인천|광주|대전|울산)(?:특별시|광역시|시)?|경기도?|강원(?:특별자치도|도)?|충청[남북]도|충[남북]|"
           r"전라[남북]도|전북특별자치도|전[남북]|경상[남북]도|경[남북]|제주(?:특별자치도|도)?")
REGION_HEAD = rf"(?<![가-힣])(?:(?:{REGIONS})[ ]*(?:[가-힣]{{1,4}}[시군구][ ]*){{1,2}}|세종(?:특별자치시|시)?[ ]*)"
STREET = r"(?:[가-힣]{1,5}[읍면][ ]*)?[가-힣][가-힣\d]{0,9}(?:로|길|동|리|가)[ ]*(?:\d+번?길[ ]*)?\d[\d-]*(?:번길[ ]*\d[\d-]*|번지)?"
NOT_COUNT = r"(?![\d-]|[ ]?(?:개|명|건|년|월|회|차|시간|분|원|%|인|배|곳))"            # '…로 3개 기업' 은 주소가 아님
BUILDING = (r"(?:[ ,(]{0,4}(?:[A-Za-z]{1,10}[ ]+)?[가-힣A-Za-z\d]{0,12}"
            r"(?:동|호|층|빌딩|타워|[스뉴]?퀘어|센터|아파트|빌라|오피스텔|맨션|상가|플라자|프라자|파크|밸리|회관|[로길]\d*)(?![가-힣])\)?)*")

# 이름 뒤에 붙는 직함 · 호칭 (긴 것부터 견줘야 '부장' 이 '부장검사' 를 먼저 먹지 않음)
JOB_TITLES = ("부장검사", "부장판사", "선임연구원", "책임연구원", "수석연구원", "연구원", "주무관", "사무관", "서기관", "이사관",
              "행정관", "비서관", "조사관", "수사관", "감독관", "부사장", "부회장", "부대표", "부장", "차장", "과장", "대리", "사원",
              "주임", "계장", "팀장", "실장", "국장", "처장", "본부장", "센터장", "소장", "원장", "단장", "의원", "위원장", "위원",
              "사장", "회장", "대표이사", "대표", "이사", "상무", "전무", "교수", "박사", "변호사", "검사", "판사", "교사",
              "대위", "소령", "중령", "대령", "중위", "소위", "준장", "소장", "상사", "중사", "하사", "병장", "상병", "일병", "이병",
              "경위", "경감", "경정", "경사", "경장", "순경", "간호사", "의사", "기사", "씨", "님", "군", "양")

# 이름처럼 생겼지만 이름이 아닌 낱말 (부서 · 업무 · 흔한 말)
NOT_NAMES = set((
    "인사 정보 전산 기획 정책 재무 총무 영업 홍보 감사 법무 구매 자재 생산 품질 연구 개발 설계 시설 안전 보안 운영 지원 관리 행정 "
    "예산 회계 경리 경영 전략 사업 기술 교육 복지 민원 문화 환경 도시 건설 교통 주택 세무 징수 조사 수사 공보 의회 국제 통상 외교 국방 "
    "이번 이전 이후 이상 이하 이내 해당 담당 선임 책임 수석 전임 신임 현임 소속 주요 주관 주무 부서 기관 지역 지방 중앙 서울 부산 대구 인천 광주 대전 울산 "
    "세종 경기 강원 충북 충남 전북 전남 경북 경남 제주 전체 전문 전담 고객 기타 상기 상세 성과 성별 성명 이름 주소 주민 연락 연락처 전화 "
    "전화번호 주민번호 생년월일 신청 신규 변경 지정 확인 확정 작성 작성일 승인 검토 검토일 서명 날인 기재 기입 기록 공개 비공개 비밀 대외비 보고 "
    "보고서 계획 계획서 결과 결과서 명단 목록 현황 개인 개인정보 공통 미정 미상 없음 있음 여부 구분 직급 직책 직위 직함 소장 "
    "도면 부품 표제란 제목 번호 날짜 일자 일시 장소 안내 안내문 고지 공지 공고 문의 문의처 정규 정식 임시 임원 임직원 직원 사원 우리 여러 모든 "
    "선생 고위 상급 하급 하위 상위 최고 최종 최초 최근 지난 지난해 오전 오후 오늘 유관 유지 양성 양식 강사 강의 방문 방법 방침 "
    "부동산 금융 금액 은행 전기 전자 기계 토목 건축 소방 통신 조직 조달 계약 입찰 원가 용역 공사 공정 공동 공용 "
    "사용자 이용자 구매자 배송 배우자 보호자 가족 자녀 부모 동의 동명 허가 인가 심사 심의 의결 추진 추가 표준 표시 "
    "강력 강남 강당 강원도 경찰 소방 보건 학교 임상 임대 임차 정기 정밀 정부 정치 조경 조합 조교 조기 조리 장기 장애 장비 장학 이용 이송 최신 최저 추후 "
    "성명란 주민등록 등록 등록번호 외국인 내국인 국적 여권 차량 차종 주차 원본 사본 문서 문자 서류 서식 전결 대결 기안 시행 "
).split())

# 띄어 쓴 이름 '홍 길 동' : 이름 칸 바로 뒤에서만
SPACED_NAME = r"[가-힣][ \u3000]{1,3}[가-힣](?:[ \u3000]{1,3}[가-힣])?"
# 이름 뒤에 바로 붙을 수 있는 조사 (그 밖의 한글이 이어지면 다른 낱말로 봄)
PARTICLES = r"(?:님|은|는|이|가|을|를|의|에게|께서|께|과|와|도|만|및|으로|로|에|입니다|이다|이며|이고|인)?(?![가-힣])"
AFTER_TITLE = rf"(?={PARTICLES})"
# 두 글자 이름은 드물고 '현장 소장' · '민간 위원' 같은 일반 낱말이 훨씬 많다 => 가장 흔한 성씨일 때만 봄 (칸에 ':' 이 있으면 모두 봄)
SHORT_NAME = r"[김이박최정강조윤장임][가-힣]"
# 글자 수마다 뒤에 조사까지 맞는지 본다. 3 → 4 → 2 순서라야 '방정환의' 에서 '방정환' 만, '김은이' 는 세 글자를 모두 잡음
NAME_THEN_PARTICLE = rf"(?:[가-힣]{{3}}(?={PARTICLES})|[가-힣]{{4}}(?={PARTICLES})|{SHORT_NAME}(?={PARTICLES}))"


#------------------------------------------------------------------
# 민감값 유형 하나
# - token_prefix : MD-036 가명 토큰 머리말 ('주민번호' → <주민번호_1>)
# - patterns     : 찾는 규칙들. 'value' 이름 그룹이 있으면 그 부분만, 없으면 전체가 값
# - validator    : 형식이 맞아도 버릴지 정하는 검사 (None 이면 검사 없음)
#------------------------------------------------------------------
@dataclass(frozen=True)
class SensitiveType:
    name:str
    label_ko:str
    token_prefix:str
    patterns:tuple = field(repr=False)
    validator:Optional[Callable[[str], bool]] = field(default=None, repr=False)


#------------------------------------------------------------------
# 찾은 값 하나 (value 는 메모리에서만)
#------------------------------------------------------------------
@dataclass
class SensitiveMatch:
    type:str
    start:int
    end:int
    value:str = field(repr=False)   # repr 에서 뺌 => print · 예외 글에 원래 값이 섞이지 않게


#------------------------------------------------------------------
# 글에서 숫자만 뽑는다.
# -in : text:str = '800101-1234567'
# -out: digits:str = '8001011234567'
#------------------------------------------------------------------
def only_digits(text:str) -> str:
    return re.sub(r"\D", "", text)


#------------------------------------------------------------------
# 카드번호 검증 숫자(Luhn)가 맞는지. 이미 일부를 가린 번호면 검사하지 않고 True
# -in : value:str = '4111-1111-1111-1111'
# -out: is_valid:bool
#------------------------------------------------------------------
def is_valid_card(value:str) -> bool:
    if re.search(f"[{MASK_CHARS}]", value):
        return True
    total = 0
    for idx, digit_text in enumerate(reversed(only_digits(value))):
        digit = int(digit_text)
        if idx % 2 == 1:        # 뒤에서 짝수 번째 숫자는 두 배
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


#------------------------------------------------------------------
# 계좌번호로 볼지 : 숫자 10~14자리이고, 날짜 · 사업자등록번호(3-2-5) 모양이 아니어야 함
# -in : value:str = '110-123-456789'
# -out: is_account:bool
#------------------------------------------------------------------
def is_valid_account(value:str) -> bool:
    parts = [part for part in re.split(DASH, value) if part]
    digit_count = len(only_digits(value))
    if digit_count < 10 or digit_count > 16:
        return False
    part_lengths = [len(part) for part in parts]
    is_business_number = part_lengths == [3, 2, 5]        # 사업자등록번호 : 공개되는 번호
    return not is_business_number


#------------------------------------------------------------------
# 사람 이름으로 볼지 : 성씨로 시작하는 2~4자이고, 부서 · 업무 낱말이 아니어야 함
# -in : value:str = '홍길동' 또는 '홍 길 동'
# -out: is_person:bool
#------------------------------------------------------------------
def is_valid_person(value:str) -> bool:
    name = re.sub(r"\s", "", value)
    if name in NOT_NAMES or name in JOB_TITLES or (name[-1] == "님" and name[:-1] in JOB_TITLES):
        return False
    # '정책국 국장' · '전산실 실장' · '서울시 의원' : 끝 글자를 떼면 부서 낱말
    if name[-1] in "국실과팀부처계단원소서시구군도란화" and name[:-1] in NOT_NAMES:
        return False
    # '작성자 정보와 함께' : 끝의 조사를 떼면 업무 낱말
    if name[-1] in "은는이가을를의과와도만로에" and name[:-1] in NOT_NAMES:
        return False
    if name.startswith(COMPOUND_SURNAMES):
        return 3 <= len(name) <= 4
    return name[0] in SURNAMES and 2 <= len(name) <= 3      # 한 글자 성씨에 네 글자 이름은 거의 없음 ('유의사항' 을 이름으로 보지 않게)


#------------------------------------------------------------------
# 유형 표. 앞에 있는 유형이 먼저 자리를 차지한다 (주민번호 → 카드 → 전화 → 계좌 순서라야 전화가 계좌로 잡히지 않음)
#------------------------------------------------------------------
# 생년월일 6자리 (월 01~12, 일 01~31)
BIRTH = r"\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])"
GAP = rf"[ ]?(?:{DASH}|\.)?[ ]?"      # 앞 · 뒤 자리 사이 : '-', ' - ', 띄어쓰기, 붙여쓰기

_TITLE_WORDS = "|".join(sorted(JOB_TITLES, key=len, reverse=True))
_LABEL_WORDS = "|".join(sorted(NAME_LABELS, key=len, reverse=True))


#------------------------------------------------------------------
# 주민 · 외국인등록번호 규칙 (뒤 첫 자리만 다름)
#   => 붙임표가 있으면 뒷자리가 잘렸거나(…-12) 가려졌어도(…-1******) 잡음 : 근거 글은 앞 100 · 200자에서 잘리기 때문
#   => 검증 숫자는 보지 않음 : 2020년 10월 뒤에 준 번호는 검증 숫자가 없어 걸러 내면 놓친다
# -in : first_digits:str = 뒤 첫 자리에 올 수 있는 숫자 '12349'
#------------------------------------------------------------------
def _registration_patterns(first_digits:str) -> tuple:
    rest = rf"[\d{MASK_CHARS}]"
    return (
        re.compile(rf"(?<![\dA-Za-z]){BIRTH}{GAP}[{first_digits}]{rest}{{6}}(?![\dA-Za-z])"),   # 13자리 온전한 번호 (영문이 붙은 지문 · 파일 번호는 뺌)
        re.compile(rf"(?<!\d){BIRTH}[ ]?{DASH}[ ]?[{first_digits}]{rest}{{0,5}}(?![\d])"),   # 뒤가 잘린 번호
    )


SENSITIVE_TYPES:Dict[str, SensitiveType] = {
    "rrn": SensitiveType("rrn", "주민등록번호", "주민번호", (
        *_registration_patterns("012349"),
        re.compile(rf"(?<!\d){BIRTH}[ ]?{DASH}[ ]?[{MASK_CHARS}]{{1,7}}"),                # 뒷자리를 모두 가림
    )),
    "foreigner_rn": SensitiveType("foreigner_rn", "외국인등록번호", "외국인번호", _registration_patterns("5678")),
    "card": SensitiveType("card", "카드번호", "카드번호", (
        re.compile(rf"(?<!\d)\d{{4}}[ ]?{DASH}?[ ]?(?:[\d{MASK_CHARS}]{{4}}[ ]?{DASH}?[ ]?){{2}}\d{{4}}(?!\d)"),
        re.compile(rf"(?<!\d)3[47]\d{{2}}{DASH}\d{{6}}{DASH}\d{{5}}(?!\d)"),             # 15자리 카드
    ), is_valid_card),
    "phone": SensitiveType("phone", "전화번호", "전화번호", (
        re.compile(rf"(?<![\d.])(?:\+?82[ ]?{DASH}?[ ]?\(?0?\)?|\(?0)(?:1[016789]|2|3[1-3]|4[1-4]|5[0-5]|6[1-4]|70)\)?"
                   rf"[ ]?(?:{DASH}|\.)?[ ]?[\d{MASK_CHARS}]{{3,4}}[ ]?(?:{DASH}|\.)?[ ]?\d{{4}}(?!\d)"),
        re.compile(rf"{PHONE_LABELS}[ ]*[.:：|)]*[ ]*(?P<value>[1-9]\d{{2,3}}[ ]?{DASH}[ ]?\d{{4}})(?![\d-])"),        # [bong][2027-01-01] 지역번호 없음
    )),
    "account": SensitiveType("account", "계좌번호", "계좌번호", (
        re.compile(rf"(?<![\d-])\d{{2,6}}{DASH}\d{{2,6}}{DASH}\d{{2,7}}(?:{DASH}\d{{1,4}})?(?![\d-])"),
        re.compile(r"(?:계좌(?:\s*번호)?|은행|농협|수협|신협|새마을금고|우체국)\s*[:：]?\s*(?P<value>\d{10,14})(?!\d)"),
    ), is_valid_account),
    # [bong][2027-01-01] 사용자가 개인정보로 다루기로 함 (개인사업자면 사람을 알아볼 수 있음)
    "biz_no": SensitiveType("biz_no", "사업자등록번호", "사업자번호", (
        re.compile(rf"(?<![\d-])\d{{3}}[ ]?{DASH}[ ]?\d{{2}}[ ]?{DASH}[ ]?\d{{5}}(?![\d-])"),
        re.compile(r"사업자(?:[ ]?등록)?[ ]?번호\s*[:：|]*\s*(?P<value>\d{10})(?!\d)"),
    )),
    "address": SensitiveType("address", "주소", "주소", (
        re.compile(rf"{REGION_HEAD}(?P<value>{STREET}{NOT_COUNT}{BUILDING})"),
        re.compile(rf"주소[ ]*[:：|]?\s*(?:[가-힣]{{1,4}}[시군구][ ]+)*(?P<value>{STREET}{NOT_COUNT}{BUILDING})"),      # 시 · 도를 적지 않은 주소
    )),
    "email": SensitiveType("email", "이메일", "이메일", (
        re.compile(r"[A-Za-z0-9][A-Za-z0-9._%+-]*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"),
    )),
    "person": SensitiveType("person", "인명", "인물", (
        re.compile(rf"(?:{_LABEL_WORDS})\s*(?:\([^)\n]{{1,8}}\))?\s*[:：|=]\s*(?P<value>{SPACED_NAME}(?![가-힣])|{NAME_THEN_PARTICLE}|[가-힣]{{2}}(?![가-힣]))"),
        # DA-048 에서 더함 : 사내 문서에 흔한 이름표. '참석자 전원이' 를 이름으로 보지 않게 ':' 이 있을 때만
        re.compile(rf"(?:{COLON_LABELS})\s*[:：]\s*(?P<value>{NAME_THEN_PARTICLE}|[가-힣]{{2}}(?![가-힣]))"),
        # [bong][2027-01-01] '대표이사 김인수' : 이름이 줄 · 괄호 · 칸의 끝일 때만 ('대표이사 승인을 받아' 는 이름이 아님)
        re.compile(rf"대표이사[ ]*[:：]?[ ]+(?P<value>{SPACED_NAME}|[가-힣]{{3}})(?=[ ]*(?:$|[\n(（,/|\[]|직인|귀하))"),
        # 이름표가 겹쳐 오면('보호자 성명 라미란') 마지막 이름표 뒤를 봄
        re.compile(rf"(?:(?:{_LABEL_WORDS})[ \t\n]+)+(?P<value>{SPACED_NAME}(?![가-힣])|{NAME_THEN_PARTICLE})"),
        re.compile(rf"(?<![가-힣])(?P<value>[가-힣]{{3,4}}|{SHORT_NAME})[ ]?(?:{_TITLE_WORDS}){AFTER_TITLE}"),
    ), is_valid_person),
}
ALL_TYPE_NAMES = tuple(SENSITIVE_TYPES)


#------------------------------------------------------------------
# 글에서 민감값을 찾는다.
#   => 같은 자리를 두 유형이 잡으면 SENSITIVE_TYPES 에서 앞선 유형이 이긴다
#   => '성명 : 홍길동' 처럼 칸으로 한 번 확인된 이름은 같은 글의 다른 자리에서도 찾는다
# -in : text:str = 찾을 글
# -option : types:list = ['rrn', 'person'] (default=None → 모든 유형)
# -out: matches:list[SensitiveMatch] = 앞에서부터, 서로 겹치지 않음
#------------------------------------------------------------------
def find_sensitive(text:str, types:Optional[List[str]]=None) -> List[SensitiveMatch]:
    matches:List[SensitiveMatch] = []
    if not text:
        return matches

    taken = bytearray(len(text))      # 이미 다른 값이 차지한 글자 자리 (1 = 차지함)

    # 겹치지 않으면 넣는다
    def add_match(type_name:str, start:int, end:int):
        if any(taken[start:end]):
            return
        taken[start:end] = b"\x01" * (end - start)
        matches.append(SensitiveMatch(type=type_name, start=start, end=end, value=text[start:end]))

    # 1) 유형마다 규칙으로 찾기
    for type_name, sensitive_type in SENSITIVE_TYPES.items():
        if types is not None and type_name not in types:
            continue
        for pattern in sensitive_type.patterns:
            group = "value" if "value" in pattern.groupindex else 0
            for found in pattern.finditer(text):
                value = found.group(group)
                if sensitive_type.validator is not None and not sensitive_type.validator(value):
                    continue
                add_match(type_name=type_name, start=found.start(group), end=found.end(group))

    # 2) 확인된 이름(3자 이상)이 다른 자리에도 나오면 함께
    known_names = {match.value for match in matches if match.type == "person" and len(match.value) >= 3}
    for name in known_names:
        for found in re.finditer(re.escape(name), text):
            add_match(type_name="person", start=found.start(), end=found.end())

    matches.sort(key=lambda match: match.start)
    return matches


#######################################################################################################
# 표의 이름 열 · 가리기 (DA-048 에서 더함)
#######################################################################################################
# '*' 는 Markdown 에서 굵은 글씨로 읽히고 윈도우 파일 이름에도 못 쓰므로 '○' 를 씀
MASK_MARK = "○"
PRIVATE_LABELS = {"rrn": "주민등록번호", "foreigner_rn": "외국인등록번호", "card": "카드번호", "phone": "전화번호",
                  "account": "계좌번호", "biz_no": "사업자등록번호", "address": "주소", "email": "이메일", "person": "이름"}
# 숫자로 된 종류마다 남길 앞 · 뒤 자리 수
KEPT_DIGITS = {"rrn": (6, 0), "foreigner_rn": (6, 0), "card": (4, 4), "phone": (3, 4), "account": (0, 4), "biz_no": (3, 0)}
TABLE_RULE = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")         # '|---|:--:|'
# 바꾸면 안 되는 자리 : 근거 번호 [d_12ab…], 그림 파일 이름 ![설명](파일.png)
KEEP_AS_IS = re.compile(r"\[[a-z]_[0-9A-Za-z_]+\]|!\[[^\]\n]*\]\([^)\n]*\)")


#----------------------------------------------------------------------
# 가릴 값 모두 찾기 => 규칙으로 찾은 것 + 표의 이름 열 − 이미 가린 것 · 표 머리글 · 근거 번호
# -in : text = '성명: 홍길동 …'
# -option : names = 다른 칸에서 이미 확인한 이름들 (이 글에도 있으면 함께 찾음)
# -out: matches:list[SensitiveMatch] = 앞에서부터, 서로 겹치지 않음
#----------------------------------------------------------------------
def _find_private(text:str, names:set | None=None)->list[SensitiveMatch]:
    columns, kept = _table_places(text)
    for found in KEEP_AS_IS.finditer(text):
        kept.append((found.start(), found.end()))

    # 1) 규칙으로 찾은 것 가운데 건드리면 안 되는 자리와 이미 가린 번호를 뺌
    matches:list = []
    for match in find_sensitive(text=text):
        is_kept = any(match.start < end and start < match.end for start, end in kept)
        is_masked = match.type in KEPT_DIGITS and re.search(f"[{MASK_CHARS}]", match.value) is not None
        if not is_kept and not is_masked:
            matches.append(match)

    # 2) 표의 이름 열
    found_columns:list = []
    for start, end in columns:
        found_columns.append(SensitiveMatch(type="person", start=start, end=end, value=text[start:end]))

    # 3) 세 글자 이상인 이름은 글의 다른 자리에서도
    known = {match.value for match in matches + found_columns if match.type == "person"} | (names or set())
    for name in known:
        if len(name) < 3:
            continue
        for found in re.finditer(re.escape(name), text):
            found_columns.append(SensitiveMatch(type="person", start=found.start(), end=found.end(), value=name))

    # 4) 겹치는 것은 먼저 찾은 것만
    for match in found_columns:
        is_taken = any(match.start < other.end and other.start < match.end for other in matches)
        is_kept = any(match.start < end and start < match.end for start, end in kept)
        if not is_taken and not is_kept:
            matches.append(match)
    return sorted(matches, key=lambda match: match.start)


#----------------------------------------------------------------------
# Markdown 표에서 이름이 든 칸과 머리글 줄의 자리
# => 머리글 줄은 값이 아님 : '| 성명 | 서약일 |' 의 '서약일' 을 이름으로 보지 않게
# -out: (이름 칸들 [(시작, 끝)], 머리글 줄들 [(시작, 끝)])
#----------------------------------------------------------------------
def _table_places(text:str)->tuple[list, list]:
    names:list = []
    heads:list = []
    rows:list = []                                      # (줄의 시작, 줄)
    place = 0
    for line in text.split("\n"):
        rows.append((place, line))
        place += len(line) + 1

    name_columns:list = []                              # 지금 표에서 이름 열의 번호들
    in_table = False
    for index, (start, line) in enumerate(rows):
        if "|" not in line:
            in_table = False
            continue
        is_head = index + 1 < len(rows) and "|" in rows[index + 1][1] and TABLE_RULE.match(rows[index + 1][1]) is not None
        if is_head:
            in_table = True
            heads.append((start, start + len(line)))
            name_columns = []
            for number, (_, _, cell) in enumerate(_cells(line)):
                if _plain_cell(cell) in _LABELS_WITHOUT_SPACE:
                    name_columns.append(number)
            continue
        if not in_table or TABLE_RULE.match(line) is not None:
            continue
        for number, (cell_start, cell_end, cell) in enumerate(_cells(line)):
            if number in name_columns and re.fullmatch(r"[가-힣]{2,4}", cell) is not None and is_valid_person(cell):
                names.append((start + cell_start, start + cell_end))
    return names, heads


_LABELS_WITHOUT_SPACE = {re.sub(r"\s", "", label) for label in NAME_LABELS} | set(MORE_LABELS.split("|"))


# 머리글 칸의 글에서 굵은 글씨 기호와 빈칸을 뺌 '**성 명**' → '성명'
def _plain_cell(cell:str)->str:
    return re.sub(r"[\s*]", "", cell)


# 표 한 줄 → 칸들 [(시작, 끝, 글)] (앞뒤 빈칸과 굵은 글씨 기호는 뺀 자리, 줄 맨 앞의 '|' 앞은 칸이 아님)
def _cells(line:str)->list[tuple[int, int, str]]:
    cells:list = []
    place = len(line) - len(line.lstrip())
    if line[place:place + 1] == "|":
        place += 1
    for piece in line[place:].split("|"):
        word = piece.strip().strip("*").strip()
        start = place + piece.find(word) if word != "" else place
        cells.append((start, start + len(word), word))
        place += len(piece) + 1
    return cells


#----------------------------------------------------------------------
# 값 하나 가리기 (표는 spec.md FR-004)
# -in : type_name = 'phone', value = '010-1234-5678' → -out: '010-○○○○-5678'
#----------------------------------------------------------------------
def _mask_value(type_name:str, value:str)->str:
    if type_name == "person":
        return value[0] + re.sub(r"[가-힣]", MASK_MARK, value[1:])
    if type_name == "address":                                  # 몇 글자인지도 보이지 않게
        return MASK_MARK * 3
    if type_name == "email":
        return f'{value[0]}{MASK_MARK * 3}@{value.split("@", 1)[1]}'
    # 숫자 => 앞 · 뒤 몇 자리만 남기고 붙임표는 그대로
    head, tail = KEPT_DIGITS[type_name]
    digits = only_digits(value)
    total = len(digits)
    if type_name == "phone" and digits.startswith("02"):       # 서울 지역번호는 두 자리
        head = 2
    if type_name == "phone" and digits[0] not in "08":          # [bong][2027-01-01] 지역번호 없는 번호는 뒤 네 자리만 남김
        head = 0
    masked, number = "", 0
    for character in value:
        if character.isdigit():
            number += 1
            is_shown = number <= head or number > total - tail
            character = character if is_shown else MASK_MARK
        masked += character
    return masked


#----------------------------------------------------------------------
# 종류마다 몇 개인지 (같은 값이 여러 번 나오면 나온 만큼)
# -in : text, -out: {'phone': 2, 'person': 1} (PRIVATE_LABELS 의 차례, 없는 종류는 빠짐)
#----------------------------------------------------------------------
def count_private(text:str, names:set | None=None)->dict[str, int]:
    return _count(_find_private(text=text, names=names))


def _count(matches:list)->dict[str, int]:
    counts:dict = {}
    for type_name in PRIVATE_LABELS:
        number = sum(1 for match in matches if match.type == type_name)
        if number > 0:
            counts[type_name] = number
    return counts


# 글에서 확인된 이름들 => 파일 이름처럼 칸 이름이 없는 글에서도 찾으려고 -out: {'홍길동'}
def private_names(text:str)->set[str]:
    return {match.value for match in _find_private(text=text) if match.type == "person" and len(match.value) >= 3}


#----------------------------------------------------------------------
# [bong][2027-01-02] 찾은 값 그대로 => 승인 화면에서 무엇이 잡혔는지 사람이 보게 (DA-048 FR-011). 기록 · 로그에는 넣지 말 것
# -in : text = '담당자: 홍길동 010-1234-5678, 홍길동', names = 다른 칸에서 확인한 이름들
# -out: {'phone': ['010-1234-5678'], 'person': ['홍길동', '홍길동']} (나온 차례, 나온 만큼 => 개수는 count_private 와 같음)
#----------------------------------------------------------------------
def private_values(text:str, names:set | None=None)->dict[str, list[str]]:
    values:dict = {}
    for match in _find_private(text=text, names=names):
        value = match.value
        if value.startswith("(") and ")" not in value:          # '(010-1234-5678, …' 처럼 딸려 온 여는 괄호. '(02)123-4567' 은 그대로
            value = value[1:]
        values.setdefault(match.type, []).append(value)
    return values


# {'phone': 2, 'person': 1} → '전화번호 2 · 이름 1'
def counts_text(counts:dict)->str:
    return " · ".join(f'{PRIVATE_LABELS.get(name, name)} {number}' for name, number in counts.items())


#----------------------------------------------------------------------
# 글의 개인정보 가리기
# -in : text = '담당자: 홍길동 010-1234-5678'
# -option : types = 가릴 종류들 ['phone'] (default=None → 모두), names = 다른 칸에서 확인한 이름들
# -out: (가린 글:str, 가린 값들:list = 가린 뒤의 모양, 종류별 개수:dict)
#----------------------------------------------------------------------
def mask_private(text:str, types:list | None=None, names:set | None=None)->tuple[str, list[str], dict[str, int]]:
    chosen = [match for match in _find_private(text=text, names=names) if types is None or match.type in types]
    shown:list = []
    for match in reversed(chosen):                      # 뒤에서부터 바꿔야 앞의 자리가 밀리지 않음
        masked = _mask_value(type_name=match.type, value=match.value)
        text = text[:match.start] + masked + text[match.end:]
        if masked not in shown:
            shown.append(masked)
    return text, shown, _count(chosen)
