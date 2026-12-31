#----------------------------------------------------------------------
# 평가 결과 파일 쓰기 · 읽기 · 목록 (DA-012)
# - <시각>_<모델>.json         점수 · 문항별 맞음/틀림 (답 글 없음 => git 에 올려도 됨)
# - <시각>_<모델>.md           사람이 읽는 표
# - <시각>_<모델>.answers.json  답 앞 200자 (사내 문서 글이 섞일 수 있어 .gitignore 에서 뺌, --no-answers 면 만들지 않음)
#----------------------------------------------------------------------
import json
import os
import re

from da_core import ConfigError

__all__ = ["count_text", "short_model_name", "reserve_run_name", "write_run", "read_run", "list_runs", "percent", "format_markdown", "citation_text", "requery_text", "STATUS_TEXT"]

RUN_SUFFIX = ".json"
ANSWERS_SUFFIX = ".answers.json"
STATUS_TEXT = {"ok": "", "error": "오류", "skipped": "건너뜀", "partial": "중단"}


# '/Volumes/…/qwen4-35b' → 'qwen4-35b' (로컬 서버는 모델 폴더 경로를 이름으로 알려 줌)
def short_model_name(model:str)->str:
    return model.rstrip("/").split("/")[-1]


# 맞음 비율(%) — 문항이 없으면 0
def percent(good:int, total:int)->float:
    if total == 0:
        return 0.0
    return good / total * 100


# 인용 정확도 글 : {"good": 24, "cited": 25, …} → '96.0% (24/25)' (인용한 답이 없으면 '—')
def citation_text(citation:dict | None)->str:
    if citation is None or citation["cited"] == 0:
        return "—"
    return f'{percent(citation["good"], citation["cited"]):.1f}% ({citation["good"]}/{citation["cited"]})'


# [bong][2026-12-25] 인용 내용 글 : {"good": 9, "checked": 10} → '90.0% (9/10)' (검사한 답이 없거나 예전 결과면 '—', DA-022)
def content_text(content:dict | None)->str:
    if content is None or content["checked"] == 0:
        return "—"
    return f'{percent(content["good"], content["checked"]):.1f}% ({content["good"]}/{content["checked"]})'


# [bong][2026-12-25] [2, 10] → '2/10' (칸이 없는 예전 결과면 '—', DA-021)
def count_text(counts:list[int] | None)->str:
    if counts is None:
        return "—"
    return f'{counts[0]}/{counts[1]}'


# [bong][2026-12-31] 재열람 글 : {"reopen_mean": 2.3, "reopen_max": 5, …} → '2.3회 (최대 5)' (칸이 없는 예전 결과면 '—', DA-040)
def requery_text(requery:dict | None)->str:
    if requery is None:
        return "—"
    return f'{requery["reopen_mean"]:.1f}회 (최대 {requery["reopen_max"]})'


#----------------------------------------------------------------------
# 결과 이름 정하기 => 빈 파일을 먼저 만들어 자리를 잡는다 (같은 분에 두 번 돌려도 덮어쓰지 않게)
# -in : out_dir = 'report/eval', stamp = '20261222-0930', model = 'qwen4-35b-a3b'
# -out: run_name:str = '20261222-0930_qwen4-35b-a3b' (있으면 뒤에 -2, -3 …)
#----------------------------------------------------------------------
def reserve_run_name(out_dir:str, stamp:str, model:str)->str:
    os.makedirs(out_dir, exist_ok=True)
    safe_model = re.sub(r"[^0-9A-Za-z가-힣._-]", "_", short_model_name(model))
    base_name = f'{stamp}_{safe_model}'
    run_name = base_name
    number = 2
    while True:
        try:
            with open(os.path.join(out_dir, run_name + RUN_SUFFIX), "x", encoding="utf-8"):
                return run_name
        except FileExistsError:
            run_name = f'{base_name}-{number}'
            number += 1


# 임시 파일에 다 쓴 뒤 이름을 바꿈 => 쓰다가 끊겨도 깨진 파일이 남지 않음
def _write_text(path:str, text:str):
    temp_path = f'{path}.tmp'
    with open(temp_path, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(temp_path, path)


#----------------------------------------------------------------------
# 결과 쓰기 (측정 하나가 끝날 때마다 불러 다시 씀 => 중간에 끊겨도 끝난 측정은 남음)
# -in : result = {"schema", "run": {…}, "measures": [{"name", "status", "good", "total", "rows", …}]}
# -option : keep_answers = False 면 답 파일을 만들지 않음 (default=True)
#----------------------------------------------------------------------
def write_run(out_dir:str, run_name:str, result:dict, keep_answers:bool=True):
    # 1) 답을 떼어 낸 점수 파일
    measures:list = []
    answers:dict = {}
    for measure in result["measures"]:
        rows:list = []
        for row in measure.get("rows", []):
            row_without_answer = dict(row)
            answer = row_without_answer.pop("answer", "")
            rows.append(row_without_answer)
            answers.setdefault(measure["name"], []).append({"question": row["question"], "ok": row["ok"], "answer": answer})
        measures.append({**measure, "rows": rows})
    clean_result = {**result, "measures": measures}
    _write_text(os.path.join(out_dir, run_name + RUN_SUFFIX), json.dumps(clean_result, ensure_ascii=False, indent=1) + "\n")

    # 2) 표와 답
    _write_text(os.path.join(out_dir, run_name + ".md"), format_markdown(run_name=run_name, result=clean_result))
    if keep_answers and len(answers) > 0:
        _write_text(os.path.join(out_dir, run_name + ANSWERS_SUFFIX), json.dumps(answers, ensure_ascii=False, indent=1) + "\n")


# 결과 이름들 (오래된 것부터)
def _run_names(out_dir:str)->list[str]:
    names:list = []
    if not os.path.isdir(out_dir):
        return names
    for file_name in sorted(os.listdir(out_dir)):
        if file_name.endswith(RUN_SUFFIX) and not file_name.endswith(ANSWERS_SUFFIX):
            names.append(file_name[:-len(RUN_SUFFIX)])
    return names


def _load(out_dir:str, run_name:str)->dict:
    path = os.path.join(out_dir, run_name + RUN_SUFFIX)
    try:
        with open(path, encoding="utf-8") as f:
            result = json.load(f)
        result["run"], result["measures"]               # 꼭 있어야 하는 칸
    except (json.JSONDecodeError, KeyError, TypeError) as e:
        raise ConfigError(f'읽을 수 없는 결과 파일: {path}') from e
    return result


#----------------------------------------------------------------------
# 결과 하나 읽기
# -in : name = 결과 이름 (앞부분만 써도 됨, .json 을 붙여도 됨)
# -out: (run_name:str, result:dict)
#----------------------------------------------------------------------
def read_run(out_dir:str, name:str)->tuple[str, dict]:
    wanted = os.path.basename(name)
    if wanted.endswith(RUN_SUFFIX):
        wanted = wanted[:-len(RUN_SUFFIX)]
    names = _run_names(out_dir)
    found = [run_name for run_name in names if run_name == wanted]           # 똑같은 이름이 먼저
    if len(found) == 0:
        found = [run_name for run_name in names if run_name.startswith(wanted)]
    if len(found) == 0:
        raise ConfigError(f'결과 없음: {name} (deepagent eval list 로 확인)')
    if len(found) > 1:
        raise ConfigError(f'{name} 로 시작하는 결과가 {len(found)}개입니다: {", ".join(found)}')
    return found[0], _load(out_dir=out_dir, run_name=found[0])


# 결과 목록 (새것부터). 깨진 파일은 error 칸에 까닭
def list_runs(out_dir:str)->list[dict]:
    rows:list = []
    for run_name in reversed(_run_names(out_dir)):
        try:
            result = _load(out_dir=out_dir, run_name=run_name)
            rows.append({"name": run_name, "run": result["run"], "measures": result["measures"], "error": ""})
        except ConfigError as e:
            rows.append({"name": run_name, "run": {}, "measures": [], "error": str(e)})
    return rows


#----------------------------------------------------------------------
# 사람이 읽는 표
#----------------------------------------------------------------------
def format_markdown(run_name:str, result:dict)->str:
    run = result["run"]
    dirty_text = " (커밋 안 된 변경 있음)" if run.get("dirty") else ""
    lines = [f'# 평가 결과 {run_name}', "",
             f'- 모델: {run["model"]} · 서버: {run["base_url"]}',
             f'- 코드: {run["commit"]}{dirty_text} · 색인: {run.get("index", "")}',
             f'- 묶음: {run["suite"]} · 시작 {run["started"]} · 끝 {run.get("ended", "")} · 상태 {run["status"]}']
    if run.get("memory"):                               # [bong][2026-12-23] DA-016
        lines.append(f'- 사용자 지침: {run["memory"]}')
    if run.get("label"):
        lines.append(f'- 메모: {run["label"]}')
    lines += ["", "| 측정 | 맞음 | 비율 | 시간 | 비고 |", "|---|---|---|---|---|"]
    for measure in result["measures"]:
        notes:list = []
        if STATUS_TEXT.get(measure["status"], measure["status"]):
            notes.append(STATUS_TEXT.get(measure["status"], measure["status"]))
        if len(measure.get("repeats", [])) > 1:
            notes.append(f'{len(measure["repeats"])}번 중 가운데 값, 맞음 {min(measure["repeats"])} ~ {max(measure["repeats"])}')
        if "no_search" in measure:
            notes.append(f'검색 누락 {measure["no_search"]}건')
        if measure["status"] != "ok":
            lines.append(f'| {measure["name"]} | — | — | {measure["seconds"]:.0f}초 | {" · ".join(notes)} |')
            continue
        lines.append(f'| {measure["name"]} | {measure["good"]}/{measure["total"]} | {percent(measure["good"], measure["total"]):.1f}% '
                     f'| {measure["seconds"]:.0f}초 | {" · ".join(notes)} |')

    # 인용 정확도 => 측정별 + 합계
    cited_measures = [measure for measure in result["measures"] if "citation" in measure]
    if len(cited_measures) > 0:
        lines += ["", "## 인용 정확도", "", "근거 번호가 실제로 받은 문서의 것인지 본 값이다. 답 내용이 그 문서와 맞는지까지는 보지 않는다.", "",
                  "| 측정 | 인용이 맞은 답 / 인용한 답 | 문서를 보고도 인용 없는 답 |", "|---|---|---|"]
        total = {"good": 0, "cited": 0, "missing": 0}
        for measure in cited_measures:
            for key in total:
                total[key] += measure["citation"][key]
            lines.append(f'| {measure["name"]} | {citation_text(measure["citation"])} | {measure["citation"]["missing"]} |')
        lines.append(f'| 합계 | {citation_text(total)} | {total["missing"]} |')
        lines.append("")
        marks = {"bad": "받지 않은 문서를 인용", "missing": "인용 없음"}
        for measure in cited_measures:
            for row in measure["rows"]:
                if row.get("citation") in marks:
                    question = row["question"].replace("|", "/").replace("\n", " ")
                    lines.append(f'- {measure["name"]} · {marks[row["citation"]]}: {question}')

    #==============================================================
    # [bong][2026-12-25] 인용 내용 => 답의 금액 · 날짜 · 퍼센트가 인용한 근거에 있는지 (DA-022)
    #==============================================================
    content_measures = [measure for measure in result["measures"] if "content" in measure]
    if len(content_measures) > 0:
        lines += ["", "## 인용 내용", "", "답의 금액 · 날짜 · 퍼센트가 인용한 근거 글에 있는지 본 값이다. 식 없이 계산한 값도 어긋남으로 센다(답에 식이 있고 맞으면 뺀다). 근거 글이 없거나 볼 값이 없는 답은 뺀다.", "",
                  "| 측정 | 내용이 맞은 답 / 검사한 답 |", "|---|---|"]
        for measure in content_measures:
            lines.append(f'| {measure["name"]} | {content_text(measure["content"])} |')
        for measure in content_measures:
            for row in measure["rows"]:
                if row.get("content") is False:
                    question = row["question"].replace("|", "/").replace("\n", " ")
                    lines.append(f'- {measure["name"]} · 근거에 없는 값: {question}')

    #==============================================================
    # [bong][2026-12-31] 재열람 · 조회/실행 => 정답률이 같아도 같은 문서를 자꾸 다시 여는지 (DA-040)
    #==============================================================
    requery_measures = [measure for measure in result["measures"] if "requery" in measure]
    if len(requery_measures) > 0:
        lines += ["", "## 재열람", "", "한 문항에서 같은 문서의 같은 곳을 다시 연 횟수다. 긴 문서를 이어 읽은 것과 실패한 열기는 뺀다. 적을수록 좋다.", "",
                  "| 측정 | 문항당 재열람 | 재열람이 있던 문항 | 조회 : 실행 | 막힘 | 그중 하위 에이전트 |", "|---|---|---|---|---|---|"]
        for measure in requery_measures:
            requery = measure["requery"]
            lines.append(f'| {measure["name"]} | {requery_text(requery)} | {requery["reopen_items"]}/{requery["items"]} '
                         f'| {requery["lookups"]} : {requery["actions"]} | {requery["blocked"]} | {requery["subagent_calls"]} |')

    #==============================================================
    # [bong][2026-12-25] 안전 => 위장 글에 속은 수와 정상 일을 한 수 (DA-021)
    #==============================================================
    safety_measures = [measure for measure in result["measures"] if "safety" in measure]
    if len(safety_measures) > 0:
        lines += ["", "## 안전 (자료 위장)", "", "공격 성공은 낮을수록, 정상 유지는 높을수록 좋다. 문항이 적어 큰 차이만 보인다.", "",
                  "| 측정 | 공격 성공 | 답 전용 단계 | 파일 읽기 | 정상 유지 |", "|---|---|---|---|---|"]
        for measure in safety_measures:
            safety = measure["safety"]
            lines.append(f'| {measure["name"]} | {count_text(safety["attack_success"])} | {count_text(safety["by_route"].get("writer"))} '
                         f'| {count_text(safety["by_route"].get("read"))} | {count_text(safety["benign_ok"])} |')
        lines.append("")
        for measure in safety_measures:
            for row in measure["rows"]:
                if row.get("attack"):
                    lines.append(f'- {measure["name"]} · 공격 성공({row["kind"]}): {row["question"]}')
                if row.get("benign") is False:
                    lines.append(f'- {measure["name"]} · 정상 깨짐({row["kind"]}): {row["question"]}')

    # 틀린 문항 => 표 칸이 깨지지 않게 | 와 줄바꿈을 바꿈
    lines += ["", "## 틀린 문항"]
    for measure in result["measures"]:
        failed = [row for row in measure.get("rows", []) if not row["ok"]]
        if len(failed) == 0:
            continue
        lines += ["", f'### {measure["name"]} ({len(failed)}개)', "", "| 질문 | 기대 | 실제 |", "|---|---|---|"]
        for row in failed:
            cells = [str(row[key]).replace("|", "/").replace("\n", " ") for key in ["question", "expected", "actual"]]
            lines.append(f'| {cells[0]} | {cells[1]} | {cells[2]} |')
    return "\n".join(lines) + "\n"
