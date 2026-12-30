#----------------------------------------------------------------------
# 문서 등급 확인 도구 블록 — check_grade (DA-018)
# - 이미 있는 문서의 글을 등급 서버로 보내 예상 등급(C · S · O)을 받는다. 등급은 서버의 응답만 쓴다
# - 파일 찾기 · 읽기 폴더 · 권한 확인 · 글 뽑기는 ReadToolBlock 의 것을 그대로 물려받는다
# - 문서 글은 모델에 돌려주지 않는다 => 글을 보고 등급을 지어내거나, 문서 속 지시를 따르는 일이 없게
#
# 호출 예시 (모델이 부름)
# check_grade(target="d_e52964ba5c6b5928")  ·  check_grade(target="동호회안내.doc")
#----------------------------------------------------------------------
import asyncio
import os

from langchain_core.tools import tool      # pip install langchain-core

from da_core import BlockContext, BlockInfo, Evidence, GradeNote, ToolSpec, current_scope, make_file_id, nfc

from .read_block import MAX_CANDIDATES, ReadToolBlock, file_hash

__all__ = ["GradeToolBlock"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
TOOL_NAME = "check_grade"
WHOLE_TEXT_CHARS = 10_000_000       # 색인한 문서를 자르지 않고 받으려는 큰 값 (얼마나 볼지는 검사기가 정함)
GRADE_NAMES = {"C": "기밀", "S": "민감", "O": "공개"}
# 등급을 얻지 못했을 때 늘 붙이는 말 => 폴더 이름('공개')만 보고 등급을 답한 일이 있었음
NO_GUESS = "폴더 이름 · 파일 이름 · 문서 내용으로 등급을 짐작하지 말고, 등급을 확인하지 못했다고 답하세요."


# 등급을 얻지 못했을 때의 도구 결과 ('오류' 로 시작 => 실행 기록에 실패로 남음)
def _failure(reason:str)->str:
    return f'오류: 등급을 확인하지 못했습니다. {reason} {NO_GUESS}'


#----------------------------------------------------------------------
# 등급 결과 → 모델이 읽을 글
# -in : note = GradeNote (등급이 있는 것), doc_id = 'd_…' | 'f_…', title = 문서 이름
# -option : is_text_partial = True 면 스캔 문서라 글을 일부만 뽑은 것
#----------------------------------------------------------------------
def _format_grade(note:GradeNote, doc_id:str, title:str, is_text_partial:bool=False)->str:
    lines = [f'[{doc_id}] {title}',
             f'예상 등급: {note.grade} ({GRADE_NAMES[note.grade]}) · 확률 {note.confidence:.2f}']
    if note.is_partial():
        lines.append(f'검사한 글: 전체 {note.total_chars:,}자 중 앞 {note.checked_chars:,}자만. '
                     f'나머지에 더 높은 등급의 내용이 있을 수 있다고 답에 꼭 적으세요.')
    else:
        lines.append(f'검사한 글: {note.total_chars:,}자 모두')
    if is_text_partial:
        lines.append("스캔 문서라 글을 일부만 읽었습니다. 답에 일부만 확인했다고 적으세요.")
    if len(note.keywords) > 0:
        lines.append(f'판정에 쓰인 낱말: {" · ".join(note.keywords)}')
    lines.append(f'(등급 서버가 글만 보고 낸 예상입니다. 답에 "예상 등급" 이라고 쓰고, 회사가 정한 공식 등급은 아니라고 알리세요. '
                 f'출처 [{doc_id}] 를 적으세요)')
    return "\n".join(lines)


# 내용이 똑같은 사본은 하나만 남김 => 어느 것을 골라도 등급이 같으므로 묻지 않아도 됨
# => 너무 많으면(MAX_CANDIDATES 초과) 파일을 모두 읽지 않고 그대로 둠. 읽을 수 없는 파일은 남겨서 사용자가 보게 함
def _drop_copies(paths:list[str])->list[str]:
    if len(paths) > MAX_CANDIDATES:
        return paths
    kept:list = []
    seen_hashes:set = set()
    for path in paths:
        try:
            content_hash = file_hash(path)
        except OSError:
            content_hash = path
        if content_hash not in seen_hashes:
            seen_hashes.add(content_hash)
            kept.append(path)
    return kept


# 이름이 비슷한 파일들 => 스스로 고르지 않고 사용자에게 물음
def _format_choices(paths:list[str])->str:
    lines = ["어느 파일인지 하나로 정할 수 없습니다. 스스로 고르지 말고, 아래 목록을 보여 주며 사용자에게 어느 것인지 물어보세요."]
    for number, path in enumerate(paths[:MAX_CANDIDATES], start=1):
        lines.append(f'{number}. {path}')
    if len(paths) > MAX_CANDIDATES:
        lines.append(f'(이 밖에 {len(paths) - MAX_CANDIDATES}개 더 있음)')
    return "\n".join(lines)


#######################################################################################################
# 블록
#######################################################################################################
class GradeToolBlock(ReadToolBlock):

    def info(self)->BlockInfo:
        return BlockInfo(name="grade", description="문서 보안 등급 확인", ports=["doc_parser", "doc_search", "grade_checker"], optional_ports=["file_scanner"],
                         tools=[ToolSpec(name=TOOL_NAME, for_subagents=False)])

    # 도구 설명만으로는 검색에 문서가 없을 때 부르지 않고 "찾지 못했다" 로 끝낸 일이 10번 중 2번 있었음 (DA-018 측정)
    def prompt_rules(self)->str:
        return ("- 문서의 보안 등급을 물으면 먼저 search_docs 로 그 문서를 찾고, 나온 문서 번호(d_…)로 check_grade 를 불러 확인한 것만 답한다. "
                "그 문서가 검색에 없으면 끝내지 말고, 사용자가 말한 문서 이름을 check_grade 에 그대로 넣는다.")

    def build_tools(self, context:BlockContext)->list:
        # 1) 설정 (읽기 폴더 · 권한 그룹은 read_document 와 같은 것)
        self._setup(context)
        self.grade_checker = context.ports["grade_checker"]

        # 2) 도구 — docstring 은 모델이 읽는 설명
        @tool
        async def check_grade(target:str)->str:
            """이미 있는 문서 하나의 보안 등급(기밀 C · 민감 S · 공개 O)을 등급 서버로 확인한다. 문서의 보안 등급 · 기밀 여부를 물으면 반드시 이 도구로 확인하고, 폴더 이름이나 내용으로 짐작하지 않는다.

            Args:
                target: search_docs 결과의 [ ] 안 값(d_…). 검색에 그 문서가 안 나오면 사용자가 말한 문서 이름이나 경로를 그대로 넣어 부른다
            """
            return await self._check(target=target)

        return [check_grade]

    #------------------------------------------------------------------
    # 사용자가 말한 이름 → 열 파일. 회사 파일은 '16.주차운영안내_22.01.25.doc' 처럼 번호 · 날짜가 붙은 것이 많음
    # -out: (path_text, choices) : 번호 · 날짜만 다른 파일이 하나면 그 경로, 내용이 다른 것이 여럿이거나 비슷한 것만 있으면 choices 에 목록
    #------------------------------------------------------------------
    def _resolve_name(self, target:str)->tuple[str, list[str]]:
        located = self.finder.locate(target)
        if located.path != "":                                  # 파일 하나로 정해짐
            return target, []
        same_paths = located.candidates                         # 이름이 꼭 같은 파일 여럿
        similar_paths:list = []
        if len(same_paths) == 0:
            same_paths, similar_paths = self.finder.find_similar(target)
        same_paths = _drop_copies(same_paths)
        if len(same_paths) == 1:
            return same_paths[0], []
        return target, same_paths if len(same_paths) > 0 else _drop_copies(similar_paths)

    #------------------------------------------------------------------
    # 글 얻기 → 등급 서버 → 결과 글
    # -in : target = 'd_0123456789abcdef' | '여비규정.docx' | '/…/여비규정.docx'
    #------------------------------------------------------------------
    async def _check(self, target:str)->str:
        clean_target = target.strip().strip("[]")
        if clean_target == "":
            return _failure("target 이 비어 있습니다.")
        if clean_target.startswith("f_"):                       # 다른 도구가 준 번호라 어느 파일인지 모름
            return "오류: f_ 로 시작하는 번호 대신 파일 이름이나 경로로 다시 부르세요."

        # 1) 문서 전체 글 (권한 확인을 거친 것만)
        is_text_partial = False
        if clean_target.startswith("d_"):
            document = await self.doc_search.get_document(doc_id=clean_target, groups=self.groups, max_chars=WHOLE_TEXT_CHARS)
            if document.state != "ok":
                return _failure(f'({document.error})')
            doc_id, title, text, place = document.doc_id, document.title, document.text, ""
        else:
            path_text, choices = await asyncio.to_thread(self._resolve_name, target)
            if len(choices) > 0:
                return f'{_format_choices(choices)}\n{NO_GUESS}'
            opened = await self._open(path_text=path_text, offset=0)
            if isinstance(opened, str):                         # 못 연 까닭이나 같은 이름의 파일 목록
                return f'{opened}\n{NO_GUESS}'
            located, file_text, _ = opened
            doc_id = make_file_id(located.canonical)
            title = nfc(os.path.splitext(os.path.basename(located.path))[0])
            text, place = file_text.text, f'파일에서 바로 읽음: {located.canonical}'
            is_text_partial = any("OCR" in warning for warning in file_text.warnings)

        # 2) 판정 => 서버가 등급을 주지 않으면 여기서 끝
        scope = current_scope()
        note = await self.grade_checker.check(text=text, client_ref=f'deepagent:{scope.run_id}')
        if note.grade not in GRADE_NAMES:
            return _failure(f'({note.reason})')

        # 3) 근거 장부 · 실행 기록에 남기고 결과 글로
        scope.add_evidence(Evidence(doc_id=doc_id, title=title, section_path=place))
        scope.note_grade(name=TOOL_NAME, args={"target": target}, grade=note)
        return _format_grade(note=note, doc_id=doc_id, title=title, is_text_partial=is_text_partial)
