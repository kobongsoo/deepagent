#----------------------------------------------------------------------
# 파일 이름의 확장자로 변환기를 골라 Markdown 글 → 파일 내용 (DA-009)
# - create_document(내 PC 저장)와 mpower_save(문서중앙화 저장)가 함께 쓴다
#   => 같은 글이면 두 곳에 같은 파일이 저장된다 (워드는 만든 시각이 들어가 bytes 까지 같지는 않음)
# - .md · .txt 는 글 그대로(UTF-8), .docx 는 워드, .hwpx 는 한글, .xlsx 는 엑셀, .pptx 는 파워포인트
# - 커넥터에는 이 파일을 복사하지 않는다 => 커넥터의 워드 변환기(docx_writer)가 달라서 커넥터에 맞는 판을 따로 둔다 (MC-008)
#
# 호출 예시
# data = write_file(name="출장비.xlsx", text="| 항목 | 금액 |\n|---|---|\n| 교통비 | 59,800 |")
#----------------------------------------------------------------------
import os

from .hwpx_file import markdown_to_hwpx
from .office_parts import ContentError
from .xlsx_file import markdown_to_xlsx

__all__ = ["write_file", "WRITABLE_EXTENSIONS", "ContentError"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
WRITABLE_EXTENSIONS = [".md", ".txt", ".docx", ".hwpx", ".xlsx", ".pptx"]     # 만들 수 있는 형식 전부 ([bong][2026-12-31] .pptx 더함, DA-009 US6)


#----------------------------------------------------------------------
# 이름 · 글 → 저장할 파일 내용
# -in : name = '출장비.xlsx' (확장자로 형식을 고름), text = Markdown 글
# [bong][2026-12-31] -option : finder = 넣어도 되는 그림 찾기, design = 파워포인트 양식 (.pptx 만 씀, DA-009 US8 · US9)
# -out: data:bytes = 파일 내용
#       넣을 수 없는 글자면 ValueError, 만들 수 없는 형식처럼 사용자에게 보여도 되는 까닭이면 ContentError
#----------------------------------------------------------------------
def write_file(name:str, text:str, finder=None, design=None)->bytes:
    assert name, f'name is empty'
    extension = os.path.splitext(name)[1].lower()
    #-------------------------------------------------------------------
    if extension == ".docx":
        from .docx_file import markdown_to_docx      # python-docx 는 워드를 만들 때만 불러옴 (시작을 빠르게)
        return markdown_to_docx(text=text)
    #-------------------------------------------------------------------
    elif extension == ".hwpx":
        return markdown_to_hwpx(text=text)
    #-------------------------------------------------------------------
    elif extension == ".xlsx":
        return markdown_to_xlsx(text=text)
    #-------------------------------------------------------------------
    elif extension == ".pptx":
        from .pptx_file import markdown_to_pptx      # python-pptx 도 만들 때만 불러옴
        return markdown_to_pptx(text=text, finder=finder, design=design)
    #-------------------------------------------------------------------
    elif extension in [".md", ".txt"]:
        return text.encode("utf-8")
    raise ContentError(f'{" · ".join(WRITABLE_EXTENSIONS)} 파일만 만들 수 있습니다.')
