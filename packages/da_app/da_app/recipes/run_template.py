#----------------------------------------------------------------------
# 레시피를 쓸 때 붙이는 템플릿 (DA-044 US8) — 레시피 파일은 바꾸지 않고 이번 실행에만 적용
# - find_templates : 레시피 이름(어느 문서에나 쓰는 레시피면 사용자가 적은 말)과 맞는 등록 템플릿 · 색인된 문서 찾기 => 쓸지는 사용자에게 물음
# - with_template  : 고른 템플릿의 구성 · 양식을 레시피 사본에 씌우기
#
# 호출 예시
# rows = find_templates(config=config, recipe=recipe, documents=await store.list_documents(), groups=['all'])
# recipe = with_template(recipe=recipe, outline=outline)
#----------------------------------------------------------------------
import hashlib
import os
import re
from dataclasses import replace

from .maker.form_maker import FORM_SOURCES
from .maker.template import Outline, list_templates
from .maker.write import SKIP_BLANK_LINE, TOPIC_LINE, with_fixed_lines
from da_core.pathutil import nfc

from .store import Recipe, RecipeError, recipe_settings

__all__ = ["TEMPLATE_FILE_EXTENSIONS", "WRONG_FORMAT", "can_use_template", "check_template_file", "find_form", "find_templates", "is_alike", "is_form_file", "kind_from_name", "with_template"]

DESIGN_EXTENSION = ".pptx"                    # [bong][2026-12-31] 디자인으로 쓰는 양식 (DA-009 US9)
# [bong][2027-01-01] 템플릿으로 쓸 수 있는 파일은 이 셋뿐 (DA-010 FR-036, 사용자 결정) => 화면의 attach.js 에도 같은 값이 있음
TEMPLATE_FILE_EXTENSIONS = [".pptx", ".hwpx", ".docx"]
WRONG_FORMAT = "템플릿은 pptx · hwpx · docx 파일만 쓸 수 있습니다"
SUGGEST_EXTENSIONS = [".docx", ".hwpx"]       # 후보로 물어볼 문서 양식 (파워포인트는 DESIGN_EXTENSION 으로 따로 찾음)
OLD_EXTENSIONS = [".hwp", ".doc", ".pdf"]     # [bong][2027-01-01] 템플릿으로는 못 쓰는 문서 => 이름에서 확장자를 뗄 때와, 목록(index.md)에 이미 적힌 줄을 지킬 때만 씀
MAX_SUGGESTIONS = 3
MAX_DESIGNS = 6                               # [bong][2026-12-31] 물을 파워포인트 양식 수 (DA-009 US9)
MAX_FORM_FILES = 3000                         # 양식 폴더에서 살펴볼 파일 수의 상한
MAX_TEXT_CHARS = 2000                         # 적은 말은 이만큼만 견줌
MIN_ALIKE = 0.6                               # 두 글자씩 자른 조각이 이만큼 겹치면 같은 종류로 봄 (출장결과보고 ↔ 부산_출장보고서 0.67)
NAME_NOISE = re.compile(r"\([^)]*\)|\S*\d\S*|지난|최종본?|수정본?|복사본|사본|양식|서식|템플릿|초안|견본|샘플|레시피|작성|쓰기|만들기")   # 이름에서 문서 종류가 아닌 말
FORM_WORDS = re.compile(r"양식|서식|템플릿|견본")
GENERIC_WORDS = re.compile(r"보고서?|신청서?|요청서?|결과|업무|문서")       # 어느 문서에나 붙는 말 => 이것만 같으면 같은 종류가 아님
TYPE_WORDS = ["보고", "회의록", "신청", "요청", "계획", "기획", "제안", "품의", "공문", "계약", "견적", "검토", "일지", "안내", "명세"]       # 적은 말에 있으면 문서 이름에도 있어야 함
# 레시피에 붙어 있던 구성 · 양식 줄 => 이번 템플릿의 줄과 어긋나므로 뺌
# [bong][2026-12-31] 파워포인트로 만들어 달라는 말 ('ppt 보고 보고서 써줘' 처럼 자료로 말한 것은 아님, DA-009 US6)
SLIDE_NAMES = r"(?:파워\s*포인트|피피티|pptx?|발표\s*자료|슬라이드)(?:\s*(?:파일|문서|발표\s*자료|초안))*"
WANTS_SLIDES = re.compile(SLIDE_NAMES + r"(?:\s*로(?!부터)|\s*(?:를|을)?\s*(?:만들|작성|써|저장|정리|부탁|해\s*(?:줘|주세요)))", re.IGNORECASE)
SLIDE_WORDS = re.compile(SLIDE_NAMES, re.IGNORECASE)
OLD_LINES = re.compile(r"^\s*- (?:create_document 의 template 에 |문서에 없는 칸은 그 칸을 빼고|'[^']+' 은\(는\) 표로 적는다|파일은 \.\w+ 로 저장한다)")
# [bong][2026-12-31] 머리말에 fill-blanks: true 를 적은 레시피 => 양식의 빈칸을 남기지 않음 (US11)
FILL_BLANK_LINE = ("- 칸을 빼지 말고 모두 적는다. 목적 · 내용 · 결과 · 평가 · 개선 사항 · 비고처럼 글로 쓰는 칸은, 문서나 사용자 말에 없으면 주제에 맞는 일반적인 내용으로 2 ~ 4줄을 알아서 쓴다. "
                   "이름 · 번호 · 주소 · 장소 · 인원 · 금액 · 점수 · 날짜처럼 사실을 적는 칸은 지어내지 않고 [확인 필요] 라고 적는다.")
DESIGN_LINE = ("- 이번에는 사용자가 파워포인트 양식을 정했다. 위 단계에 다른 파일 형식이 적혀 있어도 .pptx 로 저장한다. 양식의 디자인은 저장할 때 프로그램이 입히므로 양식의 글을 찾거나 옮기지 않는다. "
               "맨 위에 '# 제목' 을 한 번 쓴다. 위 단계에 발표자료 글쓰기 규칙이 있으면 양식이 있어도 그대로 따르고, 없으면 '## 항목' 마다 결론 한 문장과 '- **핵심 낱말**: 설명 한 문장' 3 ~ 5개를 쓰고 견줄 내용은 표로 쓴다."
               " 본문은 표지를 빼고 6 ~ 9장으로 한다.")          # [bong][2027-01-01] '짧은 글머리' 라고 적어 두어 내용이 빈약해졌음 (DA-009 US13)
RUN_LINE = "- 이번에는 사용자가 템플릿을 정했다. 위 단계에 적힌 {shape} 쓰지 말고, 아래에 적힌 것만 따른다. 칸 이름과 뜻이 다른 값으로 채우지 않는다 (작성일 · 보고일 칸에 출장 날짜나 회의 날짜를 적지 않는다)."


# 이름 → 문서 종류 -in : name = '지난_출장결과보고_20250314.docx' -out: '출장결과보고' (남는 말이 없으면 '')
# -option : max_chars = 이 길이까지만 (문서 이름용)
def kind_from_name(name:str, max_chars:int=60)->str:
    stem = name
    if os.path.splitext(name)[1].lower() in SUGGEST_EXTENSIONS + OLD_EXTENSIONS:
        stem = os.path.splitext(name)[0]
    spaced = re.sub(r"[_\-·,\[\]]+", " ", stem)
    return " ".join(NAME_NOISE.sub(" ", spaced).split())[:max_chars]


# 두 글자 조각들 '출장보고서' → {'출장', '장보', '보고'} ('보고서' 와 '보고' 는 같은 말로 봄)
def _pieces(text:str)->set:
    joined = re.sub(r"\s", "", text)
    joined = re.sub(r"보고서$", "보고", joined)
    return {joined[index:index + 2] for index in range(len(joined) - 1)}


# '결과보고서' 처럼 어느 문서에나 붙는 말뿐인지
def _is_only_generic(text:str)->bool:
    return GENERIC_WORDS.sub("", re.sub(r"\s", "", text)) == ""


# 핵심어가 서로 다른지 ('출장 결과보고' 와 '교육 결과보고서' 는 출장 ≠ 교육). 한쪽에 핵심어가 없으면 다르다고 하지 않음
def _is_other_subject(kind:str, found:str)->bool:
    wanted_core = _pieces(GENERIC_WORDS.sub("", re.sub(r"\s", "", kind)))
    found_core = _pieces(GENERIC_WORDS.sub("", found))
    return len(wanted_core) > 0 and len(found_core) > 0 and len(wanted_core & found_core) == 0


#----------------------------------------------------------------------
# 같은 종류의 문서로 보이는지 => 문서 이름의 이어진 낱말 묶음마다 견줌 ('부산 출장보고서' 는 '출장보고서' 만 맞아도 됨)
# -in : kind = '출장결과보고', title = '부산_출장보고서.docx'
#----------------------------------------------------------------------
def is_alike(kind:str, title:str)->bool:
    wanted = _pieces(kind)
    words = kind_from_name(title).split()
    if _is_other_subject(kind=kind, found="".join(words)):
        return False
    for start in range(len(words)):
        for end in range(start + 1, len(words) + 1):
            run = "".join(words[start:end])
            if _is_only_generic(run) and not _is_only_generic("".join(words)):        # '교육 결과보고' 에서 '결과보고' 만 맞은 것은 뺌
                continue
            found = _pieces(run)
            shorter = min(len(wanted), len(found))
            if shorter >= 2 and len(wanted & found) / shorter >= MIN_ALIKE:       # 한 조각뿐이면 우연히 맞음 ('보고')
                return True
    return False


# 적은 말의 문서 종류가 이름에도 있는지 ('출장 보고서 써줘' 에 '출장신청서' 는 아님). 종류를 말하지 않았으면 모두 맞음
def _has_same_type(text:str, title:str)->bool:
    said = [word for word in TYPE_WORDS if word in text]
    return len(said) == 0 or any(word in title for word in said)


#----------------------------------------------------------------------
# [bong][2027-01-01] 템플릿으로 쓸 수 있는 형식인지 (DA-010 FR-036) => 아니면 RecipeError
# -in : name = '지난보고.pdf' (이름이나 경로)
#----------------------------------------------------------------------
def check_template_file(name:str):
    extension = os.path.splitext(name)[1].lower()
    if extension not in TEMPLATE_FILE_EXTENSIONS:
        raise RecipeError(WRONG_FORMAT)


# 템플릿을 붙일 수 있는 레시피인지 (새 문서를 저장하는 것만)
def can_use_template(recipe:Recipe)->bool:
    return "create_document" in recipe.allowed_tools and not recipe.is_web_form and not recipe.is_app_recipe


#----------------------------------------------------------------------
# [bong][2026-12-31] 양식 폴더([recipes].form_dirs)의 파일들 (US10) => 관리자 · 사용자가 설정에 적은 폴더라 권한은 따로 보지 않음
# - 바로가기(링크)는 폴더 밖을 가리킬 수 있어 뺌. 화면에는 경로 대신 id 만 보냄
# -out: {'file:3f2a…': '/…/문서템플릿/docx/거래명세서.docx', …}
#----------------------------------------------------------------------
# [bong][2026-12-31] -option : extensions = 찾을 형식 (default=None → 문서 양식 모두와 파워포인트, DA-009 US9)
def _form_files(config:dict, extensions:list | None=None)->dict[str, str]:
    wanted = SUGGEST_EXTENSIONS + [DESIGN_EXTENSION] if extensions is None else extensions
    files:dict = {}
    seen_count = 0
    for root in recipe_settings(config)["form_dirs"]:
        for folder, names, file_names in os.walk(root):
            names[:] = sorted(name for name in names if not name.startswith("."))
            for file_name in sorted(file_names):
                seen_count += 1
                if seen_count > MAX_FORM_FILES:
                    return files
                path = os.path.join(folder, file_name)
                is_hidden = file_name.startswith((".", "~$"))
                if is_hidden or os.path.splitext(file_name)[1].lower() not in wanted or os.path.islink(path):
                    continue
                files["file:" + hashlib.sha256(path.encode("utf-8")).hexdigest()[:16]] = path
    return files


# id → 경로 ('' 이면 없음)
def find_form(config:dict, template_id:str)->str:
    return _form_files(config).get(template_id, "")


#----------------------------------------------------------------------
# [bong][2027-01-01] 올린 파일이 양식 폴더에 있는 템플릿인지 (DA-010 FR-038)
# => 브라우저는 고른 파일이 어느 폴더에서 왔는지 알려 주지 않으므로 내용이 같은 파일이 있는지 봄 (크기가 같은 것만 읽음)
# -in : size = 올린 파일의 크기(바이트), sha256 = 올린 파일의 내용 지문
#----------------------------------------------------------------------
def is_form_file(config:dict, size:int, sha256:str)->bool:
    try:
        files = _form_files(config)
    except RecipeError:                                 # 양식 폴더 설정이 틀려도 파일은 자료로 붙일 수 있게
        return False
    for path in files.values():
        try:
            if os.path.getsize(path) != size:
                continue
            with open(path, "rb") as f:
                digest = hashlib.file_digest(f, "sha256").hexdigest()
        except OSError:                                 # 그사이 지웠거나 읽을 수 없는 파일
            continue
        if digest == sha256:
            return True
    return False


# 이름이 적은 말에 그대로 들어 있는지 ('거래명세서 템플릿에 …' ↔ 거래명세서.docx)
def _is_named(said:str, title:str)->bool:
    name = re.sub(r"\s", "", kind_from_name(title))
    return len(name) >= 3 and not _is_only_generic(name) and name in re.sub(r"[\s_]", "", said)


# 말한 형식이 먼저 ('한글로 써줘' 면 .hwpx). 말하지 않았으면 워드가 먼저
def _is_later_format(said:str, extension:str)->bool:
    wants_hangul = re.search(r"한글|hwp", said, re.IGNORECASE) is not None
    return extension != (".hwpx" if wants_hangul else ".docx")


#----------------------------------------------------------------------
# [bong][2026-12-31] 양식 폴더의 파워포인트 양식들 (DA-009 US9) => 디자인만 쓰므로 주제가 달라도 됨
# - 차례 : 이름을 그대로 말한 것(있으면 그것만) → 주제가 비슷한 것 → 이름에 '발표' · '양식' 이 있는 것
# - 늘 쓸 양식을 설정했으면 묻지 않음
#----------------------------------------------------------------------
def _find_designs(config:dict, text:str)->list[dict]:
    if config["tools"].get("create", {}).get("pptx_design", "") != "":
        return []
    kind = kind_from_name(SLIDE_WORDS.sub(" ", text), max_chars=MAX_TEXT_CHARS)
    rows:list = []
    for form_id, path in _form_files(config, extensions=[DESIGN_EXTENSION]).items():
        name = nfc(os.path.basename(path))
        stem = os.path.splitext(name)[0]
        is_said = re.sub(r"[\s_]", "", stem) in re.sub(r"[\s_]", "", text)
        is_near = not _is_only_generic(kind) and is_alike(kind=kind, title=stem)
        rows.append(((not is_said, not is_near, re.search(r"발표|양식|서식|템플릿", stem) is None, name), {"id": form_id, "name": name, "place": "양식 폴더", "keeps_form": True, "is_design": True}))
    rows.sort(key=lambda one: one[0])
    if len(rows) > 0 and not rows[0][0][0]:
        rows = [row for row in rows if not row[0][0]]
    return [row for _, row in rows][:MAX_DESIGNS]


#----------------------------------------------------------------------
# 레시피와 맞는 템플릿 후보 => 등록 템플릿 먼저, 그다음 이름에 '양식' 이 있는 문서, 나머지 문서
# -option : text = 사용자가 적은 말 '부산 지사 점검 출장보고서 써줘' (레시피 이름에 문서 종류가 없을 때 씀)
# -in : documents = 색인 목록 {doc_id: {'title', 'path', 'acl_groups', …}}, groups = 보기 범위
# -out: [{'id': 'mine:출장보고' | 'doc:d_…', 'name': …, 'place': '등록된 템플릿' | '양식 폴더' | '색인된 문서', 'keeps_form': 서식까지 쓰는지}, …] (3개까지)
#----------------------------------------------------------------------
def find_templates(config:dict, recipe:Recipe, documents:dict, groups:list, text:str="")->list[dict]:
    # [bong][2026-12-31] 양식은 그 양식의 형식(.docx · .hwpx)으로만 저장됨 => 파워포인트를 달라고 했으면 묻지 않음 (DA-009 US6)
    if WANTS_SLIDES.search(text) is not None:
        return _find_designs(config=config, text=text)
    kind, said = kind_from_name(recipe.name), ""
    if _is_only_generic(kind):                          # '문서초안작성' => 이름으로는 종류를 알 수 없음
        kind, said = kind_from_name(text, max_chars=MAX_TEXT_CHARS), text
        if _is_only_generic(kind):
            return []

    def is_match(title:str)->bool:
        return _has_same_type(text=said, title=title) and is_alike(kind=kind, title=title)

    rows:list = []
    for template in list_templates(config):
        if is_match(template["name"]):
            rows.append({"id": template["id"], "name": template["name"], "place": "등록된 템플릿", "keeps_form": template["kind"] == "form"})

    # [bong][2026-12-31] 양식 폴더 => 이름을 그대로 말한 양식이 있으면 비슷하기만 한 것은 묻지 않음 (US10)
    forms:list = []
    form_paths = set()
    for form_id, path in _form_files(config, extensions=SUGGEST_EXTENSIONS).items():
        name = nfc(os.path.basename(path))
        if is_match(name) or _is_named(said=said or kind, title=name):
            extension = os.path.splitext(name)[1].lower()
            forms.append((not _is_named(said=said or kind, title=name), _is_later_format(said=said, extension=extension), name,
                          {"id": form_id, "name": name, "place": "양식 폴더", "keeps_form": extension in FORM_SOURCES}))
            form_paths.add(nfc(path))
    forms.sort(key=lambda one: one[:3])
    if len(forms) > 0 and not forms[0][0]:
        forms = [form for form in forms if not form[0]]
    rows += [form[3] for form in forms]

    found:list = []
    for doc_id, document in documents.items():
        path = str(document.get("path") or "")
        extension = os.path.splitext(path)[1].lower()
        can_see = any(group in groups for group in document.get("acl_groups") or [])         # 볼 수 없는 문서는 있다는 것도 알리지 않음
        if not can_see or extension not in SUGGEST_EXTENSIONS or nfc(path) in form_paths:
            continue
        name = os.path.basename(path)
        if is_match(name) and os.path.isfile(path):
            is_form = FORM_WORDS.search(name) is not None
            keeps_form = extension in FORM_SOURCES
            row = {"id": f'doc:{doc_id}', "name": name, "place": "색인된 문서", "keeps_form": keeps_form}
            found.append(((not is_form, not keeps_form, -os.path.getmtime(path)), row))
    found.sort(key=lambda one: one[0])
    return (rows + [row for _, row in found])[:MAX_SUGGESTIONS]


#----------------------------------------------------------------------
# 이번 실행에만 쓸 레시피 사본 => 지문(sha)은 원래 레시피의 것 그대로 (어느 레시피로 돌렸는지 기록에 남게)
# -in : outline = 고른 템플릿의 구성 (form 이면 form_path 의 양식을 채움)
#----------------------------------------------------------------------
def with_template(recipe:Recipe, outline:Outline)->Recipe:
    if not can_use_template(recipe):
        raise RecipeError(f'{recipe.name} 은(는) 새 문서를 저장하는 레시피가 아니라 템플릿을 붙일 수 없습니다')
    if outline.kind == "design":                        # [bong][2026-12-31] 레시피의 항목은 그대로 두고 디자인만 (DA-009 US9)
        kept = [line for line in recipe.steps.split("\n") if not OLD_LINES.match(line)]
        lines = ["\n".join(kept).strip(), DESIGN_LINE] + ([FILL_BLANK_LINE] if recipe.fills_blanks else [])
        return replace(recipe, steps="\n".join(lines), is_made=True, strips_citations=True, is_form_missing=False,
                       template_name=outline.name or "고른 양식", form_path="", form_required=[], form_layout={},
                       design={"file": outline.form_path, "body": outline.layout.get("body", 0), "name": outline.name or "고른 양식"})
    is_form = outline.kind == "form"
    kept = [line for line in recipe.steps.split("\n") if not OLD_LINES.match(line)]
    old_steps = with_fixed_lines(steps="\n".join(kept), outline=None, extension="").strip()          # 옛 항목 줄도 여기서 빠짐
    # 이번 템플릿의 줄만 따로 만들어 붙임 => 레시피 글에 '양식' 이나 '.docx' 가 이미 있어도 빠지지 않게
    new_lines = with_fixed_lines(steps="", outline=outline, extension=outline.extension() if is_form else "").strip().split("\n")
    added = [line for line in new_lines if line not in old_steps]
    if recipe.fills_blanks:
        added = [FILL_BLANK_LINE if line == SKIP_BLANK_LINE else line for line in added]
    if TOPIC_LINE not in recipe.steps:                  # '못 찾으면 파일을 만들지 않음' 이 없던 레시피의 뜻은 바꾸지 않음
        old_steps = old_steps.replace(TOPIC_LINE, "").strip()
        added = [line for line in added if line != TOPIC_LINE]
    run_line = RUN_LINE.replace("{shape}", "항목 이름 · 순서 · 파일 형식은" if is_form else "항목 이름 · 순서는")
    return replace(recipe, steps="\n".join([old_steps, run_line] + added), is_made=True, strips_citations=True, is_form_missing=False, template_name=outline.name or "고른 템플릿",
                   form_path=outline.form_path if is_form else "", form_required=outline.required_names() if is_form else [],
                   form_layout=outline.layout if is_form else {})
