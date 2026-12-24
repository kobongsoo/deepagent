#----------------------------------------------------------------------
# 시험용 한글 양식 만들기 (DA-009 US4) — 공문 · 보고서
# - 회사 · 기관의 실제 양식은 저장소에 담지 않으므로, 한글이 저장하는 모양을 흉내 내어 만든다
#   => 쪼개진 조각(run), 표 칸 안의 칸, 줄 위치 기억(linesegarray), 미리보기 글, 압축하지 않은 그림
#
# 호출 예시
# data = official_letter()        # bytes — 칸: 기관명, 수신, 제목, 본문, 붙임, 담당자
#----------------------------------------------------------------------
import io
import zipfile

from da_tool_document.hwpx_file import markdown_to_hwpx

LAYOUT = '<hp:linesegarray><hp:lineseg textpos="0" vertpos="0" vertsize="1000" textheight="1000" baseline="850" spacing="600" horzpos="0" horzsize="42520" flags="393216"/></hp:linesegarray>'
PICTURE = bytes(range(256)) * 4                       # 그림인 척하는 내용 (한 글자도 바뀌면 안 됨)


#----------------------------------------------------------------------
# Markdown 으로 만든 한글 파일을 한글이 저장한 모양으로 바꿈
# -in : text = Markdown, splits = [('{{제목}}', '{{제', '목}}'), …] — 조각을 나눌 자리
#----------------------------------------------------------------------
def make_template(text, splits=()):
    source = zipfile.ZipFile(io.BytesIO(markdown_to_hwpx(text=text)))
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for info in source.infolist():
            content = source.read(info)
            if info.filename == "Contents/section0.xml":
                xml = content.decode("utf-8")
                for whole, first, second in splits:   # 글자 모양이 다른 두 조각으로
                    assert xml.count(whole) == 1
                    xml = xml.replace(whole, f'{first}</hp:t></hp:run><hp:run charPrIDRef="1"><hp:t>{second}')
                xml = xml.replace("</hp:p>", LAYOUT + "</hp:p>")
                content = xml.encode("utf-8")
            archive.writestr(info, content)
        archive.writestr("BinData/image1.png", PICTURE, compress_type=zipfile.ZIP_STORED)
        archive.writestr("Preview/PrvText.txt", text, compress_type=zipfile.ZIP_DEFLATED)
    return output.getvalue()


def official_letter():
    return make_template("# {{기관명}}\n\n수신: {{수신}}\n\n제목: {{제목}}\n\n{{ 본문 }}\n\n붙임: {{붙임}}\n\n"
                         "| 담당자 | 결재 |\n|---|---|\n| {{담당자}} |  |\n\n끝 & <표시>. {{기관명}}", splits=[("{{제목}}", "{{제", "목}}")])


def trip_report():
    return make_template("# 출장 결과 보고서\n\n| 항목 | 내용 |\n|---|---|\n| 출장지 | {{출장지}} |\n| 기간 | {{기간}} |\n\n## 결과\n\n{{결과}}")
