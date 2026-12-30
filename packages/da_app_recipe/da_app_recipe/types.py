#----------------------------------------------------------------------
# 프로그램 레시피가 주고받는 자료 (DA-029)
# - 자리(box)는 모두 (왼쪽, 위, 오른쪽, 아래), 모니터 왼쪽 위가 (0, 0)
# - 화면은 메모리에만 둔다 => 파일로 적는 함수를 만들지 않는다 (FR-017)
#----------------------------------------------------------------------
from dataclasses import dataclass, field

__all__ = ["AppRecipeError", "AppRecipeFileError", "StepStopped", "AppClosed", "ScreenNotReady", "Program", "ValueRule", "Target", "Step", "AppRecipe",
           "ScreenItem", "AppRun"]

Box = tuple[float, float, float, float]


# 프로그램 레시피의 오류 (글은 사용자에게 그대로 보임 => 화면의 글을 넣지 않는다)
class AppRecipeError(Exception):
    pass


# 레시피 · 설정이 틀려 시작하지 않음 (종료 코드 2)
class AppRecipeFileError(AppRecipeError):
    pass


# 단계를 하다 멈춤 (화면이 레시피와 다름 등)
class StepStopped(AppRecipeError):
    pass


# 프로그램이 닫혔거나 죽음
class AppClosed(AppRecipeError):
    pass


# 이 컴퓨터에서 화면을 다룰 수 없음 (권한 · 운영체제) => 종료 코드 2
class ScreenNotReady(AppRecipeError):
    pass


# 설정에서 허락한 프로그램 하나 => 실행 파일의 자리는 레시피가 아니라 설정에만 있음
@dataclass
class Program:
    name:str                            # 레시피에 적는 이름 'VS Code'
    path:str                            # '/Applications/Visual Studio Code.app'
    terms_checked:str                   # 이용약관 · 회사 규정을 언제 누가 확인했는지
    command:str = ""                    # 공식 명령줄이 있으면 그 파일 ('' 이면 맥의 open 으로 염)
    args:list[str] = field(default_factory=list)
    new_instance:bool = False           # 이미 떠 있어도 하나 더 띄움
    only_open:bool = False              # 코드를 실행할 수 있는 프로그램 => 열기 · 확인만 함


# 레시피 values 의 한 줄 {kind: text, max: 200, replace: {…}}
# => da_web_form 의 ValueMaker · PhraseFinder 가 읽는 이름과 같게 둠 (조립은 da_app 이 함)
@dataclass
class ValueRule:
    name:str
    kind:str = "text"
    max_chars:int = 200
    replace:dict[str, str] = field(default_factory=dict)


#----------------------------------------------------------------------
# 화면에서 찾을 것
# - name  : 단추 · 링크 · 목록 줄의 이름        - field : 칸 자체의 이름 (안내 글 포함)
# - row   : 칸의 왼쪽에 적힌 글                 - text  : 화면에 적힌 글
# - title : 창 제목에 든 말                     - seen  : 이름이 없어 캡처를 보고 찾을 것의 생김새
# - same_title : 똑같은 창 제목 [bong][2026-12-27] '김민' 을 찾다가 '김민지' 의 대화창을 고르지 않게
#----------------------------------------------------------------------
@dataclass
class Target:
    by:str
    text:str
    index:int = 1                       # 같은 줄에 칸이 여럿일 때 몇 번째 (1부터)
    of:int = 0                          # 있어야 할 개수 (0 = 적지 않음)

    def shown(self)->str:
        number = f' {self.index}번째 칸' if self.of > 1 and self.by == "row" else ""
        return f"'{self.text}'{number}"


@dataclass
class Step:
    kind:str                            # new_file · open · window · click · double_click · fill · select · expect · look · hand_over
    target:Target | None = None
    value:str = ""                      # fill · select · new_file 의 글, look 의 물음
    path:str = ""                       # new_file 의 파일
    paths:list[str] = field(default_factory=list)            # open 에 넘길 폴더 · 파일
    lines:list[str] = field(default_factory=list)            # hand_over 의 할 일들
    when:str = ""                       # [bong][2026-12-27] click : 이 이름의 칸이 있을 때만 누름
    unless:str = ""                     # [bong][2026-12-27] click : 이 이름의 칸이 있으면 누르지 않음 (누를 때마다 열렸다 닫히는 단추에)

    # 진행 · 알림에 보일 이름 => '{상대}' 는 풀지 않음 (기록에 값이 섞이지 않게)
    def shown(self)->str:
        if self.kind == "open":
            return "프로그램 열기"
        if self.kind == "new_file":
            return "새 파일 만들기"
        if self.kind == "look":
            return "캡처로 확인"
        if self.kind == "hand_over":
            return "사람에게 넘기기"
        if self.kind == "click" and self.target.by == "seen":
            return f'{self.target.shown()} 캡처에서 찾아 누르기'
        verbs = {"window": "창 찾기", "click": "누르기", "double_click": "두 번 눌러 열기", "fill": "채우기", "select": "고르기", "expect": "있는지 확인"}
        return f'{self.target.shown()} {verbs[self.kind]}'


@dataclass
class AppRecipe:
    name:str
    program:str                         # 설정 [[app_recipe.programs]] 의 name
    values:list[ValueRule]
    steps:list[Step]
    sha:str = ""                        # SKILL.md + 프로그램단계.yaml 의 지문

    # 화면을 찍어 모델에 보이는 단계 수 (확인 카드에 알림)
    def picture_steps(self)->int:
        return sum(1 for step in self.steps if step.kind == "look" or (step.target is not None and step.target.by == "seen"))


#----------------------------------------------------------------------
# 창 안의 것 하나 => ref 는 그 화면을 읽은 쪽만 아는 손잡이
#----------------------------------------------------------------------
@dataclass
class ScreenItem:
    kind:str                            # button · row · field · choice · text · secret · other
    names:list[str]                     # 이것을 부르는 이름들 (제목 · 설명 · 안내 글). 목록 줄이면 그 안의 글들
    box:Box
    is_enabled:bool = True
    is_search:bool = False              # [bong][2026-12-27] 검색 칸인지 => 앞에 찾던 말은 덮어써도 됨
    ref:object = None


# 실행 하나의 결과 => 기록에 남길 것만 (값 · 화면 글은 넣지 않음)
@dataclass
class AppRun:
    end:str = "stopped"                 # done · different(넣은 값이 다름) · stopped · closed · cancelled · refused · error
    message:str = ""
    steps_done:int = 0
    steps_total:int = 0
    approved:bool = False
    run_sec:float = 0.0                 # 승인 뒤 넘길 때까지 (사람에게 묻고 기다린 시간은 뺌)
    model_calls:int = 0
    pictures:int = 0                    # 모델에 보인 캡처 수
    risk:list[dict] = field(default_factory=list)            # [bong][2026-12-30] 위험 판정들 (DA-038). 규칙 낱말만, 화면 글은 없음
