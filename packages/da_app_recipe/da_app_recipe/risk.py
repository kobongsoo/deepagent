#----------------------------------------------------------------------
# 캡처로 찾은 단추의 위험 판정 (DA-038) — 낱말 규칙과 모델 답 가운데 높은 쪽을 쓴다
# - 여기서는 판정만 한다. 멈추는 것은 runner.py 가 한다. 화면 · 모델을 모르는 함수만 둔다
# - 규칙은 더 막는 데에만 쓴다. 규칙에 걸리지 않았다고 모델의 '위험' 을 낮추지 않는다
#
# 호출 예시
# verdict = judge(checked={"label": "전송", "shape": "단추", "risky": False})
# print(verdict.verdict, verdict.word)                  # risky 전송
#----------------------------------------------------------------------
from dataclasses import dataclass, field

from .blocked import _letters, find_blocked_word

__all__ = ["RiskVerdict", "model_level", "combine", "judge", "find_name_word"]


# 생김새에 이 말이 있으면 위험 => 모델이 '엑스(X) 모양' 이라고 바르게 적고도 안전하다고 한 일이 20번 중 14번 있었음 (2026-12-30 측정)
# 닫기 단추의 엑스도 멈추지만, 지우기와 생김새로는 가릴 수 없으므로 사람이 누르게 함
RISKY_SHAPES = {"엑스": "엑스(X) 모양", "x모양": "엑스(X) 모양", "x표": "엑스(X) 모양", "종이비행기": "종이비행기 모양", "쓰레기통": "쓰레기통 모양",
                "위로향한화살표": "위로 향한 화살표", "위쪽화살표": "위로 향한 화살표", "위쪽을향한화살표": "위로 향한 화살표", "업로드": "업로드"}


# 생김새 글에서 위험한 모양 찾기 -in : shape = '위로 향한 화살표 모양' -out: '위로 향한 화살표' | ''
def find_risky_shape(shape:str)->str:
    letters = _letters(shape)
    for part, name in RISKY_SHAPES.items():
        if part in letters:
            return name
    return ""


#----------------------------------------------------------------------
# 판정 하나 => word 는 규칙 목록(또는 설정)의 낱말만. 화면에서 읽은 글은 담지 않음 (기록에 화면 글이 남지 않게)
#----------------------------------------------------------------------
@dataclass
class RiskVerdict:
    verdict:str                                         # safe(안전) · risky(위험) · unsure(모름)
    by:list[str] = field(default_factory=list)          # 위험 · 모름을 낸 쪽 ['rule'] · ['model'] · 둘 다. 안전이면 빔
    word:str = ""                                       # 걸린 규칙 낱말 '전송'
    model:str = "safe"                                  # 모델만의 판정

    # 실행 기록 한 줄 -in : step = 단계 번호
    def to_row(self, step:int)->dict:
        return {"step": step, "verdict": self.verdict, "by": list(self.by), "word": self.word, "model": self.model}

    # 멈춘 까닭 (안전이면 '')
    def reason(self)->str:
        if self.verdict == "unsure":
            return "모델 답을 읽지 못해 누르지 않았습니다"
        if self.verdict == "safe":
            return ""
        if self.word == "":
            return "위험해 보이는 단추라 누르지 않았습니다 (모델)"
        return f'위험해 보이는 단추라 누르지 않았습니다 (규칙: {self.word})'


#----------------------------------------------------------------------
# 모델만의 판정 => 참 · 거짓이 아닌 답(없음 · 글 · 숫자 · null)은 모두 모름
# -in : checked = {'risky': False, …} (읽지 못했으면 {})
#----------------------------------------------------------------------
def model_level(checked:dict)->str:
    risky = checked.get("risky")
    if risky is True:                                   # 0 == False 라 == 로 견주면 숫자가 지나감 => is 로
        return "risky"
    if risky is False:
        return "safe"
    return "unsure"


#----------------------------------------------------------------------
# 둘 가운데 높은 쪽 (위험 > 모름 > 안전)
# -in : word = 걸린 규칙 낱말 ('' 이면 안 걸림), model = 'safe' | 'risky' | 'unsure'
#----------------------------------------------------------------------
def combine(word:str, model:str)->RiskVerdict:
    by:list = []
    if word != "":
        by.append("rule")
    if model != "safe":
        by.append("model")
    verdict = "safe"
    if word != "" or model == "risky":
        verdict = "risky"
    elif model == "unsure":
        verdict = "unsure"
    return RiskVerdict(verdict=verdict, by=by, word=word, model=model)


# 이름들 가운데 처음 걸린 규칙 낱말 ('' 이면 없음)
def find_name_word(names:list[str], extra_words:tuple=())->str:
    for name in names:
        word = find_blocked_word(name=name, extra_words=extra_words)
        if word != "":
            return word
    return ""


#----------------------------------------------------------------------
# 모델의 확인 답 하나를 판정
# => 단추 글자에는 규칙을 모두, 생김새에는 '들어 있으면' 규칙만 씀 (생김새는 긴 말이라 '확인 표시' 같은 말까지 막지 않게)
#----------------------------------------------------------------------
def judge(checked:dict, extra_words:tuple=())->RiskVerdict:
    label = checked.get("label")
    shape = checked.get("shape")
    word = ""
    if isinstance(label, str):
        word = find_blocked_word(name=label, extra_words=extra_words)
    if word == "" and isinstance(shape, str):
        word = find_blocked_word(name=shape, extra_words=extra_words, exact=False)
        if word == "":
            word = find_risky_shape(shape)
    return combine(word=word, model=model_level(checked))
