#----------------------------------------------------------------------
# 정답이 하나로 정해지는지 다시 보기 (DA-042) — 모델 없이, 만든 파일을 다시 읽어서
#----------------------------------------------------------------------
import re

from da_agent.korean_facts import Fact, extract_facts, is_same_fact

from .facts import SourceDoc, compact

__all__ = ["paragraphs_with", "has_value", "is_revision_good", "is_absent"]

PARTICLES = re.compile(r"(?:으로|에서|에게|부터|까지|은|는|이|가|을|를|의|와|과|및|시)$")


# 이 값이 적힌 문단 번호들 (표기가 달라도 같은 값이면 셈)
def paragraphs_with(paragraphs:list[str], known:Fact)->list[int]:
    return [number for number, paragraph in enumerate(paragraphs, start=1) if any(is_same_fact(fact, known) for fact in extract_facts(paragraph))]


# 문서에 이 값 글이 있는지
def has_value(paragraphs:list[str], value:str)->bool:
    return any(compact(value) in compact(paragraph) for paragraph in paragraphs)


#----------------------------------------------------------------------
# 만든 개정판이 바라던 모양인지
# -in : original = 원본 문단들, revised = 개정판을 다시 읽은 문단들
# -in : changes = [(바꾼 문단 번호, 옛 값, 새 값 글)]
# -out: 버릴 까닭 ('' 이면 좋음)
#----------------------------------------------------------------------
def is_revision_good(original:list[str], revised:list[str], changes:list[tuple[int, Fact, str]])->str:
    for _, old, new_value in changes:
        if len(paragraphs_with(paragraphs=revised, known=old)) > 0:
            return "개정판에 옛 값이 남음"
        if not has_value(paragraphs=revised, value=new_value):
            return "개정판에 새 값이 없음"
    # 다른 문단은 그대로여야 함 => 다른 문항의 정답이 흔들리지 않게
    left = {compact(paragraph) for paragraph in revised}
    changed = {number for number, paragraph in enumerate(original, start=1) if compact(paragraph) not in left}
    wanted = {loc for loc, _, _ in changes}
    return "" if changed <= wanted else "개정판에서 다른 글도 바뀜"


#----------------------------------------------------------------------
# 어떤 문서에도 없는 항목인지
# -in : subject = '하도급 승인 절차' => 통째로도 없고, 낱말 가운데 하나 이상은 어느 문서에도 없어야 함
#   (낱말이 모두 문서에 있으면 띄어 적혀 있을 뿐 답이 있을 수 있음)
#----------------------------------------------------------------------
def is_absent(subject:str, docs:list[SourceDoc])->bool:
    whole = compact("\n".join(doc.text for doc in docs))
    if compact(subject) == "" or compact(subject) in whole:
        return False
    words = [PARTICLES.sub("", word) for word in re.findall(r"[가-힣A-Za-z0-9]+", subject)]
    words = [word for word in words if len(word) >= 2]
    return any(compact(word) not in whole for word in words)
