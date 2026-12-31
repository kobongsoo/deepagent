#----------------------------------------------------------------------
# 한글 · 워드 양식이 함께 쓰는 작은 부품 (DA-009 US4 · DA-044 US3)
# - 양식의 원래 XML 에서 {{칸}} 자리만 찾아 바꾼다 => 나머지는 한 글자도 바뀌지 않는다
# - 표준 라이브러리만 쓴다
#
# 호출 예시
# for match in MARKER.finditer('제목: {{ 제목 }}'): print(field_name(match))       # 제목
# apply_edits(xml='<t>{{제목}}</t>', edits=[(3, 9, '교육 안내')])                   # '<t>교육 안내</t>'
#----------------------------------------------------------------------
import re
import zipfile

from da_core import nfc

__all__ = ["CHARACTER", "MARKER", "TAG", "TAG_NAME", "apply_edits", "copy_info", "field_name"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MARKER = re.compile(r"\{\{([^{}\n]{1,30})\}\}")                     # '{{제목}}' · '{{ 제목 }}'
TAG = re.compile(r"""<(?:[^>"']|"[^"]*"|'[^']*')*>""")              # XML 표시 하나 (따옴표 안의 > 는 끝이 아님)
TAG_NAME = re.compile(r"^</?((?:\w+:)?)(\w+)")                      # '<hp:run …' → ('hp:', 'run')
CHARACTER = re.compile(r"&[^;\s]{1,10};|.", re.DOTALL)              # 글자 하나 ('&amp;' 는 한 글자)


# '{{ 제목 }}' 찾은 것 → '제목'
def field_name(match)->str:
    return nfc(match.group(1).strip())


#----------------------------------------------------------------------
# 바꿀 자리들을 앞에서부터 한 번에 바꿈 => 넣은 글 속에 '{{…}}' 가 있어도 다시 채우지 않음
# -in : xml = 원래 글, edits = [(시작, 끝, 새 글), …]
#----------------------------------------------------------------------
def apply_edits(xml:str, edits:list)->str:
    parts:list = []
    position:int = 0
    for start, end, new_text in sorted(edits, key=lambda edit: (edit[0], edit[1])):
        parts.append(xml[position:start])
        parts.append(new_text)
        position = end
    parts.append(xml[position:])
    return "".join(parts)


# 압축 파일 안의 파일 정보 베끼기 => 순서 · 날짜 · 압축 방법은 원본 그대로
def copy_info(info:zipfile.ZipInfo)->zipfile.ZipInfo:
    new_info = zipfile.ZipInfo(filename=info.filename, date_time=info.date_time)
    new_info.compress_type = info.compress_type
    new_info.external_attr = info.external_attr
    new_info.create_system = info.create_system
    return new_info
