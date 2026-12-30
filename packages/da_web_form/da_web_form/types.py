#----------------------------------------------------------------------
# 화면 레시피가 주고받는 자료 (DA-026)
#----------------------------------------------------------------------
from dataclasses import dataclass, field
from urllib.parse import urlsplit

__all__ = ["WebFormError", "RecipeFileError", "StepStopped", "BlockedName", "BrowserClosed", "LoginSecret", "FormValue", "ValueRule", "Target", "Step", "LoginRule", "WebRecipe",
           "WebFormRun", "site_of", "is_safe_url"]

LOCAL_HOST = "127.0.0.1"                # 시험용 화면만 http 를 허락하는 주소


# 화면 레시피의 오류 (글은 사용자에게 그대로 보임 => 비밀번호 · 도구의 오류 글을 넣지 않는다)
class WebFormError(Exception):
    pass


# 레시피 · 설정이 틀려 시작하지 않음 (종료 코드 2)
class RecipeFileError(WebFormError):
    pass


# 단계를 하다 멈춤 (화면이 레시피와 다름 등)
class StepStopped(WebFormError):
    pass


# [bong][2026-12-30] 누르면 안 되는 이름이라 멈춤 => word 는 걸린 규칙 낱말 (DA-038 FR-009)
class BlockedName(StepStopped):
    def __init__(self, text:str, word:str):
        super().__init__(text)
        self.word = word


# 사용자가 브라우저를 닫았거나 브라우저가 죽음
class BrowserClosed(WebFormError):
    pass


#----------------------------------------------------------------------
# 저장된 로그인 정보 => 글로 찍거나 오류에 섞여도 값이 나오지 않게 함
#----------------------------------------------------------------------
class LoginSecret:
    __slots__ = ("id", "password")

    # -in : id = 'user01', password = '' 이면 아이디만 넣고 비밀번호는 사람이 넣음
    def __init__(self, id:str, password:str):
        self.id = id
        self.password = password

    def __repr__(self)->str:
        return "LoginSecret(가림)"

    __str__ = __repr__

    # 저장 · 복사로 새지 않게
    def __reduce__(self):
        raise TypeError("LoginSecret 은 저장할 수 없음")


# 레시피 values 의 한 줄 {kind: text, max: 50, replace: {가사일: 가사}}
@dataclass
class ValueRule:
    name:str
    kind:str                            # date · days · end_date · workdays · text · profile
    max_chars:int = 100                 # text 일 때 글자 수 상한
    replace:dict[str, str] = field(default_factory=dict)     # text 일 때 바꿔 적을 말


# 화면에서 찾을 것 => name(단추 · 링크) · label(칸 자체의 이름) · row(표에서 왼쪽 칸의 글) 가운데 하나
@dataclass
class Target:
    by:str                              # 'name' · 'label' · 'row'
    text:str
    within:str = ""                     # 'table' 이면 표 안에서만
    index:int = 1                       # 한 칸에 입력란이 여럿일 때 몇 번째 (1부터)
    of:int = 1                          # 그 칸에 있어야 할 입력란 수. 다르면 멈춤

    def shown(self)->str:
        number = f' {self.index}번째 칸' if self.of > 1 else ""
        return f"'{self.text}'{number}"


@dataclass
class Step:
    kind:str                            # login · open · click · fill · select · expect · hand_over · choose · cart (DA-028)
    target:Target | None = None
    value:str = ""                      # fill · select 의 '{시작일}', open 의 주소
    lines:list[str] = field(default_factory=list)            # hand_over 의 할 일들

    # 진행 · 알림에 보일 이름 (채울 값은 넣지 않음)
    def shown(self)->str:
        if self.kind == "login":
            return "로그인"
        if self.kind == "open":
            return "화면 열기"
        if self.kind == "hand_over":
            return "사람에게 넘기기"
        if self.kind == "choose":                       # [bong][2026-12-25] DA-028
            return "상품 견주고 고르기"
        verbs = {"cart": "누르기", "click": "누르기", "fill": "채우기", "select": "고르기", "expect": "있는지 확인"}
        return f'{self.target.shown()} {verbs[self.kind]}'


@dataclass
class LoginRule:
    site:str
    id_field:str
    password_field:str
    button:str
    done_site:str


@dataclass
class WebRecipe:
    name:str
    start:str
    sites:list[str]
    login:LoginRule | None
    values:list[ValueRule]
    steps:list[Step]
    date_format:str = "yyyy-mm-dd"
    window:tuple[int, int] = (1600, 1000)
    sha:str = ""                        # SKILL.md + 화면단계.yaml 의 지문 (로그인.yaml 은 넣지 않음)


# 칸에 넣을 값 하나
@dataclass
class FormValue:
    name:str
    text:str                            # 칸에 넣을 글 '2026.12.28'
    said:str = ""                       # 나온 말 '낼부터' (계산 · 내 설정이면 '')
    source:str = "말"                   # 말 · 계산 · 내 설정 · 되물음


# 실행 하나의 결과 => 기록에 남길 것만 (값은 넣지 않음)
@dataclass
class WebFormRun:
    end:str = "stopped"                 # done · different(채운 값이 다름) · stopped · closed · cancelled · refused
    message:str = ""
    steps_done:int = 0
    steps_total:int = 0
    login:str = ""                      # auto · person · ''
    fill_sec:float = 0.0                # 승인 뒤 다 채울 때까지 (사람이 로그인한 시간은 뺌)
    model_calls:int = 0
    approved:bool = False
    risk:list[dict] = field(default_factory=list)            # [bong][2026-12-30] 막은 판정 (DA-038). 규칙 낱말만
    cart:str = ""                       # [bong][2026-12-25] added(담겼다고 화면에 나옴) · unknown(확인 못 함) · '' (DA-028)


#----------------------------------------------------------------------
# 주소의 사이트 => 'https://a.com/b?c' → 'a.com' (포트가 있으면 함께)
# => 'https://a.com@b.com' 처럼 앞에 가짜 이름을 붙인 주소는 진짜 사이트(b.com)로 봄
#----------------------------------------------------------------------
def site_of(url:str)->str:
    return urlsplit(url).netloc.rpartition("@")[2].lower()


# 암호화된 주소인지 (이 컴퓨터의 시험용 화면만 http 를 허락)
def is_safe_url(url:str)->bool:
    parts = urlsplit(url)
    return parts.scheme == "https" or (parts.scheme == "http" and parts.hostname == LOCAL_HOST)
