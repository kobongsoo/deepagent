#----------------------------------------------------------------------
# 파워포인트에 넣는 작은 아이콘 — 낱말을 보고 고르고, 선으로 된 도형으로 그림 (DA-009 US12)
# - 그림 파일이 아니라 도형 => 크게 늘려도 흐려지지 않고, 받은 사람이 색을 바꿀 수 있음. 모델도 인터넷도 쓰지 않음
# - 모양은 24 × 24 칸에 직접 그린 것 (다른 곳의 아이콘을 가져오지 않음)
#
# 호출 예시
# name = pick_icon("견적서 작성", used={"document"})       # 'calculator'
# draw_icon(slide, name, left=100, top=100, size=24, color="FFFFFF")
#----------------------------------------------------------------------
import re

from lxml import etree

from .pptx_shapes import DECORATION, DRAWING, Box, add_box

__all__ = ["ICONS", "draw_icon", "pick_icon"]

#----------------------------------------------------------------------
# 모양 : M 옮기기 · L 선 · C 곡선 · Z 닫기, O 가운데x 가운데y 반지름 = 원, R x y 너비 높이 둥글기 = 둥근 네모
#----------------------------------------------------------------------
ICONS = {
    "chart": "M4 20 L20 20 M7 16 L7 11 M12 16 L12 5 M17 16 L17 8",
    "trend": "M3 17 L9 11 L13 15 L21 7 M15 7 L21 7 L21 13",
    "target": "O12 12 9.5 O12 12 5.5 O12 12 1.2",
    "people": "O9 8 3.5 M2.5 20 C2.5 15.5 5 13.5 9 13.5 C13 13.5 15.5 15.5 15.5 20 M16 4.8 C19.5 5.5 19.5 10.5 16 11.2 M18 14 C20.5 14.8 21.5 17 21.5 20",
    "person": "O12 8 4 M4 21 C4 16 7 14 12 14 C17 14 20 16 20 21",
    "org": "R9 3 6 5 1 R2 16 6 5 1 R16 16 6 5 1 M12 8 L12 12 M5 16 L5 12 L19 12 L19 16",
    "chat": "M4 4 L20 4 C21 4 21.5 4.5 21.5 5.5 L21.5 15 C21.5 16 21 16.5 20 16.5 L11 16.5 L6 21 L6 16.5 L4 16.5 C3 16.5 2.5 16 2.5 15 L2.5 5.5 C2.5 4.5 3 4 4 4 Z M7 8.5 L17 8.5 M7 12 L13 12",
    "document": "M5 2.5 L14 2.5 L19 7.5 L19 21.5 L5 21.5 Z M14 2.5 L14 7.5 L19 7.5 M8.5 12 L15.5 12 M8.5 16 L15.5 16",
    "pen": "M4 20 L5 15.5 L16 4.5 L19.5 8 L8.5 19 Z M13.5 7 L17 10.5 M13 20.5 L20.5 20.5",
    "calculator": "R5 2.5 14 19 2 M8.5 6.5 L15.5 6.5 M8.5 11.5 L8.6 11.5 M12 11.5 L12.1 11.5 M15.5 11.5 L15.6 11.5 M8.5 16.5 L8.6 16.5 M12 16.5 L15.5 16.5",
    "truck": "M4.5 18 L2 18 L2 6 L14 6 L14 18 L8.5 18 M14 10 L18.5 10 L22 13.5 L22 18 L19.5 18 M14 18 L15.5 18 O6.5 18 2 O17.5 18 2",
    "box": "M12 2.5 L20.5 7 L20.5 17 L12 21.5 L3.5 17 L3.5 7 Z M3.5 7 L12 11.5 L20.5 7 M12 11.5 L12 21.5",
    "money": "O12 12 9.5 M7.2 8.5 L9.6 16 L12 9 L14.4 16 L16.8 8.5 M6.5 11.8 L17.5 11.8",
    "calendar": "R3.5 4.5 17 16.5 2 M3.5 9.5 L20.5 9.5 M8 2.5 L8 6.5 M16 2.5 L16 6.5 M8 14.5 L10.8 17 L16 12.5",
    "clock": "O12 12 9.5 M12 6.5 L12 12 L16 14.5",
    "check": "O12 12 9.5 M7.5 12.5 L10.8 15.5 L16.5 9",
    "shield": "M12 2.5 L20 5.5 L20 11.5 C20 16.5 16.5 20 12 21.5 C7.5 20 4 16.5 4 11.5 L4 5.5 Z M8.5 11.8 L11 14.3 L15.5 9.5",
    "lock": "R4.5 10.5 15 11 2 M8 10.5 L8 7.5 C8 2 16 2 16 7.5 L16 10.5 M12 15 L12 17.5",
    "key": "O7.5 15.5 4.5 M10.8 12.3 L20 3 M16 7 L19 10",
    "mail": "R2.5 4.5 19 15 2 M3 6 L12 13 L21 6",
    "phone": "R6.5 2.5 11 19 2 M11 18.5 L13 18.5",
    "search": "O10.5 10.5 7 M15.8 15.8 L21 21",
    "settings": "M4 7 L6.5 7 O9 7 2.5 M11.5 7 L20 7 M4 17 L12.5 17 O15 17 2.5 M17.5 17 L20 17",
    "bulb": "M9 17.5 L15 17.5 M10 21 L14 21 M9 17.5 C9 14.5 5.5 13.5 5.5 9 C5.5 0.5 18.5 0.5 18.5 9 C18.5 13.5 15 14.5 15 17.5",
    "book": "M12 6 C9.5 4 6 3.5 2.5 4 L2.5 19 C6 18.5 9.5 19 12 21 C14.5 19 18 18.5 21.5 19 L21.5 4 C18 3.5 14.5 4 12 6 Z M12 6 L12 21",
    "flag": "M5 21.5 L5 3 M5 4 L19 4 L16 8.5 L19 13 L5 13",
    "alert": "M12 3 L22 20.5 L2 20.5 Z M12 9.5 L12 14.5 M12 17.4 L12 17.5",
    "monitor": "R2.5 3.5 19 13 2 M8.5 21 L15.5 21 M12 16.5 L12 21",
    "database": "M4 5.5 C4 2 20 2 20 5.5 C20 9 4 9 4 5.5 Z M4 5.5 L4 18.5 C4 22 20 22 20 18.5 L20 5.5 M4 12 C4 15.5 20 15.5 20 12",
    "globe": "O12 12 9.5 M2.5 12 L21.5 12 M12 2.5 C6.5 7 6.5 17 12 21.5 C17.5 17 17.5 7 12 2.5 Z",
    "building": "M4.5 21.5 L4.5 3 L14.5 3 L14.5 21.5 M14.5 9 L20 9 L20 21.5 M2.5 21.5 L21.5 21.5 M8 7 L11 7 M8 11 L11 11 M8 15 L11 15",
    "heart": "M12 20.5 C4 15 2.5 11.5 2.5 8.5 C2.5 3.5 9.5 2 12 7 C14.5 2 21.5 3.5 21.5 8.5 C21.5 11.5 20 15 12 20.5 Z",
    "star": "M12 2.5 L14.9 8.6 L21.5 9.5 L16.7 14.2 L17.9 20.9 L12 17.7 L6.1 20.9 L7.3 14.2 L2.5 9.5 L9.1 8.6 Z",
    "headset": "M4.5 13 L4.5 12 C4.5 1.5 19.5 1.5 19.5 12 L19.5 13 R2.5 13 4 6 1.5 R17.5 13 4 6 1.5 M19.5 19 C19.5 21 17 21.5 13 21.5",
    "cart": "M2 3.5 L5 3.5 L8 15 L18.5 15 L21 7 L6 7 O9 19.5 1.5 O17.5 19.5 1.5",
    "plane": "M21.5 2.5 L2.5 10 L10 13.5 L13.5 21.5 Z M21.5 2.5 L10 13.5",
    "card": "R2.5 5 19 14 2 M2.5 10 L21.5 10 M6 15 L10 15",
    "list": "M9 6 L20.5 6 M9 12 L20.5 12 M9 18 L20.5 18 M4 6 L4.1 6 M4 12 L4.1 12 M4 18 L4.1 18",
    "fire": "M12 2.5 C13 7 18.5 9 18.5 14.5 C18.5 19 15.5 21.5 12 21.5 C8.5 21.5 5.5 19 5.5 14.5 C5.5 11.5 7 10 8 8.5 C8.5 10.5 9.5 11 10.5 11 C10.5 8 10.5 5 12 2.5 Z",
    "leaf": "M4 20.5 C4 8 10 4 20.5 3.5 C21 14 16 19.5 6.5 17.5 M4 20.5 C6 14 10 11 14 9.5",
    "bolt": "M13 2.5 L4.5 13.5 L11 13.5 L10 21.5 L19 10 L12.5 10 Z",
    "refresh": "M20 11 C19 3 8 1.5 4.8 8 M4.5 3.5 L4.5 8.5 L9.5 8.5 M4 13 C5 21 16 22.5 19.2 16 M19.5 20.5 L19.5 15.5 L14.5 15.5",
    "speaker": "M3 10 L3 14 L7 14 L17 19 L17 5 L7 10 Z M20 9.5 C21.3 11 21.3 13 20 14.5 M7 14 L8.5 20 L11 20 L10 15.5",
    "question": "O12 12 9.5 M9 9.8 C9 6 15 6 15 9.8 C15 12 12 12 12 14 M12 17.2 L12 17.3",
    "trash": "M4 6.5 L20 6.5 M9 6.5 L9 3.5 L15 3.5 L15 6.5 M6 6.5 L7 21 L17 21 L18 6.5 M10 10.5 L10 17 M14 10.5 L14 17",
    "medal": "O12 9 6 M8.5 14 L7 21.5 L12 19 L17 21.5 L15.5 14",
}
# 낱말 → 아이콘. 앞 줄일수록 뜻이 또렷한 말 => 먼저 맞는 줄을 씀
WORDS = [
    ("lock", "비밀번호|암호|잠금|기밀"), ("key", "권한|인증|접근|로그인"), ("fire", "화재|소화|대피"), ("bolt", "전기|에너지|전력"), ("mail", "메일|우편|회신"),
    ("phone", "휴대|모바일|스마트폰|앱"), ("phone", "전화|연락"), ("headset", "지원|고객센터|상담원|고객 서비스|응대"), ("chat", "상담|회의|논의|소통|협의|의견|면담|문의|대화"),
    ("calculator", "견적|산정|계산|예산"), ("pen", "계약|서명|작성|기안|결재|신청"), ("truck", "납품|배송|출고|운송|물류|이동"), ("box", "제품|상품|재고|자재|포장|물품"),
    ("plane", "출장|여행|발송|제출|출국"), ("card", "카드|결제|지급|정산|영수증"), ("cart", "구매|주문|발주|판매"), ("trash", "폐기|삭제|파기"),
    ("trend", "성장|증가|상승|추이|향상|확대|증대|전망"), ("money", "매출|비용|금액|수익|원가|가격|급여|손익|여비|숙박|식비"), ("chart", "실적|통계|지표|분석|현황|수치|차트"),
    ("org", "조직|본부|구성|체계|구조|총괄"), ("people", "팀|부서|직원|인력|고객|협업|참석|인원|조직원|파트너"), ("person", "담당|대표|발표자|개인|본인|신청자"),
    ("shield", "보안|안전|보호|예방|방지|백신"), ("alert", "주의|위험|경고|사고|문제|리스크|금지|이슈"), ("calendar", "일정|기간|월간|분기|연차|휴가|날짜|예정|하반기|상반기"),
    ("clock", "시간|기한|마감|신속|단축|이내"), ("target", "목표|목적|집중|전략|타깃|핵심"), ("flag", "계획|방향|추진|단계|향후|로드맵|착수|과제"), ("bulb", "제안|아이디어|개선|방안|시사점|기획|혁신|결론|요약"),
    ("book", "교육|학습|훈련|안내서|매뉴얼|지침|규정|가이드"), ("search", "검토|조사|점검|확인|검색|진단|파악|모니터링"), ("check", "승인|완료|결과|검수|합의|결정|준수|품질"),
    ("database", "데이터|백업|저장|서버|자료"), ("monitor", "컴퓨터|시스템|화면|프로그램|소프트웨어|개발|설치|업무용"), ("globe", "해외|글로벌|인터넷|네트워크|웹|시장"),
    ("building", "회사|사무실|기관|건물|기업|사업"), ("refresh", "반복|갱신|업데이트|변경|순환|재발|유지보수|후속"), ("settings", "운영|관리|설정|조정|표준|절차|프로세스"),
    ("speaker", "홍보|공지|알림|발표|마케팅|신고|보고"), ("heart", "건강|복지|만족|배려|감사"), ("medal", "성과|우수|수상|강점|효과|달성"), ("star", "특징|장점|가치|추천"),
    ("leaf", "환경|친환경|절감"), ("question", "질의|질문|궁금"), ("document", "문서|서류|보고서|내역|첨부|파일|규격"), ("list", "목차|개요|목록|항목|순서|소개"),
]
WORDS = [(name, re.compile(words)) for name, words in WORDS]
SPARE = ["check", "star", "bulb", "flag", "target", "document", "settings", "medal"]       # 맞는 낱말이 없을 때
GRID = 24
SCALE = 1000


#----------------------------------------------------------------------
# 글에 맞는 아이콘 고르기 => 같은 장에서 같은 아이콘이 되풀이되지 않게 함
# -in : texts = ['제목', '설명'] (앞의 글에서 먼저 찾음), used = 이 장에서 이미 쓴 이름들
# -out: 'chart'
#----------------------------------------------------------------------
def pick_icon(texts:list, used:set)->str:
    for text in texts:
        for name, pattern in WORDS:
            if name not in used and pattern.search(text) is not None:
                return name
    for name in SPARE:
        if name not in used:
            return name
    return SPARE[0]


# 한 점 -out: '<a:pt x="12000" y="3000"/>'
def _point(x:float, y:float)->str:
    return f'<a:pt x="{round(x * SCALE)}" y="{round(y * SCALE)}"/>'


# 모양 글 → 도형 길의 XML
def _path_xml(shape:str)->str:
    xml = ""
    for letter, body in re.findall(r"([MLCZOR])([^MLCZOR]*)", shape):
        values = [float(one) for one in body.split()]
        if letter == "M":
            xml += f"<a:moveTo>{_point(*values)}</a:moveTo>"
        elif letter == "L":
            xml += f"<a:lnTo>{_point(*values)}</a:lnTo>"
        elif letter == "C":
            xml += f"<a:cubicBezTo>{_point(*values[0:2])}{_point(*values[2:4])}{_point(*values[4:6])}</a:cubicBezTo>"
        elif letter == "Z":
            xml += "<a:close/>"
        elif letter == "O":
            x, y, radius = values
            size = round(radius * SCALE)
            xml += f'<a:moveTo>{_point(x + radius, y)}</a:moveTo><a:arcTo wR="{size}" hR="{size}" stAng="0" swAng="21600000"/><a:close/>'
        elif letter == "R":
            x, y, width, height, radius = values
            size = round(radius * SCALE)
            right, bottom = x + width, y + height

            def corner(start:int)->str:
                return f'<a:arcTo wR="{size}" hR="{size}" stAng="{start * 60000}" swAng="5400000"/>'
            xml += (f"<a:moveTo>{_point(x, y + radius)}</a:moveTo>{corner(180)}<a:lnTo>{_point(right - radius, y)}</a:lnTo>{corner(270)}"
                    f"<a:lnTo>{_point(right, bottom - radius)}</a:lnTo>{corner(0)}<a:lnTo>{_point(x + radius, bottom)}</a:lnTo>{corner(90)}<a:close/>")
    return xml


#----------------------------------------------------------------------
# 아이콘 그리기
# -in : name = ICONS 의 이름, size = 한 변 pt, color = 선 색
# -option : line_width = 선 굵기 (default=0 → 크기에 맞춤)
#----------------------------------------------------------------------
def draw_icon(slide, name:str, left:float, top:float, size:float, color:str, line_width:float=0):
    width = line_width if line_width > 0 else max(size / 13, 1.25)
    shape = add_box(slide, "rect", Box(left, top, size, size), fill=None, name=f"{DECORATION}아이콘 {name}", line=(color, width))
    settings = shape._element.spPr
    old = next(one for one in settings if one.tag.endswith("}prstGeom"))
    side = GRID * SCALE
    new = etree.fromstring(f'<a:custGeom xmlns:a="{DRAWING}"><a:avLst/><a:gdLst/><a:ahLst/><a:cxnLst/><a:rect l="0" t="0" r="r" b="b"/>'
                           f'<a:pathLst><a:path w="{side}" h="{side}" fill="none">{_path_xml(ICONS[name])}</a:path></a:pathLst></a:custGeom>')
    settings.replace(old, new)
    return shape
