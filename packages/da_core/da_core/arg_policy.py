#----------------------------------------------------------------------
# 저장 도구의 인자 제약 (DA-034) — 관리자 정책(policy.toml)의 [approval.<도구>] 절
# - 제약을 어긴 저장은 승인을 묻기 전에 거부한다 (승인 카드도, 문서중앙화 확인 화면도 뜨지 않음)
# - 판정은 '도구가 실제로 저장할 이름' 으로 한다 => 확장자를 빼면 도구가 붙이는 값까지 붙인 뒤에 견줌
# - 사용자 설정(config.toml)으로는 걸거나 풀 수 없다. 읽는 곳은 da_app/policy.py
#
# 호출 예시
# constraints = parse_constraints({'create_document': {'extensions': ['.hwpx'], 'max_chars': 20000}})
# verdict = check_constraint(constraint=constraints['create_document'], args={'file_name': '회의록.exe', 'content': '…'})
# print(verdict.violations, verdict.message)      # ['extensions'] 저장 확장자는 .hwpx 만 허용
#----------------------------------------------------------------------
import os
import re
from dataclasses import dataclass, field

from .pathutil import nfc

__all__ = ["ArgConstraint", "ConstraintVerdict", "CONSTRAINED_TOOLS", "VIOLATION_NAMES", "POLICY_LINE_START", "parse_constraints",
           "check_constraint", "constraint_text", "is_policy_line"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
# 제약을 걸 수 있는 도구 → 쓸 수 있는 키 (표를 저장하는 save_extracted 는 글을 받지 않아 글자 수가 없음)
CONSTRAINED_TOOLS = {"create_document": ["mode", "extensions", "max_chars"],
                     "mpower_save": ["mode", "extensions", "max_chars", "folder_prefix"],
                     "save_extracted": ["mode", "extensions"]}
VIOLATION_NAMES = {"extensions": "확장자", "max_chars": "글자 수", "folder_prefix": "폴더"}      # 어긴 제약 → 화면 글
POLICY_LINE_START = "[정책] "
EXTENSION = re.compile(r"\.[a-z0-9]{1,5}")
TEMPLATE_EXTENSION = ".hwpx"                            # 양식마다의 형식을 넘겨받지 못했을 때 (예전 부르는 쪽)
DEFAULT_FOLDER = "내 폴더"                               # mpower_save 의 folder 를 빼면 쓰는 값
# mpower_save 가 저장하기 전에 빼는 근거 번호 (da_tool_mpower/save_block.py 의 것과 같은지 시험이 확인)
SOURCE_NUMBER = re.compile(r"[ \t]*\[m_[0-9a-f]{16}\]")


# 도구 하나의 제약
@dataclass
class ArgConstraint:
    tool:str
    mode:str = "always"                                 # 지금은 'always' 만 (늘 승인을 물음)
    extensions:list[str] | None = None                  # ['.hwpx', '.docx']
    max_chars:int | None = None                         # 20000
    folder_prefix:list[str] | None = None               # ['내 폴더/보고서'] (mpower_save 만)
    # [bong][2026-12-31] 양식 이름 → 형식 {'공문': '.hwpx', '보고서': '.docx'} (에이전트를 만들 때 채움, DA-044)
    template_extensions:dict[str, str] | None = None
    default_extension:str = ""                          # 이름에 확장자가 없을 때 도구가 붙이는 값 (에이전트를 만들 때 채움)


# 판정
@dataclass
class ConstraintVerdict:
    is_allowed:bool = True
    violations:list[str] = field(default_factory=list)  # ['extensions', 'max_chars']
    message:str = ""                                    # 사람에게 보일 까닭 (문서 글은 넣지 않음)


#######################################################################################################
# 정책 읽기
#######################################################################################################
#----------------------------------------------------------------------
# [approval] 절 → 도구마다의 제약
# -in : section = {'create_document': {'extensions': ['.hwpx'], 'max_chars': 20000}}
# -out: {'create_document': ArgConstraint} (틀린 곳이 있으면 ValueError => 잠근 줄 아는데 안 잠기는 일을 막음)
#----------------------------------------------------------------------
def parse_constraints(section:dict)->dict[str, ArgConstraint]:
    constraints:dict = {}
    for tool, values in section.items():
        place = f'[approval.{tool}]'
        if tool not in CONSTRAINED_TOOLS:
            raise ValueError(f'[approval] 에 제약을 걸 수 없는 도구 이름 {tool!r} (쓸 수 있는 것: {", ".join(CONSTRAINED_TOOLS)})')
        if not isinstance(values, dict):
            raise ValueError(f'{place} 는 절이어야 함')
        if len(values) == 0:
            raise ValueError(f'{place} 에 제약이 하나도 없음')
        for key in values:
            if key not in CONSTRAINED_TOOLS[tool]:
                raise ValueError(f'{place} 에 모르는 키 {key!r} (쓸 수 있는 것: {", ".join(CONSTRAINED_TOOLS[tool])})')
        if values.get("mode", "always") != "always":
            raise ValueError(f'{place}.mode 는 아직 "always" 만 됨 (지금 값: {values["mode"]!r})')

        constraint = ArgConstraint(tool=tool)
        if "extensions" in values:
            constraint.extensions = _read_extensions(place=place, value=values["extensions"])
        if "max_chars" in values:
            max_chars = values["max_chars"]
            if type(max_chars) is not int or max_chars < 1:         # true · 1.5 는 받지 않음
                raise ValueError(f'{place}.max_chars 는 1 이상의 정수여야 함 (지금 값: {max_chars!r})')
            constraint.max_chars = max_chars
        if "folder_prefix" in values:
            constraint.folder_prefix = _read_prefixes(place=place, value=values["folder_prefix"])
        constraints[tool] = constraint
    return constraints


def _is_text_list(value)->bool:
    return isinstance(value, list) and len(value) > 0 and all(isinstance(item, str) for item in value)


def _read_extensions(place:str, value)->list[str]:
    if not _is_text_list(value):
        raise ValueError(f'{place}.extensions 는 빈 목록이 아닌 글 목록이어야 함 (예: [".hwpx", ".docx"])')
    extensions:list = []
    for item in value:
        extension = item.strip().lower()
        if EXTENSION.fullmatch(extension) is None:
            raise ValueError(f'{place}.extensions 는 점으로 시작하는 확장자여야 함 (지금 값: {item!r})')
        extensions.append(extension)
    return extensions


def _read_prefixes(place:str, value)->list[str]:
    if not _is_text_list(value):
        raise ValueError(f'{place}.folder_prefix 는 빈 목록이 아닌 글 목록이어야 함 (예: ["내 폴더/보고서"])')
    prefixes:list = []
    for item in value:
        pieces = _folder_pieces(item)
        if pieces is None:
            raise ValueError(f"{place}.folder_prefix 는 '..' · 빈 이름 · 앞뒤 빈칸이 없는 폴더여야 함 (지금 값: {item!r})")
        prefixes.append("/".join(pieces))
    return prefixes


#######################################################################################################
# 판정
#######################################################################################################
#----------------------------------------------------------------------
# 폴더 글 → 조각 (믿을 수 없는 모양이면 None)
# -in : folder = '내 폴더/보고서/2027' → -out: ['내 폴더', '보고서', '2027']
# => '..' 로 위로 올라가거나, 빈 조각 · 앞뒤 빈칸 · 역슬래시 · 제어 글자로 비교를 피하는 글은 받지 않음
#----------------------------------------------------------------------
def _folder_pieces(folder:str)->list[str] | None:
    pieces = nfc(folder).split("/")
    for piece in pieces:
        is_empty_or_padded = piece == "" or piece != piece.strip()
        has_bad_character = "\\" in piece or not piece.isprintable()
        if is_empty_or_padded or has_bad_character or piece in [".", ".."]:
            return None
    return pieces


#----------------------------------------------------------------------
# 도구가 실제로 저장할 파일의 확장자 (소문자)
# => create_document · save_extracted : 확장자로 보이는 것(영문 · 숫자 1~5자)이 없으면 기본값을 붙임 (clean_file_name 과 같은 규칙)
# => mpower_save : 점 뒤에 아무것도 없을 때만 기본값을 붙임
#----------------------------------------------------------------------
def saved_extension(constraint:ArgConstraint, args:dict)->str:
    name = nfc(str(args.get("file_name") or "").strip())
    extension = os.path.splitext(name)[1].lower()
    if constraint.tool == "mpower_save":
        return constraint.default_extension if extension == "" else extension
    if EXTENSION.fullmatch(extension) is not None:
        return extension
    template = nfc(str(args.get("template") or "").strip())
    if constraint.tool == "create_document" and template != "":
        if constraint.template_extensions is None:
            return TEMPLATE_EXTENSION
        return constraint.template_extensions.get(template, "")         # 모르는 양식이면 '' => 확장자 제약이 있으면 거부됨
    return constraint.default_extension


# 저장할 글의 글자 수 (문서중앙화 저장은 근거 번호를 뺀 뒤)
def _content_chars(tool:str, args:dict)->int:
    text = str(args.get("content") or "")
    if tool == "mpower_save":
        text = SOURCE_NUMBER.sub("", text.replace("\r\n", "\n"))
    return len(text.strip())


def _is_under(folder:str, prefixes:list[str])->bool:
    pieces = _folder_pieces(folder)
    if pieces is None:
        return False
    for prefix in prefixes:
        prefix_pieces = prefix.split("/")
        if pieces[:len(prefix_pieces)] == prefix_pieces:        # 조각마다 비교 => '보고서2' 가 '보고서' 로 통하지 않음
            return True
    return False


#----------------------------------------------------------------------
# 이 호출이 제약을 지키는지 (모델 호출 없음)
# -in : constraint = ArgConstraint | None (제약이 없는 도구면 None → 허용), args = 도구 인자
# -out: ConstraintVerdict
#----------------------------------------------------------------------
def check_constraint(constraint:ArgConstraint | None, args:dict)->ConstraintVerdict:
    verdict = ConstraintVerdict()
    if constraint is None:
        return verdict
    reasons:list = []
    if constraint.extensions is not None and saved_extension(constraint=constraint, args=args) not in constraint.extensions:
        verdict.violations.append("extensions")
        reasons.append(f'저장 확장자는 {" · ".join(constraint.extensions)} 만 허용')
    if constraint.max_chars is not None:
        chars = _content_chars(tool=constraint.tool, args=args)
        if chars > constraint.max_chars:
            verdict.violations.append("max_chars")
            reasons.append(f'저장할 글은 {constraint.max_chars:,}자까지 (지금 {chars:,}자)')
    if constraint.folder_prefix is not None:
        folder = args.get("folder", DEFAULT_FOLDER)
        if not _is_under(folder=str(folder), prefixes=constraint.folder_prefix):
            verdict.violations.append("folder_prefix")
            places = " · ".join(f"'{prefix}'" for prefix in constraint.folder_prefix)
            reasons.append(f'문서중앙화 저장 폴더는 {places} 아래만')
    verdict.is_allowed = len(verdict.violations) == 0
    verdict.message = ", ".join(reasons)
    return verdict


#######################################################################################################
# 보이기
#######################################################################################################
# 제약 요약 -out: '확장자 .hwpx · .docx, 20,000자까지, 폴더 내 폴더/보고서 아래'
def constraint_text(constraint:ArgConstraint)->str:
    parts:list = []
    if constraint.extensions is not None:
        parts.append(f'확장자 {" · ".join(constraint.extensions)}')
    if constraint.max_chars is not None:
        parts.append(f'{constraint.max_chars:,}자까지')
    if constraint.folder_prefix is not None:
        parts.append(f'폴더 {" · ".join(constraint.folder_prefix)} 아래')
    return ", ".join(parts) if len(parts) > 0 else "늘 승인을 물음"


# 진행 알림 가운데 정책 거부 줄인지 => 승인 카드 없이 거부되므로 --quiet 나 웹의 접힌 목록에 묻히지 않게
def is_policy_line(text:str)->bool:
    return text.strip().startswith(POLICY_LINE_START)
