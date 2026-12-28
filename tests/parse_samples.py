#----------------------------------------------------------------------
# 파싱 보기 시험용 문서 만들기 (DA-032) — 표와 절이 든 hwpx · docx
#
# 호출 예시
# paths = write_samples(folder)      # {'hwpx': '…/규정.hwpx', 'docx': '…/규정.docx'}
#----------------------------------------------------------------------
import os

from da_tool_document.docx_file import markdown_to_docx
from da_tool_document.hwpx_file import markdown_to_hwpx

RULES = "# 출장 여비 규정\n\n## 제1장 총칙\n\n제1조 (목적) 이 규정은 출장 여비의 지급 기준을 정한다.\n\n## 제2장 여비\n\n제5조 (숙박비) 숙박비는 아래 표를 넘을 수 없다.\n\n" \
        "| 지역 | 하루 한도 |\n|---|---|\n| 서울 | 90,000원 |\n| 그 밖 | 70,000원 |\n\n## 제3장 정산\n\n" + "제9조 (정산) 출장에서 돌아온 날부터 7일 안에 정산한다. " * 40 + "\n"


def write_samples(folder)->dict[str, str]:
    paths:dict = {}
    for extension, make in [("hwpx", markdown_to_hwpx), ("docx", markdown_to_docx)]:
        paths[extension] = os.path.join(str(folder), f'규정.{extension}')
        with open(paths[extension], "wb") as f:
            f.write(make(text=RULES))
    return paths
