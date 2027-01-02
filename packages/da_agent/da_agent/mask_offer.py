#----------------------------------------------------------------------
# 승인 창의 [개인정보 가리고 승인] (DA-048)
# - 저장할 인자에서 개인정보를 찾고, 가린 인자를 만들고, 가린 글의 등급을 다시 검사한다
# - 화면(웹)은 이것을 받아 보여 주기만 한다
#
# 호출 예시
# offer = make_mask_offer(checker=checker, spec=spec, args=args, note=note, client_ref="deepagent:r_1")     # 가릴 것이 없으면 None
# draft = await offer.make(types=["phone"])        # 전화번호만 가린 초안 (None 이면 모두)
# draft.args, draft.before, draft.after.grade      # 가린 인자, 'S', 'O'
#----------------------------------------------------------------------
from dataclasses import dataclass, field

from da_core import PRIVATE_LABELS, GradeNote, ToolSpec, mask_private, private_names, private_values

__all__ = ["MaskOffer", "MaskedDraft", "make_mask_offer"]

# 이 등급이면 개인정보가 하나라도 있을 때 권함. 검사하지 않은 글은 권하지 않음 (FR-001)
# [bong][2027-01-01] 공개(O)도 같음 (사용자 결정) => 등급 서버는 글의 종류를 보므로 연락처 · 주소가 든 공문도 O 로 나옴
OFFER_GRADES = ["C", "S", "O", "unknown"]


#----------------------------------------------------------------------
# 가린 초안 하나 => 사용자가 보고 승인하면 이 인자가 그대로 도구로 감
#----------------------------------------------------------------------
@dataclass
class MaskedDraft:
    args:dict                                   # 가린 인자
    counts:dict                                 # 가린 개수 {'phone': 2}
    marks:list                                  # 가린 뒤의 모양 ['010-○○○○-5678'] (화면에서 눈에 띄게 칠함)
    before:str                                  # 가리기 전 등급 'S'
    after:GradeNote                             # 가린 글의 등급


#######################################################################################################
# 가리기 제안 하나 (승인 요청 하나에 하나)
#######################################################################################################
@dataclass
class MaskOffer:
    checker:object                              # 등급 검사기
    spec:ToolSpec
    args:dict                                   # 원래 인자 (바꾸지 않음)
    before:GradeNote
    client_ref:str
    counts:dict = field(default_factory=dict)   # 찾은 개수 {'phone': 2, 'person': 1}
    values:dict = field(default_factory=dict)   # [bong][2027-01-02] 찾은 값과 나온 횟수 {'person': {'홍길동': 2}} => 승인 화면에만 보임. 기록에 넣지 말 것 (FR-011)

    #------------------------------------------------------------------
    # 가린 초안 만들기 + 등급 다시 검사
    # -in : types = 가릴 종류들 ['phone'] (None 이면 찾은 것 모두)
    # -out: MaskedDraft | None = 고른 종류로 가릴 것이 없으면 None
    #------------------------------------------------------------------
    async def make(self, types:list | None=None)->MaskedDraft | None:
        args, counts, marks = _mask_args(args=self.args, types=types)
        if len(counts) == 0:
            return None
        text = str(args.get(self.spec.review_arg) or "")
        try:
            after = await self.checker.check(text=text, client_ref=self.client_ref)
        except Exception as e:                  # 등급을 못 봐도 가린 글로 승인할 수는 있어야 함
            after = GradeNote(grade="unknown", reason=f'검사 중 오류 ({type(e).__name__})')
        return MaskedDraft(args=args, counts=counts, marks=marks, before=self.before.grade, after=after)


#----------------------------------------------------------------------
# 가리기를 권할지 정하고 만들기
# -in : spec = 도구 규격, args = 도구 인자, note = 방금 본 등급 (None 이면 검사하지 않음)
# -out: MaskOffer | None
#----------------------------------------------------------------------
def make_mask_offer(checker, spec:ToolSpec, args:dict, note:GradeNote | None, client_ref:str)->MaskOffer | None:
    if checker is None or note is None or note.grade not in OFFER_GRADES:
        return None
    # 그림 설명처럼 글이 결과물이 아닌 도구는 뺌 (auto_args 는 그림 도구만 씀)
    if spec.review_arg == "" or len(spec.auto_args) > 0:
        return None
    _, counts, _ = _mask_args(args=args, types=None)
    if len(counts) == 0:
        return None
    return MaskOffer(checker=checker, spec=spec, args=args, before=note, client_ref=client_ref, counts=counts, values=_found_values(args))


# [bong][2027-01-02] 인자 안에서 찾은 값들 => 가리는 글과 같은 자리만 봄 (FR-011)
# -out: {'phone': {'010-1234-5678': 1}, 'person': {'홍길동': 2}} (종류는 늘 같은 차례, 값은 나온 차례)
def _found_values(args:dict)->dict:
    texts = _texts(args)
    names = _known_names(args)
    found:dict = {}
    for text in texts.values():
        for type_name, values in private_values(text=text, names=names).items():
            times = found.setdefault(type_name, {})
            for value in values:
                times[value] = times.get(value, 0) + 1
    return {type_name: found[type_name] for type_name in PRIVATE_LABELS if type_name in found}


# 가릴 글이 든 인자들 => template 은 등록한 템플릿의 이름이라 뺌
def _texts(args:dict)->dict:
    return {name: value for name, value in args.items() if isinstance(value, str) and name != "template"}


# 본문의 '성명: 홍길동' 으로 확인한 이름을 파일 이름 '홍길동_경위서' 에서도 찾으려고 먼저 모음
def _known_names(args:dict)->set:
    names:set = set()
    for value in args.values():
        if isinstance(value, str):
            names |= private_names(value)
    return names


#----------------------------------------------------------------------
# 인자 안의 모든 글 가리기 (저장할 글 · 파일 이름 · 템플릿 칸의 값) => template 은 등록한 템플릿의 이름이라 그대로 둠
# -out: (가린 인자:dict, 종류별 개수:dict, 가린 뒤의 모양들:list)
#----------------------------------------------------------------------
def _mask_args(args:dict, types:list | None)->tuple[dict, dict, list]:
    names = _known_names(args)
    texts = _texts(args)
    masked_args:dict = {}
    totals:dict = {}
    marks:list = []
    for name, value in args.items():
        if name not in texts:
            masked_args[name] = value
            continue
        masked_args[name], shown, counts = mask_private(text=value, types=types, names=names)
        marks += [mark for mark in shown if mark not in marks]
        for type_name, number in counts.items():
            totals[type_name] = totals.get(type_name, 0) + number
    counts = {type_name: totals[type_name] for type_name in PRIVATE_LABELS if type_name in totals}      # 늘 같은 차례로
    return masked_args, counts, marks
