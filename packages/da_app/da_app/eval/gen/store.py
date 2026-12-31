#----------------------------------------------------------------------
# 문항 세트 쓰고 읽기 (DA-042)
# <out>/questions.jsonl · measure.toml(측정 정의) · report.md · docs/원본 · docs/생성
#----------------------------------------------------------------------
import json
import os

from .questions import KIND_NAMES, Question

__all__ = ["QUESTIONS_FILE", "MEASURE_FILE", "REPORT_FILE", "write_set", "read_questions", "report_text"]

QUESTIONS_FILE = "questions.jsonl"
MEASURE_FILE = "measure.toml"
REPORT_FILE = "report.md"


# 문항 읽기 -in : folder = '/…/gen_a' -out: 줄마다 dict
def read_questions(folder:str)->list[dict]:
    with open(os.path.join(folder, QUESTIONS_FILE), encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip() != ""]


#----------------------------------------------------------------------
# 만든 결과를 사람이 볼 글로
# -in : info = {'docs': [(이름, 지문)], 'failed_docs': [(이름, 까닭)], 'model', 'seed', 'wanted': {종류: 수}, 'dropped': {까닭: 수}, 'seconds', 'made_at'}
#----------------------------------------------------------------------
def report_text(questions:list[Question], info:dict)->str:
    lines = ["# 평가 문항 자동 생성 결과", "",
             f'- 만든 때: {info["made_at"]} · 걸린 시간 {info["seconds"]:.0f}초', f'- 모델: {info["model"]} · seed {info["seed"]}', "",
             "| 종류 | 만든 수 | 바란 수 |", "|---|---|---|"]
    for kind, name in KIND_NAMES.items():
        made = sum(1 for question in questions if question.kind == kind)
        lines.append(f'| {name} | {made} | {info["wanted"][kind]} |')
    lines.append(f'| 합계 | {len(questions)} | {sum(info["wanted"].values())} |')
    lines += ["", "## 버린 후보", "", "| 까닭 | 수 |", "|---|---|"]
    for reason, count in sorted(info["dropped"].items(), key=lambda pair: -pair[1]):
        lines.append(f'| {reason} | {count} |')
    if len(info["dropped"]) == 0:
        lines.append("| 없음 | 0 |")
    lines += ["", "## 입력 문서", "", "| 문서 | 지문 |", "|---|---|"]
    lines += [f'| {name} | {sha} |' for name, sha in info["docs"]]
    lines += [f'| {name} | 읽지 못함: {reason} |' for name, reason in info["failed_docs"]]
    lines += ["", "## 문항", "", "사람이 한 번 훑어보고 어색한 문항은 questions.jsonl 에서 지운다.", "", "| 번호 | 종류 | 질문 | 정답 | 근거 |", "|---|---|---|---|---|"]
    for question in questions:
        places = " · ".join(f'{row["doc"]} {row["loc"]}' for row in question.evidence)
        cells = [question.id, KIND_NAMES[question.kind], question.question, question.answer, places]
        lines.append("| " + " | ".join(cell.replace("|", "/") for cell in cells) + " |")
    return "\n".join(lines) + "\n"


# 세트 쓰기 (문서는 먼저 docs 아래에 넣어 둔 상태)
def write_set(folder:str, questions:list[Question], info:dict):
    with open(os.path.join(folder, QUESTIONS_FILE), "w", encoding="utf-8") as f:
        for question in questions:
            f.write(json.dumps(question.row(), ensure_ascii=False) + "\n")
    # 측정 정의 : 세트 폴더는 이 파일이 있는 곳 => 폴더를 옮겨도 그대로 씀
    with open(os.path.join(folder, MEASURE_FILE), "w", encoding="utf-8") as f:
        f.write(f'# deepagent eval 의 [eval.suites] 에 이 파일의 절대경로를 적으면 측정 하나로 돕니다 (DA-042)\n'
                f'name = {json.dumps("gen_" + os.path.basename(folder), ensure_ascii=False)}\nscript = "measure_generated.py"\n'
                f'adapter = "common"\ncounts_search = true\ncounts_citation = true\n')
    with open(os.path.join(folder, REPORT_FILE), "w", encoding="utf-8") as f:
        f.write(report_text(questions=questions, info=info))
