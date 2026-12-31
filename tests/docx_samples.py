#----------------------------------------------------------------------
# 시험용 워드 양식 만들기 (DA-044) — 회사 양식은 저장소에 담지 않으므로 워드가 저장하는 모양을 흉내 냄
# - 쪼개진 조각, 표 칸, 머리말 · 꼬리말, 글상자(두 벌로 저장됨), 그림
#
# 호출 예시
# data = report_form()      # bytes — 칸: 제목, 기간, 결과, 확인, 문서번호, 담당자
#----------------------------------------------------------------------
import io
import re
import zipfile

from docx import Document

TEXTBOX = ('<w:p><w:r><mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
           'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
           '<mc:Choice Requires="wps"><wps:txbx><w:txbxContent><w:p><w:r><w:t>확인: {{확인}}</w:t></w:r></w:p></w:txbxContent></wps:txbx></mc:Choice>'
           '<mc:Fallback><w:pict><w:txbxContent><w:p><w:r><w:t>확인: {{확인}}</w:t></w:r></w:p></w:txbxContent></w:pict></mc:Fallback>'
           '</mc:AlternateContent></w:r></w:p>')


# 압축 파일 안의 파일 하나를 고침 -in : change = 글 → 글 함수 (파일이 없으면 더함)
def edit_part(data, name, change):
    source = zipfile.ZipFile(io.BytesIO(data))
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        names = source.namelist()
        for item in names:
            content = source.read(item)
            if item == name:
                content = change(content.decode("utf-8")).encode("utf-8")
            archive.writestr(item, content)
        if name not in names:
            archive.writestr(name, change("").encode("utf-8"))
    return output.getvalue()


def to_bytes(document):
    output = io.BytesIO()
    document.save(output)
    return output.getvalue()


# 문단 글만으로 만든 양식 -in : lines = ['제목: {{제목}}']
def simple_form(lines):
    document = Document()
    for line in lines:
        document.add_paragraph(line)
    return to_bytes(document)


def report_form():
    document = Document()
    document.sections[0].header.paragraphs[0].text = "문서번호 {{문서번호}}"
    document.sections[0].footer.paragraphs[0].text = "담당 {{담당자}} · 대외 제공 금지"
    title = document.add_paragraph(style="Title")
    title.add_run("{{제").bold = True
    title.add_run("목}} 보고")                                  # 칸 이름이 두 조각에 걸침
    table = document.add_table(rows=2, cols=2, style="Table Grid")
    table.cell(0, 0).text, table.cell(0, 1).text = "기간", "{{ 기간 }}"
    table.cell(1, 0).text, table.cell(1, 1).text = "부서", "바꾸지 않는 글 & <표시>"
    document.add_heading("결과", level=1)
    paragraph = document.add_paragraph(style="List Bullet")
    paragraph.paragraph_format.page_break_before = True
    run = paragraph.add_run("{{결과}}")
    run.italic = True
    document.add_paragraph("끝.")
    return edit_part(to_bytes(document), "word/document.xml", lambda xml: re.sub(r"(?=<w:sectPr)", TEXTBOX, xml, count=1))
