#----------------------------------------------------------------------
# 훑기 한 번의 장부 (DA-053) — 읽을 문서들 · 문서마다의 상태 · 찾은 것
# - 읽을 목록은 시작 전에 정한다. 그래야 "몇 건 중 몇 건을 읽었다" 를 말할 수 있다
# - 수는 모두 여기서 센다 (모델이 세지 않음)
#----------------------------------------------------------------------
from dataclasses import dataclass, field

__all__ = ["Finding", "Piece", "Survey", "SurveyDoc", "STATES"]

# 문서의 상태. 볼 수 없는 문서(hidden)는 전체 수에 넣지 않고 따로 셈
STATES = ["read", "partial", "failed", "unread"]
NO_ANSWER_REASON = "모델이 답하지 못함"


# 모델에 한 번에 줄 글 조각. 짧은 문서는 통째로 하나
@dataclass
class Piece:
    doc:"SurveyDoc"
    text:str


@dataclass
class SurveyDoc:
    source:str                                      # 파일 경로 또는 색인 문서 번호 'd_…'
    title:str
    doc_id:str = ""                                 # 근거 번호 (연 뒤에 정해짐)
    text:str | None = None                          # None = 아직 열지 않음
    pages:list[tuple[int | None, str]] = field(default_factory=list)      # [(쪽, 그 조각의 글)] => 찾은 문장이 몇 쪽인지
    reason:str = ""                                 # 못 읽었거나 일부만 읽은 까닭
    is_failed:bool = False                          # 열지 못함
    is_hidden:bool = False                          # 볼 권한이 없음
    piece_count:int = 0                             # 나눈 조각 수 (0 = 아직 나누지 않음)
    done_count:int = 0                              # 그중 모델이 읽은 수
    lost_count:int = 0                              # 그중 모델이 답하지 못한 수
    places:list[tuple[str, str]] | None = None      # 찾을 낱말이 든 [(문장, 앞뒤 글)] (None = 아직 찾아보지 않음, US8)
    is_word_found:bool = False                      # 낱말로 찾고 확인까지 됨 => 더 읽지 않음

    #------------------------------------------------------------------
    # 지금 상태 -out: 'hidden' | 'read' | 'partial' | 'failed' | 'unread'
    #------------------------------------------------------------------
    def state(self)->str:
        if self.is_hidden:
            return "hidden"
        if self.is_failed:
            return "failed"
        if self.done_count == 0:
            return "failed" if self.lost_count > 0 else "unread"
        is_whole = self.done_count == self.piece_count and self.reason == ""
        return "read" if is_whole else "partial"

    # 더 볼 것이 없는지 (진행 수를 셀 때)
    def is_over(self)->bool:
        is_answered = self.piece_count > 0 and self.done_count + self.lost_count == self.piece_count
        return self.is_hidden or self.is_failed or is_answered

    def reason_text(self)->str:
        if self.reason != "":
            return self.reason
        if self.lost_count > 0:
            return NO_ANSWER_REASON
        return "읽다가 멈춤" if self.state() == "partial" else ""


# 찾은 것 하나
@dataclass
class Finding:
    doc:SurveyDoc
    quote:str
    is_sure:bool = False                            # False = 확인 필요
    note:str = "다시 확인하지 못함"                  # 확인이 필요한 까닭
    place:str = ""                                  # '3쪽 · 제5조'
    around:str = ""                                 # 문장의 앞뒤 글 => 한 번 더 확인할 때와 근거를 눌렀을 때 보임 (원문에서 못 찾았으면 '')
    is_checked:bool = False                         # 한 번 더 확인했는지


@dataclass
class Survey:
    target:str
    looking_for:str
    docs:list[SurveyDoc] = field(default_factory=list)
    skipped_files:int = 0                           # 문서가 아니어서 뺀 파일 수 (그림 · 압축 등)
    notices:list[str] = field(default_factory=list)
    findings:list[Finding] = field(default_factory=list)
    error:str = ""                                  # 시작할 수 없는 까닭
    seconds:float = 0.0                             # 지금까지 걸린 시간
    stop_reason:str = ""                            # '' | 'stopped' | 'time'
    words:list[str] = field(default_factory=list)   # 먼저 찾을 낱말 (US8)
    is_by_words:bool = False                        # 아직 낱말로만 찾은 결과인지 (나머지를 읽기 시작하면 False)
    open_sec:float = 0.0                            # 시작을 묻기 전에 문서를 여는 데 걸린 시간
    left_sec:float = 0.0                            # 나머지를 읽는 데 걸릴 시간 (낱말로 찾은 뒤에만)

    def shown_docs(self)->list[SurveyDoc]:
        return [doc for doc in self.docs if not doc.is_hidden]

    def hidden_count(self)->int:
        return len(self.docs) - len(self.shown_docs())

    # 상태마다의 수 => 합은 늘 전체와 같음 (FR-005)
    def counts(self)->dict[str, int]:
        numbers = {name: 0 for name in STATES}
        for doc in self.shown_docs():
            numbers[doc.state()] += 1
        return numbers

    # 낱말이 있던 문서 수 (US8)
    def word_docs(self)->int:
        return sum(1 for doc in self.shown_docs() if doc.places is not None and len(doc.places) > 0)

    # 아직 끝나지 않은 문서들 (읽지 않음 + 읽다가 멈춤)
    def open_docs(self)->list[SurveyDoc]:
        return [doc for doc in self.docs if not doc.is_over()]

    #------------------------------------------------------------------
    # 아직 읽지 않은 글자 수 => 열지 않은 문서는 연 것들의 평균으로 어림
    #------------------------------------------------------------------
    def left_chars(self)->int:
        opened = [len(doc.text) for doc in self.docs if doc.text is not None]
        average = sum(opened) / len(opened) if len(opened) > 0 else 0
        total:float = 0
        for doc in self.docs:
            if doc.is_over():
                continue
            size = len(doc.text) if doc.text is not None else average
            done_part = (doc.done_count + doc.lost_count) / doc.piece_count if doc.piece_count > 0 else 0
            total += size * (1 - done_part)
        return round(total)

    #------------------------------------------------------------------
    # 문서마다 보일 것 하나씩 => 확실한 것이 있으면 그것, 없으면 확인이 필요한 것
    # -out: (sure:list[Finding], check:list[Finding]) 읽은 차례가 아니라 목록 차례
    #------------------------------------------------------------------
    def results(self)->tuple[list[Finding], list[Finding]]:
        sure:list = []
        check:list = []
        for doc in self.docs:
            own = [finding for finding in self.findings if finding.doc is doc]
            certain = [finding for finding in own if finding.is_sure]
            if len(certain) > 0:
                sure.append(certain[0])
            elif len(own) > 0:
                check.append(own[0])
        return sure, check
