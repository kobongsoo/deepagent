#----------------------------------------------------------------------
# 양식 미리보기 => 파워포인트 · 워드 · 한글 양식의 생김새를 화면에 그릴 거리로 바꿈 (DA-044 US13)
# - 파일은 읽기만 함. 워드 · 한글 · LibreOffice 를 띄우지 않고, 문서 글을 밖으로 보내지 않음
# - 그릴 수 있는 형식은 .pptx · .docx · .hwpx. 그 밖(.hwp · .doc · .pdf)은 글만 보임 (부르는 쪽이 정함)
#
# 호출 예시
# look = draw_form("/…/견적서.docx")       # {'pages': [{'width': 595.3, 'height': 841.9, 'label': '1쪽', 'nodes': […]}], 'is_cut': False}
#----------------------------------------------------------------------
import os
import re

from .look_docx import draw_docx
from .look_hwpx import draw_hwpx
from .look_parts import MAX_FILE_BYTES
from .office_parts import ContentError

__all__ = ["LOOK_EXTENSIONS", "draw_form"]

LOOK_EXTENSIONS = [".pptx", ".docx", ".hwpx"]
TABLE_MARK = re.compile(r"\{\{\s*표\s*\d+(?:-\d+)+\s*\}\}")              # 프로그램이 빈 표 칸에 붙인 표시 '{{표1-2-3}}'
ANY_MARK = re.compile(r"\{\{[^{}]*\}\}")


# 칸 표시를 빈 글로 => 빈 줄의 높이는 남김
def _hide_marks(nodes:list, marks:re.Pattern):
    for one in nodes:
        if "{{" in one.get("text", ""):
            one["text"] = marks.sub("", one["text"]) or "\u200b"
        _hide_marks(one.get("nodes", []), marks)


#----------------------------------------------------------------------
# 파워포인트의 어느 장을 무엇으로 쓰는지 => {1: '표지로 씀', 3: '본문으로 씀'} (양식으로 쓸 수 없는 파일이면 비어 있음)
# -option : body = 사용자가 고른 본문 장 (0 = 알아서)
#----------------------------------------------------------------------
def _uses(path:str, body:int)->dict:
    from .pptx_design import open_design
    try:
        design = open_design(path=path, body=body)
    except ContentError:
        return {}
    uses = {design.cover: "표지로 씀", design.closing: "마무리 장으로 씀", design.body: "본문으로 씀"}
    return {number: words for number, words in uses.items() if number > 0}


#----------------------------------------------------------------------
# 양식 파일 → 그릴 거리
# -in : path = '/…/회사양식.pptx'
# -option : body = 파워포인트에서 본문으로 고른 장 (default=0 → 알아서)
# -option : is_made = 올린 문서를 프로그램이 양식으로 바꾼 사본인지 => 붙인 칸 표시({{작성일}})를 모두 감춤
# -option : is_form = False 면 양식이 아니라 저장한 문서 => 장의 쓰임을 적지 않고 글을 감추지 않음 (DA-010 FR-026)
# -out: {'pages': […], 'is_cut': 길어서 앞부분만인지} (읽을 수 없으면 ContentError)
#----------------------------------------------------------------------
def draw_form(path:str, body:int=0, is_made:bool=False, is_form:bool=True)->dict:
    extension = os.path.splitext(path)[1].lower()
    assert extension in LOOK_EXTENSIONS, f'extension is wrong:{extension}'
    try:
        if os.path.getsize(path) > MAX_FILE_BYTES:
            raise ContentError(f"양식이 너무 큽니다 ({MAX_FILE_BYTES // 1024 // 1024}MB 까지)")
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise ContentError(f"양식 파일을 열 수 없습니다 ({e.strerror})") from None
    uses:dict = {}
    try:
        if extension == ".pptx":
            from .look_pptx import draw_pptx                # python-pptx 는 쓸 때만 불러옴
            from .pptx_design import _check_package
            _check_package(data)
            sheets, is_cut = draw_pptx(data)
            uses = _uses(path=path, body=body) if is_form else {}
        elif extension == ".docx":
            sheets, is_cut = draw_docx(data)
        else:
            sheets, is_cut = draw_hwpx(data)
    except ContentError:
        raise
    except Exception:                                       # 규격에 맞지 않는 파일은 여러 오류를 냄 => 미리보기만 못 보일 뿐 양식은 쓸 수 있음
        raise ContentError("이 파일의 모양을 그리지 못했습니다") from None
    unit = "장" if extension == ".pptx" else "쪽"
    for number, sheet in enumerate(sheets, 1):
        if is_form:
            _hide_marks(sheet.nodes, ANY_MARK if is_made else TABLE_MARK)
        sheet.label = f"{number}{unit}" + (f" · {uses[number]}" if number in uses else "")
    return {"pages": [sheet.as_dict() for sheet in sheets], "is_cut": is_cut}
