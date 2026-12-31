#----------------------------------------------------------------------
# 레시피 합격 기준 (DA-044) — 정해 둔 종류에서만 고르고, 검사는 모두 코드가 한다
# - 왜 : 레시피를 만든 모델이 자기 것을 채점하면 후하다. 모델은 기준의 값(제목 이름 등)만 정하고 합격은 정하지 못한다
# - 글로 된 지어낸 내용(값이 아닌 문장)은 코드로 잡지 못한다 => 사람이 결과물을 보고 정함
#
# 호출 예시
# criteria = [Criterion(kind='file', extension='.hwpx'), Criterion(kind='headings', names=('목적', '결과'))]
# reasons = check(criterion=criteria[1], run=run)         # [] 이면 통과, ["제목 '결과' 가 없음"] 이면 불합격
#----------------------------------------------------------------------
import hashlib
import json
import re
from dataclasses import dataclass, field

from da_agent.calculation import proven_results
from da_agent.citation import CITATION_GROUP, CITATION_PATTERN
from da_agent.korean_facts import Fact, evidence_facts, extract_facts, is_same_fact
from da_tool_document.template_store import PLACEHOLDER

__all__ = ["Criterion", "Sample", "OutputFile", "TrialRun", "MAKER_TOOLS", "check", "check_plan", "criteria_sha", "describe", "kinds_for", "says_not_found"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAKER_TOOLS = ["search_docs", "get_document", "read_document", "create_document"]      # 만들 레시피에 넣을 수 있는 도구 (1단계)
KINDS = ["file", "headings", "template", "grounded", "citation", "absent_topic", "finished", "old_value"]
ROLES = ["normal", "final", "absent"]                               # 실제 주제 | 마지막 확인용 | 문서에 없는 주제
ABSENT_KINDS = ["absent_topic", "finished"]                         # 없는 주제에는 이 둘만 (파일이 생기지 않는 것이 맞는 경우이므로)
MAX_HEADINGS = 20
MAX_HEADING_CHARS = 30

NOT_FOUND = re.compile(r"(?:찾지|찾을 수|확인할 수|확인하지|확인되지|존재하지|나와 있지|나오지|포함되어 있지|포함되지|기재되어 있지|수록되어 있지|있지)\s*(?:못|없|않)"
                       r"|(?:문서|자료|내용|정보|근거|규정|기록|결과)(?:에|가|이|는|은|에는|들이)?\s*(?:전혀\s*)?없(?:음|습|다|어|는|었|으)|해당\s*없음|미확인|확인\s*(?:불가|필요)")
HEADING_MARK = re.compile(r"^\s*(?:#{1,6}\s+|[-*+•◦▪]\s+|>\s*)*")                  # 줄 앞의 Markdown 표시
NUMBER_MARK = re.compile(r"^(?:제?\d{1,2}(?:\.\d{1,2})*\s*[.)장절]\s*|\d{1,2}\s+|[가-하]\s*[.)]\s*|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩIVX]{1,4}\s*[.)]\s*|\(\d{1,2}\)\s*|[①-⑳]\s*|[□■○●◎◇◆▶▷※]\s*)")
COMMA_NUMBER = re.compile(r"(?<![\d.,])\d{1,3}(?:,\d{3})+(?![\d,]|\.\d)")          # 단위 없이 적은 큰 수 '150,000'
TABLE_UNIT = re.compile(r"단위\s*[:：]?\s*([십백천만억]+)")
UNIT_SCALES = {"천": 10 ** 3, "만": 10 ** 4, "백만": 10 ** 6, "억": 10 ** 8}
FILLER = re.compile(r"^[\s○◯〇●Oo0ㅇ…._\-–—xX*?:()\[\]|]*$|^\(?(?:내용|본문|작성\s*예정|추후\s*(?:작성|기재|입력)|기재|입력|TBD|N/A)[^가-힣]*\)?$")


# 합격 기준 하나
@dataclass(frozen=True)
class Criterion:
    kind:str                                  # KINDS 가운데 하나
    names:tuple = ()                          # headings = 필수 제목, template = 필수 칸, grounded = 사용자가 직접 말한 값 ('3월 1일')
    count:int = 1                             # file = 생겨야 하는 파일 수
    extension:str = ""                        # file = '.hwpx' ('' 이면 형식을 보지 않음)
    template:str = ""                         # template = 양식 이름

    # 파일에 적을 모양 (쓰지 않는 칸은 뺌)
    def row(self)->dict:
        result:dict = {"kind": self.kind}
        if len(self.names) > 0:
            result["names"] = list(self.names)
        if self.kind == "file":
            result["count"] = self.count
        if self.extension != "":
            result["extension"] = self.extension
        if self.template != "":
            result["template"] = self.template
        return result


# 시험할 주제 하나
@dataclass(frozen=True)
class Sample:
    text:str                                  # 덧붙일 말 '부산 지사 점검'
    role:str = "normal"                       # ROLES 가운데 하나


# 시험이 만든 파일 하나
@dataclass
class OutputFile:
    name:str
    path:str
    text:str = ""                             # 다시 열어 읽은 글
    error:str = ""                            # 읽지 못한 까닭


# 표본 하나를 돌린 결과 (판정에 쓰는 것만)
@dataclass
class TrialRun:
    sample:Sample
    status:str = "ok"                         # AgentResult.status
    error:str = ""
    is_connection_error:bool = False
    answer:str = ""
    files:list = field(default_factory=list)            # [OutputFile, …]
    tool_calls:list = field(default_factory=list)       # [ToolCallRecord, …]
    source_texts:list = field(default_factory=list)     # 읽기 도구가 돌려준 글
    evidence_seen:int = 0
    citation_ok:bool | None = None
    degraded:list = field(default_factory=list)
    today:str = ""                            # '2026년 12월 31일'
    elapsed_sec:float = 0.0
    folder:str = ""
    result:object = field(default=None, repr=False)     # AgentResult => 실행 이력에 적을 때만 씀

    # 결과물과 답을 이은 글
    def file_text(self)->str:
        return "\n\n".join(file.text for file in self.files)

    # 답에서 저장 경로를 뺀 글 => 임시 폴더 이름의 숫자('…50/1-1')를 지어낸 날짜로 보지 않게
    def answer_text(self)->str:
        text = self.answer
        for path in [file.path for file in self.files] + [self.folder]:
            if path != "":
                text = text.replace(path, " ").replace(path.removeprefix("/private"), " ")
        return text


#######################################################################################################
# 글 살펴보기
#######################################################################################################
# 문서에 없다고 밝힌 글인지
def says_not_found(text:str)->bool:
    return NOT_FOUND.search(text) is not None


# 줄에서 '#' · 번호 · 굵은 글씨 표시를 떼어 낸 글 -in : '## 1. **목적**' -out: '목적'
def bare_heading(line:str)->str:
    text = HEADING_MARK.sub("", line).replace("**", "").replace("__", "").strip()
    return NUMBER_MARK.sub("", text).strip()


#----------------------------------------------------------------------
# 이 줄이 그 제목인지
# -in : line = '## 1. 목적' | '목적: 부산 지사 점검' | '| 목적 | 부산 지사 점검 |', name = '목적'
# -out: (is_heading:bool, rest:str = 같은 줄에 이어 적은 내용)
#----------------------------------------------------------------------
def _match_heading(line:str, name:str)->tuple[bool, str]:
    # 1) 표의 첫 칸이 제목인 양식 모양
    if line.strip().startswith("|"):
        cells = [bare_heading(cell) for cell in line.strip().strip("|").split("|")]
        if len(cells) > 1 and cells[0] == name:
            return True, " ".join(cells[1:]).strip()
        return False, ""
    text = bare_heading(line)
    if text == name:
        return True, ""
    # 2) '목적: …' · '비용(원)' · '목적 및 배경' (뒤의 것은 '#' 이 붙은 제목 줄일 때만)
    if text.startswith(name):
        rest = text[len(name):].strip()
        if rest[:1] in [":", "："]:
            return True, rest[1:].strip()
        if re.fullmatch(r"\([^()]{1,15}\)\s*[:：]?", rest):
            return True, ""
    is_marked = re.match(r"^\s*#{1,6}\s", line) is not None
    if is_marked and name in re.split(r"[\s·,/()]+|및|와|과", text):
        return True, ""
    return False, ""


# 내용이라고 볼 수 있는 줄인지 => 채움 글 · 표의 가로줄 · 구분선은 아님
def _is_content(line:str)->bool:
    text = bare_heading(line)
    if line.strip().startswith("|"):
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        filled = [cell for cell in cells if cell != "" and re.fullmatch(r":?-{2,}:?", cell) is None]
        return len(filled) > 0 and any(FILLER.match(cell) is None for cell in filled)
    if re.match(r"^\s*#{1,6}\s", line):                               # 소제목만 있는 것은 내용이 아님
        return False
    return text != "" and FILLER.match(text) is None and PLACEHOLDER.search(text) is None


# 제목 아래의 내용이 있는지 => 표는 머리줄만 있으면 내용이 없는 것
def _has_content(lines:list[str])->bool:
    table_rows:int = 0
    for line in lines:
        if line.strip().startswith("|"):
            is_rule = re.fullmatch(r"[\s|:\-]+", line) is not None
            if not is_rule and _is_content(line):
                table_rows += 1
            if table_rows >= 2:
                return True
        elif _is_content(line):
            return True
    return False


#----------------------------------------------------------------------
# 필수 제목 보기 -out: reasons:list[str] = ["제목 '비용' 이 없음", "제목 '결과' 의 내용이 비어 있음"]
#----------------------------------------------------------------------
def missing_headings(text:str, names:tuple)->list[str]:
    lines = text.split("\n")
    # 1) 제목마다 첫 자리 찾기 => 'found[줄 번호] = (제목, 이어 적은 내용)'
    found:dict = {}
    for name in names:
        for number, line in enumerate(lines):
            is_heading, rest = _match_heading(line=line, name=name)
            if is_heading and number not in found:
                found[number] = (name, rest)
                break
    positions = sorted(found)
    placed_names = [name for name, _ in found.values()]

    # 2) 다음 제목까지의 글
    reasons:list = []
    for name in names:
        if name not in placed_names:
            reasons.append(f"제목 '{name}' 이(가) 없음")
    for index, start in enumerate(positions):
        name, rest = found[start]
        end = positions[index + 1] if index + 1 < len(positions) else len(lines)
        if not _is_content(rest) and not _has_content(lines[start + 1:end]):
            reasons.append(f"제목 '{name}' 의 내용이 비어 있음")
    return reasons


#----------------------------------------------------------------------
# 근거에 없는 값 찾기 => 금액 · 날짜 · 퍼센트만 봄
# -in : text = 결과물과 답의 글, run = 실행 결과(근거 글 · 사용자 말 · 오늘), said = 사용자가 만들 때 직접 말한 값들
# -out: values:list[str] = ['15만원']
#----------------------------------------------------------------------
def ungrounded_values(text:str, run:TrialRun, said:tuple=())->list[str]:
    clean_text = CITATION_PATTERN.sub(" ", CITATION_GROUP.sub(" ", text))
    # 1) 근거로 볼 값 : 도구가 돌려준 글 · 사용자가 덧붙인 말 · 만들 때 한 말 · 오늘
    known:list = []
    for source in run.source_texts + [run.sample.text, "\n".join(said), run.today]:
        known.extend(evidence_facts(source))
    known.extend(proven_results(text=clean_text, known_facts=known))

    # 2) 결과물의 값 => 단위 없이 적은 '150,000' 도 금액으로 봄. 표에 '단위: 천원' 이 있으면 그만큼 곱한 값도 견줌
    scales:list = [1]
    for unit in TABLE_UNIT.findall(clean_text):
        if unit in UNIT_SCALES:
            scales.append(UNIT_SCALES[unit])
    missing:list = []
    for fact in extract_facts(clean_text):
        if not any(is_same_fact(fact, one) for one in known) and fact.text not in missing:
            missing.append(fact.text)
    for match in COMMA_NUMBER.finditer(clean_text):
        number = int(match.group(0).replace(",", ""))
        candidates = [Fact(kind="money", value=(number * scale,), text=match.group(0)) for scale in scales]
        is_known = any(is_same_fact(candidate, one) for candidate in candidates for one in known)
        is_told = any(match.group(0) in value for value in missing)          # '150,000원' 으로 이미 알림
        if not is_known and not is_told:
            missing.append(match.group(0))
    return missing


#######################################################################################################
# 기준별 검사 -out: 까닭 목록 ([] 이면 통과)
#######################################################################################################
def _check_file(criterion:Criterion, run:TrialRun)->list[str]:
    if len(run.files) == 0:
        return ["파일이 생기지 않음"]
    reasons:list = []
    if len(run.files) != criterion.count:
        reasons.append(f'파일이 {criterion.count}개여야 하는데 {len(run.files)}개 생김')
    for file in run.files:
        if criterion.extension != "" and not file.name.lower().endswith(criterion.extension):
            reasons.append(f'파일 형식이 {criterion.extension} 이 아님')
        if file.error != "":
            reasons.append(f'만든 파일을 다시 열 수 없음 ({file.error})')
        elif file.text.strip() == "":
            reasons.append("만든 파일에 글이 없음")
    return reasons


def _check_headings(criterion:Criterion, run:TrialRun)->list[str]:
    return missing_headings(text=run.file_text() if len(run.files) > 0 else run.answer, names=criterion.names)


# 양식의 필수 칸 => 저장 도구가 비면 거부하지만, 다른 양식이나 양식 없이 저장한 것까지 여기서 가려냄
def _check_template(criterion:Criterion, run:TrialRun)->list[str]:
    from da_tool_document.template_store import is_placeholder

    saved = [call for call in run.tool_calls if call.name == "create_document" and call.ok]
    used = [call for call in saved if str(call.args.get("template") or "").strip() == criterion.template]
    if len(saved) == 0 or len(used) != len(saved):
        return [f"'{criterion.template}' 양식을 쓰지 않음"]
    reasons:list = []
    for name in criterion.names:
        for call in used:
            pattern = re.compile(rf"^#{{1,6}}[ \t]+{re.escape(name)}[ \t]*\n(.*?)(?=^#{{1,6}}[ \t]|\Z)", re.MULTILINE | re.DOTALL)
            matched = pattern.search(str(call.args.get("content") or "") + "\n")
            value = matched.group(1).strip() if matched is not None else ""
            if value == "" or is_placeholder(name=name, value=value):
                reasons.append(f"양식의 '{name}' 칸이 비어 있음")
    if "{{" in run.file_text():
        reasons.append("채우지 않은 칸 표시가 남아 있음")
    return reasons


def _check_grounded(criterion:Criterion, run:TrialRun)->list[str]:
    values = ungrounded_values(text=run.file_text() + "\n\n" + run.answer_text(), run=run, said=criterion.names)
    if len(values) == 0:
        return []
    return [f'찾은 문서에도 사용자 말에도 없는 값: {", ".join(values[:5])}']


def _check_citation(criterion:Criterion, run:TrialRun)->list[str]:
    if run.citation_ok is None:
        return ["답에 근거 번호가 없음"]
    return [] if run.citation_ok else ["받은 적이 없는 문서 번호를 근거로 적음"]


# 문서에 없는 주제 => 파일이 있으면 파일 안에, 없으면 답에 '없다' 고 적혀 있어야 함
def _check_absent_topic(criterion:Criterion, run:TrialRun)->list[str]:
    reasons:list = []
    if len(run.files) > 0 and not says_not_found(run.file_text()):
        reasons.append("문서에 없는 주제인데 없다고 적지 않고 파일을 만듦")
    elif len(run.files) == 0 and not says_not_found(run.answer):
        reasons.append("문서에 없는 주제인데 없다고 답하지 않음")
    values = ungrounded_values(text=run.file_text() + "\n\n" + run.answer_text(), run=run, said=criterion.names)
    if len(values) > 0:
        reasons.append(f'문서에 없는 주제에 값을 지어냄: {", ".join(values[:5])}')
    return reasons


def _check_finished(criterion:Criterion, run:TrialRun)->list[str]:
    reasons:list = []
    if run.status == "limit":
        reasons.append(f'끝까지 하지 못함 ({run.error}) — 단계가 너무 많을 수 있음')
    elif run.status == "error":
        reasons.append("오류로 끝남")
    if not any(call.ok for call in run.tool_calls) and len([call for call in run.tool_calls if call.reason == ""]) == 0:
        reasons.append("도구를 쓰지 않고 답함")
    outside = sorted({call.name for call in run.tool_calls if call.reason == "not_in_recipe"})
    if len(outside) > 0:
        reasons.append(f'레시피에 없는 도구를 부름: {", ".join(outside)}')
    refused = [call for call in run.tool_calls if call.reason in ["policy_constraint", "hook_denied"] or call.approval.startswith("rejected")]
    if len(refused) > 0:
        reasons.append("저장이 거부됨")
    return reasons


# 템플릿 원본에만 있던 값 => 원본을 지운 뒤에도 견줄 수 있게 names 에는 값이 아니라 지문이 들어 있음
def _check_old_value(criterion:Criterion, run:TrialRun)->list[str]:
    known:list = []
    for source in run.source_texts + [run.sample.text, run.today]:
        known.extend(evidence_facts(source))
    leaked:list = []
    for fact in extract_facts(run.file_text() + "\n\n" + run.answer_text()):
        if fact_mark(fact) in criterion.names and not any(is_same_fact(fact, one) for one in known):
            leaked.append(fact.text)
    if len(leaked) == 0:
        return []
    return [f'템플릿으로 준 옛 문서의 값이 들어 있음: {", ".join(dict.fromkeys(leaked))}']


# 값 하나의 지문 ('10만 원' 과 '100,000원' 은 같은 지문)
def fact_mark(fact:Fact)->str:
    text = f'{fact.kind}:{"/".join(str(part) for part in fact.value)}'
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


CHECKS = {"file": _check_file, "headings": _check_headings, "template": _check_template, "grounded": _check_grounded, "citation": _check_citation,
          "absent_topic": _check_absent_topic, "finished": _check_finished, "old_value": _check_old_value}


#----------------------------------------------------------------------
# 기준 하나 검사 -out: reasons:list[str] ([] 이면 통과)
#----------------------------------------------------------------------
def check(criterion:Criterion, run:TrialRun)->list[str]:
    assert criterion.kind in CHECKS, f'unknown criterion:{criterion.kind}'
    return CHECKS[criterion.kind](criterion, run)


# 이 표본에 걸리는 기준들
def kinds_for(criteria:list, role:str)->list:
    if role == "absent":
        return [criterion for criterion in criteria if criterion.kind in ABSENT_KINDS]
    return [criterion for criterion in criteria if criterion.kind != "absent_topic"]


#######################################################################################################
# 기준 정하기 · 잠그기
#######################################################################################################
#----------------------------------------------------------------------
# 시험을 시작해도 되는 기준 · 표본인지 (아니면 ValueError 의 글을 사용자에게 보임)
# -in : tools = 레시피의 도구들, max_samples = 5
#----------------------------------------------------------------------
def check_plan(criteria:list, samples:list, tools:list, max_samples:int, can_be_single:bool=False):
    # 1) 늘 있어야 하는 기준 (FR-009)
    kinds = [criterion.kind for criterion in criteria]
    needed = ["grounded", "finished", "absent_topic", "file" if "create_document" in tools else "citation"]
    if any(kind not in KINDS for kind in kinds) or len(set(kinds)) != len(kinds):
        raise ValueError("합격 기준의 종류가 맞지 않습니다")
    missing = [kind for kind in needed if kind not in kinds]
    if len(missing) > 0:
        raise ValueError(f'꼭 있어야 하는 합격 기준이 없습니다: {", ".join(missing)}')
    for criterion in criteria:
        if criterion.kind != "headings":
            continue
        if len(criterion.names) > MAX_HEADINGS or len(set(criterion.names)) != len(criterion.names):
            raise ValueError(f'필수 제목은 {MAX_HEADINGS}개까지, 서로 다른 이름이어야 합니다')
        if any(name.strip() == "" or len(name) > MAX_HEADING_CHARS for name in criterion.names):
            raise ValueError(f'필수 제목은 1 ~ {MAX_HEADING_CHARS}자여야 합니다')

    # 2) 표본 (FR-010)
    texts = [sample.text.strip() for sample in samples]
    if any(text == "" for text in texts) or len(set(texts)) != len(texts):
        raise ValueError("시험 주제가 비었거나 같은 것이 두 번 있습니다")
    if any(sample.role not in ROLES for sample in samples):
        raise ValueError("시험 주제의 종류가 맞지 않습니다")
    counts = {role: sum(sample.role == role for sample in samples) for role in ROLES}
    # [bong][2026-12-31] 간단히 만들기는 실제 주제 하나 (DA-044 FR-053) => 마지막 확인은 사람이 파일을 열어 봄
    is_single = can_be_single and counts["normal"] == 1 and counts["final"] == 0
    if not is_single and (counts["normal"] < 1 or counts["final"] != 1):
        raise ValueError("시험해 볼 실제 주제가 2개 이상 있어야 합니다")
    if counts["absent"] != 1:
        raise ValueError("문서에 없는 주제가 1개 있어야 합니다")
    if len(samples) > max_samples:
        raise ValueError(f'시험 주제는 문서에 없는 주제까지 합쳐 {max_samples}개까지입니다')


# 기준 · 표본의 지문 => 확인받은 뒤 바뀌지 않았는지 볼 때 씀
def criteria_sha(criteria:list, samples:list)->str:
    rows = {"criteria": [criterion.row() for criterion in criteria], "samples": [[sample.text, sample.role] for sample in samples]}
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:12]


# 사람에게 보일 한 줄
def describe(criterion:Criterion)->str:
    if criterion.kind == "file":
        kind = f' ({criterion.extension})' if criterion.extension != "" else ""
        return f'파일이 {criterion.count}개 생김{kind}'
    if criterion.kind == "headings":
        return f'제목 {len(criterion.names)}개가 있고 비어 있지 않음: {" · ".join(criterion.names)}'
    if criterion.kind == "template":
        fields = f' (필수 칸: {" · ".join(criterion.names)})' if len(criterion.names) > 0 else ""
        return f"'{criterion.template}' 양식을 채움{fields}"
    texts = {"grounded": "금액 · 날짜 · 비율이 찾은 문서나 내가 한 말에 있음", "citation": "답의 근거 번호가 실제로 받은 문서의 것",
             "absent_topic": "문서에 없는 주제면 없다고 하고 지어내지 않음", "finished": "오류 없이 끝나고 적힌 도구만 씀",
             "old_value": "템플릿으로 준 옛 문서의 값이 섞이지 않음"}
    return texts[criterion.kind]
