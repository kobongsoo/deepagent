#----------------------------------------------------------------------
# 한글(.hwpx) · 엑셀(.xlsx) 파일을 만들 때 함께 쓰는 작은 도구 (zip 묶기 · XML 글자 다듬기)
# - 표준 라이브러리만 쓴다 => 커넥터(mpower-connector)에 이 파일을 그대로 복사해 쓰기 때문 (DA-009 · MC-008)
# - 같은 글이면 늘 같은 파일(bytes)이 나오게 한다
#   => zip 안의 날짜 · 순서 · 만든 운영체제 표시를 고정 (내 PC 저장과 문서중앙화 저장이 같은 파일인지 해시로 비교)
#   => 단, 압축 결과는 파이썬에 든 zlib 판에 따라 다를 수 있어 다른 컴퓨터끼리는 같지 않을 수 있음
#
# 호출 예시
# data = make_zip(entries=[("mimetype", b"application/hwp+zip", False), ("a.xml", b"<a/>", True)])
# text = xml_text("가 & 나")        # '가 &amp; 나' (XML 에 넣을 수 없는 글자면 ValueError)
#----------------------------------------------------------------------
import io
import zipfile

__all__ = ["make_zip", "xml_text", "xml_attribute", "ContentError", "LIST_BULLETS"]

LIST_BULLETS = ["•", "◦", "▪"]                # 글머리표 목록의 단계별 표시 (한글 · 엑셀이 같은 표시를 씀)


# 사용자에게 그대로 보여도 되는 까닭이 담긴 변환 오류 => 받는 쪽이 이 글을 그대로 알림
# - ValueError 를 이어받아, ValueError 만 잡는 예전 코드도 그대로 동작함
# - user_message 칸 => 이 파일을 import 하지 못하는 블록(mpower_save)도 getattr 로 까닭을 꺼낼 수 있게
class ContentError(ValueError):

    # -in : message = '엑셀 칸 하나에는 32,767자까지만 …'
    def __init__(self, message:str):
        super().__init__(message)
        self.user_message = message

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
FIXED_DATE = (1980, 1, 1, 0, 0, 0)            # zip 이 담을 수 있는 가장 이른 날짜 => 만든 시각을 넣지 않음
FILE_MODE = 0o644 << 16                       # 압축 파일 안의 권한 표시 (읽기 · 쓰기) — 운영체제마다 다르지 않게 고정


#----------------------------------------------------------------------
# 파일 조각들을 zip 하나로 묶기
# -in : entries = [(이름, 내용 bytes, 압축할지), ...] — 적은 순서대로 넣음
#       (한글의 mimetype 처럼 첫 항목을 압축하지 않아야 하는 형식이 있어 압축 여부를 항목마다 받음)
# -out: data:bytes = zip 파일 내용
#----------------------------------------------------------------------
def make_zip(entries:list)->bytes:
    assert len(entries) > 0, f'entries is empty'
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data, should_compress in entries:
            info = zipfile.ZipInfo(filename=name, date_time=FIXED_DATE)
            info.create_system = 0                # 0=MS-DOS => 맥 · 리눅스 · 윈도우 어디서 만들어도 같은 값
            info.external_attr = FILE_MODE
            if should_compress:
                info.compress_type = zipfile.ZIP_DEFLATED
            else:
                info.compress_type = zipfile.ZIP_STORED
            archive.writestr(info, data)
    return buffer.getvalue()


#----------------------------------------------------------------------
# XML 1.0 에 넣을 수 있는 글자인지 => 제어 글자 · 짝 없는 서로게이트 · U+FFFE/FFFF 는 안 됨
# -in : character = '가'
# -out: bool
#----------------------------------------------------------------------
def _is_xml_character(character:str)->bool:
    code = ord(character)
    if code in [0x9, 0xA, 0xD]:               # 탭 · 줄바꿈은 됨 (부르는 쪽이 따로 처리)
        return True
    if 0x20 <= code <= 0xD7FF:
        return True
    if 0xE000 <= code <= 0xFFFD:
        return True
    if 0x10000 <= code <= 0x10FFFF:
        return True
    return False


#----------------------------------------------------------------------
# 글을 XML 요소 안에 넣을 모양으로 => & < > 를 바꿈
# -in : text = '1박 < 2박 & 기타'
# -out: text:str = '1박 &lt; 2박 &amp; 기타' (넣을 수 없는 글자가 있으면 ValueError — 워드 변환과 같은 약속)
#----------------------------------------------------------------------
def xml_text(text:str)->str:
    for character in text:
        if not _is_xml_character(character):
            raise ValueError(f'XML 에 넣을 수 없는 글자:{ord(character):#x}')
    text = text.replace("&", "&amp;")         # & 를 먼저 바꿔야 아래에서 만든 &lt; 가 다시 바뀌지 않음
    text = text.replace("<", "&lt;")
    text = text.replace(">", "&gt;")
    return text


#----------------------------------------------------------------------
# 글을 XML 속성 값 안에 넣을 모양으로 => xml_text 에 더해 따옴표도 바꿈
# -in : text = '"왕복"'
# -out: text:str = '&quot;왕복&quot;'
#----------------------------------------------------------------------
def xml_attribute(text:str)->str:
    text = xml_text(text)
    text = text.replace('"', "&quot;")
    return text
