#----------------------------------------------------------------------
# 안 끝난 일 찾기 (DA-052 US1) — 상태와 날짜로만 정한다. 모델에 이력을 주지 않는다
# - 뒤에 같은 일을 끝냈으면 닫고, 같은 일을 여러 번 하다 말았으면 마지막 것만 남긴다 (FR-009)
# - 저장한 문서는 파일을 다시 열어 [확인 필요]를 센다. 없어졌거나 파일을 옮겼으면 끝난 것
#--------------------------------------------------------------------------------
# 호출 예시
# found, waiting = find_unfinished(store=store, same=SameWork(store), now=now, count_marks=count_checks)
#--------------------------------------------------------------------------------
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from .entry import result_paths
from .store import open_rule, work_title

__all__ = ["RULE_LABELS", "Unfinished", "find_unfinished"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
LOOK_DAYS = 14                                  # 이보다 오래된 일은 알리지 않음 (목록에는 남음)
MAX_TOLD = {"marks": 2, "rejected": 2, "failed": 2, "handed": 1, "shop": 1}         # 규칙마다 알리는 횟수 (FR-015)
RULE_LABELS = {"marks": "[확인 필요]가 남은 문서", "rejected": "저장하지 않은 초안", "failed": "만들다 멈춘 일", "handed": "화면에 채워 둔 일", "shop": "쇼핑 마무리",
               "repeat": "되풀이하는 일 권하기", "week": "한 주 모음"}


# 알릴 것 하나
@dataclass
class Unfinished:
    work:dict
    rule:str                                    # RULE_LABELS 의 이름
    title:str                                   # '출장 계획서.docx 가 …'
    reason:str                                  # 까닭 : 날짜 · 남은 수 (FR-014)


# '어제 15:20' · '12/31 15:20'
def _when(time_text:str, now:datetime)->str:
    moment = datetime.fromisoformat(time_text)
    gap = (now.date() - moment.date()).days
    day = {0: "오늘", 1: "어제"}.get(gap, f'{moment.month}/{moment.day}')
    return f'{day} {moment:%H:%M}'


#----------------------------------------------------------------------
# 안 끝난 일들 찾기 => 저절로 끝난 것은 장부에 그렇게 적음
# -in : count_marks = 파일 경로 → 남은 [확인 필요] 수
# -out: (found:list[Unfinished] 새것부터, waiting:list[dict] = 아직 하루가 안 된 일)
#----------------------------------------------------------------------
def find_unfinished(store, same, now:datetime, count_marks:Callable[[str], int])->tuple[list[Unfinished], list[dict]]:
    works = store.find(now=now, days=LOOK_DAYS + 1)
    found:list = []
    waiting:list = []
    for number, work in enumerate(works):               # 새것부터 => works[:number] 는 이 일보다 뒤에 한 일
        if not work["is_open"]:
            continue
        # 1) 파일이 바뀌었는지
        if open_rule(work) == "marks":
            paths = result_paths(work["files"])
            left = sum(count_marks(path) for path in paths if os.path.isfile(path))
            if left == 0:                               # 표시를 다 고쳤거나, 옮기거나 지움 => 잃어버렸다고 말하지 않음
                store.close(work["id"], by="file", now=now)
                continue
            if left != work["open_marks"]:
                store.set_open_marks(work["id"], left)
                work["open_marks"] = left
        # 2) 뒤에 같은 일을 했는지 ('모름' 은 같은 일로 봄 => 헛알림을 줄이는 쪽)
        closed_by = _closed_by_later(work=work, later_works=works[:number], same=same)
        if closed_by != "":
            store.close(work["id"], by=closed_by, now=now)
            continue
        # 3) 하루가 지났는지 · 이미 다 알렸는지
        if datetime.fromisoformat(work["time"]).date() >= now.date():
            waiting.append(work)
            continue
        today = f'{now:%Y-%m-%d}'
        if today in work["told"] or len(work["told"]) < MAX_TOLD[open_rule(work)]:
            found.append(_describe(work=work, now=now))
    return found, waiting


# 뒤에 한 같은 일 -out: 'later'(끝냄) | 'again'(또 하다 맒 => 그쪽이 이어받음) | ''
def _closed_by_later(work:dict, later_works:list[dict], same)->str:
    for later in later_works:
        is_result = later["kind"] == work["kind"] and (later["state"] == "done" or open_rule(later) != "")
        if not is_result or same.check(work, later) is False:
            continue
        # [확인 필요]가 남은 문서는 그대로 있는데 새로 만들다 만 것이면 둘 다 둠
        if open_rule(work) == "marks" and later["state"] != "done":
            continue
        return "again" if open_rule(later) != "" else "later"
    return ""


# 카드에 적을 글 => deepagent 가 확인할 수 없는 것은 물음으로만 (FR-017)
def _describe(work:dict, now:datetime)->Unfinished:
    rule, name, when = open_rule(work), work_title(work), _when(work["time"], now)
    title, reason = {
        "marks": (f'마무리되지 않음: {name}', f'{when} 저장 · [확인 필요] {work["open_marks"]}곳이 남아 있습니다'),
        "rejected": (f'저장하지 않은 초안: {name}', f'{when} 에 만들었지만 저장하지 않았습니다'),
        "failed": (f'만들다 멈춤: {name}', f'{when} 에 {work["kind"]}을(를) 만들다 끝내지 못했습니다'),
        "handed": (f'올리셨는지 확인해 주세요: {name}', f'{when} 에 화면을 채워 두었습니다. 그 뒤는 deepagent 가 알 수 없습니다'),
        "shop": (f'마무리하셨나요? {name}', f'{when} 에 상품 화면이나 장바구니까지 열었습니다. 그 뒤는 deepagent 가 알 수 없습니다'),
    }[rule]
    return Unfinished(work=work, rule=rule, title=title, reason=reason)
