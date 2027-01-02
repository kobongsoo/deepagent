#----------------------------------------------------------------------
# 훑은 결과를 글로 (DA-053) — 첫 줄의 수와 표는 모두 프로그램이 만든다 (FR-004)
#----------------------------------------------------------------------
from .runner import minutes_text
from .survey import Finding, Survey

__all__ = ["REST_QUESTION", "count_line", "screen_report", "short_report"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_ROWS = 100                          # 화면에 보일 문서 수
MAX_FAILED = 30                         # 화면에 보일 못 읽은 문서 수
MAX_MODEL_ROWS = 30                     # 모델에 돌려줄 문서 수
MAX_QUOTE = 120
REST_QUESTION = "나머지도 읽어줘"       # 낱말로 찾은 뒤 이 말이면 시작을 다시 묻지 않고 읽음 (웹의 [나머지도 읽기] 도 이 말을 보냄)


def _time_text(seconds:float)->str:
    whole = round(seconds)
    return f'{whole}초' if whole < 60 else f'{whole // 60}분 {whole % 60}초'


def _cell(text:str)->str:
    return " ".join(text.split()).replace("|", "\\|")


def _quote(text:str)->str:
    cleaned = _cell(text)
    return cleaned if len(cleaned) <= MAX_QUOTE else cleaned[:MAX_QUOTE] + "…"


#----------------------------------------------------------------------
# 낱말로 먼저 찾았을 때의 첫 줄 (US8) => 읽지 않은 수를 늘 적음 (FR-041)
# -out: '300건에서 낱말로 찾았습니다. 낱말이 있는 문서 50건 · 없는 문서 250건은 아직 읽지 않았습니다 (14초)'
#----------------------------------------------------------------------
def _words_line(survey:Survey)->str:
    docs = survey.shown_docs()
    failed = survey.counts()["failed"]
    unseen = sum(1 for doc in docs if doc.places is None and not doc.is_failed)          # 도중에 멈춰 찾아보지 못한 것
    without = len(docs) - survey.word_docs() - failed - unseen
    text = f'{len(docs)}건에서 낱말로 찾았습니다. 낱말이 있는 문서 {survey.word_docs()}건'
    if without > 0:
        text += f' · 없는 문서 {without}건은 아직 읽지 않았습니다'
    others = [f'{name} {count}건' for name, count in [("아직 찾아보지 못한 문서", unseen), ("못 읽음", failed)] if count > 0]
    if len(others) > 0:
        text += f'. {" · ".join(others)}'
    return f'{text} ({_time_text(survey.seconds)})'


#----------------------------------------------------------------------
# 첫 줄 -out: '120건 중 117건을 끝까지 읽었습니다. 일부만 읽음 1건 · 못 읽음 2건 (4분 12초)'
#----------------------------------------------------------------------
def count_line(survey:Survey)->str:
    if survey.is_by_words:
        return _words_line(survey)
    counts = survey.counts()
    total = sum(counts.values())
    if counts["read"] == total:
        text = f'{total}건을 모두 끝까지 읽었습니다.'
    else:
        names = [("partial", "일부만 읽음"), ("failed", "못 읽음"), ("unread", "읽지 않음")]
        parts = [f'{name} {counts[key]}건' for key, name in names if counts[key] > 0]
        text = f'{total}건 중 {counts["read"]}건을 끝까지 읽었습니다. {" · ".join(parts)}'
    return f'{text} ({_time_text(survey.seconds)})'


def _table(findings:list[Finding], has_note:bool)->list[str]:
    heads = ["번호", "문서", "근거 문장", "자리", "원문"] + (["확인할 까닭"] if has_note else [])
    lines = ["| " + " | ".join(heads) + " |", "|" + "---|" * len(heads)]
    for number, finding in enumerate(findings[:MAX_ROWS], start=1):
        cells = [str(number), _cell(finding.doc.title), _quote(finding.quote), _cell(finding.place) or "-", f'[{finding.doc.doc_id}]']
        if has_note:
            cells.append(finding.note)
        lines.append("| " + " | ".join(cells) + " |")
    if len(findings) > MAX_ROWS:
        lines.append(f'\n(앞의 {MAX_ROWS}건만 보였습니다. 나머지 {len(findings) - MAX_ROWS}건은 폴더를 나누어 다시 찾아 주세요)')
    return lines


#----------------------------------------------------------------------
# 못 읽은 것이 있으면 '없다' 고 하지 않음
#----------------------------------------------------------------------
def _nothing_line(survey:Survey)->str:
    if survey.is_by_words:
        return "낱말로는 맞는 문서를 찾지 못했습니다. 아직 읽지 않은 문서에 있을 수 있습니다."
    counts = survey.counts()
    if counts["read"] == sum(counts.values()):
        return "맞는 문서가 없습니다."
    return "읽은 것에서는 맞는 문서를 찾지 못했습니다. 다 읽지 못한 문서에 있을 수 있습니다."


#----------------------------------------------------------------------
# 낱말로 찾은 뒤 나머지를 어떻게 읽는지 (FR-042) => 터미널에는 단추가 없어 글로도 알림
#----------------------------------------------------------------------
def _rest_notes(survey:Survey)->list[str]:
    notes:list = []
    if survey.stop_reason != "":
        reason = {"stopped": "멈춰서", "time": "시간 상한이 되어"}[survey.stop_reason]
        notes.append(f'{reason} 낱말로 찾기를 다 마치지 못했습니다')
    left = len(survey.open_docs())
    if left > 0:
        time_text = f' ({minutes_text(survey.left_sec)})' if survey.left_sec > 0 else ""
        notes.append(f'다른 말로 적힌 것은 낱말로 찾을 수 없습니다. "{REST_QUESTION}"라고 하면 나머지 {left}건을 끝까지 읽습니다{time_text}')
    return notes


#----------------------------------------------------------------------
# 화면에 그대로 붙일 글
#----------------------------------------------------------------------
def screen_report(survey:Survey)->str:
    sure, check = survey.results()
    counts = survey.counts()
    lines = [f'**{count_line(survey)}**']
    if survey.is_by_words:
        lines += ["", f'찾은 낱말: {_cell(", ".join(survey.words))}', ""]

    # 1) 찾은 것
    if len(sure) + len(check) == 0:
        lines.append(_nothing_line(survey))
    else:
        lines.append(f'찾음 {len(sure)}건 · 확인 필요 {len(check)}건')
    if len(sure) > 0:
        lines += ["", "**찾음**", ""] + _table(findings=sure, has_note=False)
    if len(check) > 0:
        lines += ["", "**확인 필요** — 맞을 수도 있어 빼지 않았습니다. 원문을 보고 정해 주세요", ""] + _table(findings=check, has_note=True)

    # 2) 다 읽지 못한 것
    missed = [doc for doc in survey.shown_docs() if doc.state() in ["partial", "failed"]]
    if len(missed) > 0:
        names = {"partial": "일부만 읽음", "failed": "못 읽음"}
        lines += ["", "**다 읽지 못한 문서**", "", "| 문서 | 상태 | 까닭 |", "|---|---|---|"]
        lines += [f'| {_cell(doc.title)} | {names[doc.state()]} | {_cell(doc.reason_text())} |' for doc in missed[:MAX_FAILED]]
        if len(missed) > MAX_FAILED:
            lines.append(f'\n(밖에 {len(missed) - MAX_FAILED}건)')
    notes = list(survey.notices)
    if survey.hidden_count() > 0:                           # 이름은 알리지 않음 (FR-014)
        notes.append(f'지금 보기 범위로 볼 수 없는 문서 {survey.hidden_count()}건은 뺐습니다')
    if survey.skipped_files > 0:
        notes.append(f'문서가 아닌 파일(그림 · 압축 등) {survey.skipped_files}개는 세지 않았습니다')
    word_found = sum(1 for doc in survey.shown_docs() if doc.is_word_found)
    if survey.is_by_words:
        notes += _rest_notes(survey)
    elif word_found > 0:
        notes.append(f'낱말로 찾은 {word_found}건은 근거 문장을 확인했으므로 다시 읽지 않았습니다')
    if counts["unread"] > 0 and not survey.is_by_words:
        reason = {"stopped": "멈춰서", "time": "시간 상한이 되어"}.get(survey.stop_reason, "")
        notes.append(f'{reason} {counts["unread"]}건은 읽지 않았습니다. "이어서 읽어줘"라고 하면 남은 것을 읽습니다'.strip())
    if len(notes) > 0:
        lines += [""] + [f'- {note}' for note in notes]
    return "\n".join(lines)


#----------------------------------------------------------------------
# 모델에 돌려줄 글 => 다음 질문에 답할 수 있을 만큼만
# => 근거 문장을 빼면 안 됨 : 이름과 번호만 주었더니 모델이 없는 조항을 지어 표로 적었음
#----------------------------------------------------------------------
def short_report(survey:Survey)->str:
    sure, check = survey.results()
    lines = [count_line(survey), f'찾음 {len(sure)}건 · 확인 필요 {len(check)}건' if len(sure) + len(check) > 0 else _nothing_line(survey)]
    for title, findings in [("찾음", sure), ("확인 필요", check)]:
        for finding in findings[:MAX_MODEL_ROWS]:
            lines.append(f'- {title}: {finding.doc.title} [{finding.doc.doc_id}] "{_quote(finding.quote)}"')
        if len(findings) > MAX_MODEL_ROWS:
            lines.append(f'- {title}: 밖에 {len(findings) - MAX_MODEL_ROWS}건')
    return "\n".join(lines)
