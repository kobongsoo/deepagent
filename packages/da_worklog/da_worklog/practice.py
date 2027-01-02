#----------------------------------------------------------------------
# 연습용 한 일 석 달치 (DA-052 T029) — 모두 지어낸 것. 연습 화면에서만 씀
# - 안 끝난 일 다섯 가지 경우와, 겉보기에는 안 끝났지만 뒤에 끝낸 일(알리면 안 됨)을 함께 넣는다
#----------------------------------------------------------------------
import os
from datetime import datetime, timedelta

from .store import WorkDraft, WorkStore

__all__ = ["add_practice_works"]

# (며칠 앞, 시, 종류, 상태, 부탁한 말, 레시피, 파일 이름, 남은 [확인 필요])
WORKS = [
    # 알려야 하는 것
    (1, 15, "문서", "done", "1월 부산 출장 계획서 만들어줘", "문서초안작성", "부산출장계획서.md", 3),
    (1, 16, "문서", "rejected", "신입사원 교육 안내문 써줘", "문서초안작성", "", 0),
    (2, 11, "그림", "failed", "봄맞이 행사 포스터 그려줘", "그림만들기", "", 0),
    (1, 10, "화면 채우기", "handed", "다음 주 금요일 연차 신청해줘", "휴가신청전자결제", "", 0),
    (3, 14, "쇼핑", "handed", "무선 마우스 3만원 안쪽으로 찾아줘", "쇼핑몰구매", "", 0),
    # 뒤에 끝냈으므로 알리지 않는 것
    (4, 9, "문서", "rejected", "노트북 구매 품의서 만들어줘", "문서초안작성", "", 0),
    (4, 10, "문서", "done", "노트북 구매 품의서 다시 만들어줘", "문서초안작성", "노트북구매품의서.md", 0),
    (5, 13, "문서", "done", "창립기념일 인사말 써줘", "문서초안작성", "창립기념일인사말.md", 0),
    # 일부러 멈춘 것 · 찾기 · 색인 · 메일 => 알리지 않는 것
    (1, 9, "찾기", "done", "숙박비 한도가 얼마야", "", "", 0),
    (2, 9, "문서", "stopped", "사내 체육대회 공지 써줘", "문서초안작성", "", 0),
    (2, 17, "색인", "done", "", "", "", 0),
    (3, 9, "메일", "done", "", "메일답장초안", "", 0),
    (6, 10, "메신저", "handed", "", "메신저글쓰기", "", 0),
    (9, 16, "음성", "done", "출장 규정 요약을 음성 파일로 만들어줘", "음성파일만들기", "출장규정요약.md", 0),
]
WEEKLY = "주간보고 만들어줘"                    # 월요일마다
QUESTION = "이번 주 연차 쓰는 사람 누구야"          # 화요일마다 묻는 것 (예약으로 만들 수 있음)
MONTHLY = "월간 실적 보고서 만들어줘"            # 달마다 첫 근무일쯤


#----------------------------------------------------------------------
# 지어낸 기록 넣기 => 있던 연습 기록은 지우고 처음부터
# -in : folder = 지어낸 문서를 둘 폴더, now = 연습 시계
#----------------------------------------------------------------------
def add_practice_works(store:WorkStore, folder:str, now:datetime):
    os.makedirs(folder, exist_ok=True)
    store.turn_on(now)
    store.clear()
    rows = [(days, hour, WorkDraft(kind=kind, state=state, request=request, recipe=recipe, files=[os.path.join(folder, name)] if name else [], open_marks=marks))
            for days, hour, kind, state, request, recipe, name, marks in WORKS]
    for days in range(1, 90):                           # 되풀이하는 일
        moment = now - timedelta(days=days)
        if moment.weekday() == 0:
            rows.append((days, 9, WorkDraft(kind="문서", state="done", request=WEEKLY, recipe="문서초안작성", tools=["search_docs", "create_document"], files=[os.path.join(folder, f'주간보고_{moment:%m%d}.md')])))
        if moment.weekday() == 1:
            rows.append((days, 9, WorkDraft(kind="찾기", state="done", request=QUESTION, tools=["search_docs"])))
        if moment.day == 3:
            rows.append((days, 10, WorkDraft(kind="문서", state="done", request=MONTHLY, recipe="문서초안작성", tools=["search_docs", "create_document"], files=[os.path.join(folder, f'월간실적_{moment:%Y%m}.md')])))
    rows.sort(key=lambda row: (-row[0], row[1]))
    for days, hour, draft in rows:
        if len(draft.files) > 0:
            _write_file(path=draft.files[0], title=draft.request, marks=draft.open_marks)
        store.add(draft, now=(now - timedelta(days=days)).replace(hour=hour, minute=20, second=0, microsecond=0))


def _write_file(path:str, title:str, marks:int):
    lines = [f'# {os.path.splitext(os.path.basename(path))[0]}', "", f'연습용으로 지어낸 문서입니다. 부탁한 말: {title}', ""]
    lines += [f'- {name}: [확인 필요]' for name in ["출장 기간", "숙박 장소", "예산", "담당자"][:marks]]
    with open(path, "w", encoding="utf-8") as file:
        file.write("\n".join(lines) + "\n")
