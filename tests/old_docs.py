#----------------------------------------------------------------------
# 시험용 '지난 문서' 20개 만들기 (DA-044 US4 · SC-011) — 지어낸 한글 10개 · 워드 10개 (칸 표시 없음)
# - 문서마다 : 항목 제목, 옛 본문(여러 문단 · 목록 · 쪼개진 조각), '이름: 값' 줄, '이름 | 값' 표, 끝의 날짜 · 서명란
#
# 호출 예시
# for doc in old_docs(): doc.data, doc.extension, doc.names, doc.old_texts, doc.kept_texts
#----------------------------------------------------------------------
import io
from dataclasses import dataclass, field

from docx import Document
from docx.shared import Pt, RGBColor

from hwpx_samples import make_template

# (문서 이름, 이름표 줄, 이름 | 값 표, 항목 → 옛 본문, 끝줄, 서명란)
SPECS = [
    ("출장 결과보고", [("작성자", "김가람")], [], {"출장 목적": ["대구 지사 전산실 점검"], "출장 결과": ["전원 장치 2대를 바꿨다.", "배선을 새로 정리했다."], "쓴 비용": ["교통비 87,000원"]}, "2025년 3월 14일", "보고자: 김가람 (인)"),
    ("회의록", [("일시", "2025년 4월 2일 14시"), ("장소", "본관 3층 회의실")], [], {"안건": ["봄 행사 준비"], "논의 내용": ["장소는 강당으로 한다.", "예산은 250만원 안에서 쓴다.", "초대장은 새로 만든다."], "결정 사항": ["4월 25일에 연다."]}, "", ""),
    ("구매 요청서", [], [("요청 부서", "시설관리팀"), ("요청일", "2025년 5월 9일")], {"구매 사유": ["낡은 복사기 교체"], "예상 금액": ["3,400,000원"]}, "2025년 5월 9일", "신청인: 박나래 (서명)"),
    ("업무 인수인계서", [("인계자", "이도윤"), ("인수자", "최서아")], [], {"맡은 업무": ["자료실 운영", "도서 구입 처리"], "진행 중인 일": ["서가 재배치가 60% 끝났다."], "주의할 점": ["열쇠는 총무팀에 맡긴다."]}, "2025년 6월 30일", ""),
    ("교육 결과보고", [], [("교육명", "정보보호 기초"), ("기간", "2025년 7월 1일 ~ 7월 3일")], {"배운 내용": ["비밀번호 관리 방법을 배웠다.", "악성 메일을 가려내는 연습을 했다."], "느낀 점": ["실습 시간이 짧아 아쉬웠다."], "활용 계획": ["8월에 팀 교육을 연다."]}, "", "작성자: 정하늘 (서명)"),
    ("시설 점검 보고", [("점검일", "2025년 8월 12일")], [], {"점검 대상": ["지하 주차장 소방 설비"], "점검 결과": ["감지기 48개 중 3개가 울리지 않았다."], "조치 계획": ["9월 5일까지 바꾼다."]}, "끝.", ""),
    ("행사 계획서", [], [("행사명", "가을 체육대회"), ("담당", "오지후 과장")], {"목적": ["직원 화합"], "일정": ["2025년 10월 18일 하루"], "예산": ["총 5,200,000원", "식비가 절반이다."]}, "", ""),
    ("사고 보고서", [("보고자", "한유진")], [], {"사고 내용": ["창고 선반이 무너졌다."], "원인": ["무게 제한 300kg을 넘겼다."], "재발 방지": ["선반마다 무게 표시를 붙인다."]}, "2025년 11월 21일", "확인: 강민재 (직인)"),
    ("주간 업무보고", [], [("부서", "민원지원팀"), ("기간", "2025년 11월 3일 ~ 11월 7일")], {"한 일": ["문의 132건에 답했다.", "안내문을 고쳤다."], "다음 주 할 일": ["답변 모음을 만든다."]}, "", ""),
    ("제안서", [("제안 부서", "디자인실")], [], {"현재 문제": ["안내판 글씨가 작아 잘 보이지 않는다."], "제안 내용": ["글씨를 1.5배로 키운다.", "바탕색을 노랑으로 바꾼다."], "기대 효과": ["길을 묻는 사람이 30% 줄어든다."]}, "이상", ""),
]


@dataclass
class OldDoc:
    name:str
    extension:str
    data:bytes
    names:list                                # 항목 이름들
    old_texts:list                            # 바꾼 뒤 남으면 안 되는 옛 글
    kept_texts:list                           # 그대로 남아야 하는 글
    fields:list = field(default_factory=list)           # 되어야 하는 칸 이름들
    sections:dict = field(default_factory=dict)         # 항목 → 옛 본문 줄들


# 워드 문서 => 제목은 색 글자, 본문은 목록 · 굵은 조각이 섞이게
def _docx(title, labels, table_rows, sections, ending, sign)->bytes:
    document = Document()
    document.core_properties.title = f'{title} 옛 제목'
    document.core_properties.author = "김가람"
    document.sections[0].header.paragraphs[0].text = "사내용"
    document.add_paragraph(title, style="Title")
    for name, value in labels:
        paragraph = document.add_paragraph()
        paragraph.add_run(f'{name}: ').bold = True
        paragraph.add_run(value)
    if len(table_rows) > 0:
        table = document.add_table(rows=len(table_rows), cols=2, style="Table Grid")
        for index, (name, value) in enumerate(table_rows):
            table.cell(index, 0).text, table.cell(index, 1).text = name, value
    for number, (name, lines) in enumerate(sections.items(), start=1):
        heading = document.add_heading(level=1)
        run = heading.add_run(f'{number}. {name}')
        run.font.color.rgb = RGBColor(0x1F, 0x4E, 0x79)
        for line in lines:
            paragraph = document.add_paragraph(style="List Bullet" if len(lines) > 1 else None)
            half = len(line) // 2                                   # 글자 모양이 다른 두 조각으로
            paragraph.add_run(line[:half]).font.size = Pt(11)
            paragraph.add_run(line[half:]).bold = True
        document.add_paragraph("")
    for line in [ending, sign]:
        if line != "":
            document.add_paragraph(line)
    output = io.BytesIO()
    document.save(output)
    return output.getvalue()


# 한글 문서 => 줄 위치 기억 · 미리보기 글이 들어 있는 모양으로
def _hwpx(title, labels, table_rows, sections, ending, sign)->bytes:
    parts = [f'# {title}'] + [f'{name}: {value}' for name, value in labels]
    if len(table_rows) > 0:
        first, others = table_rows[0], table_rows[1:]
        parts.append("\n".join([f'| {first[0]} | {first[1]} |', "|---|---|"] + [f'| {name} | {value} |' for name, value in others]))
    for number, (name, lines) in enumerate(sections.items(), start=1):
        parts.append(f'## {number}. {name}')
        parts.extend(lines)
    parts.extend(line for line in [ending, sign] if line != "")
    return make_template("\n\n".join(parts))


def old_docs()->list[OldDoc]:
    docs:list = []
    for extension, build in [(".docx", _docx), (".hwpx", _hwpx)]:
        for spec in SPECS:
            title, labels, table_rows, sections, ending, sign = spec
            old_texts = [value for _, value in labels + table_rows] + [line for lines in sections.values() for line in lines]
            kept_texts = [title] + [name for name, _ in labels + table_rows] + list(sections)
            fields = [name for name, _ in labels + table_rows] + list(sections)
            if ending.startswith("20"):
                old_texts.append(ending)
                fields.append("작성일")
            elif ending != "":
                kept_texts.append(ending)
            if sign != "":
                label, rest = sign.split(": ")
                old_texts.append(rest.split(" (")[0])
                kept_texts.append("(" + rest.split("(")[1])
                fields.append(label)
            # 이름이 같은 칸('보고자' 가 두 번)은 값도 같아 하나가 됨
            docs.append(OldDoc(name=title, extension=extension, data=build(*spec), names=list(sections), old_texts=old_texts, kept_texts=kept_texts,
                               fields=list(dict.fromkeys(fields)), sections=sections))
    return docs
