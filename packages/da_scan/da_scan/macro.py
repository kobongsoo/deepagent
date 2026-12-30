#----------------------------------------------------------------------
# 매크로 엔진 (DA-039) — VBA · Excel 4.0 매크로 시트가 있는지 파일 구조로 본다
# - 설치 : olefile (BSD)
# - 보지 않는 것 : hwp 스크립트, OOXML 안에 끼워 넣은 다른 문서 속 매크로, MHT · Word 2003 XML 로 저장한 문서
#----------------------------------------------------------------------
import io
import re
import struct
import zipfile
import zlib

import olefile                                          # pip install olefile

from .vba import module_text, suspicious_codes

__all__ = ["find_macro"]

MAX_STREAM_BYTES = 64 * 1024 * 1024                     # 압축을 풀 때의 상한
MAX_TYPES_BYTES = 4 * 1024 * 1024                       # [Content_Types].xml 상한
MAX_DEPTH = 3                                           # 문서 안의 문서를 따라 들어가는 깊이
PPT_STREAM = "PowerPoint Document"
XLS_STREAMS = ["Workbook", "Book"]


#----------------------------------------------------------------------
# -in : path = 파일, form = sniff 결과, only_suspicious = macro = "suspicious" 인지
# -out: 근거 코드들 ['vba_storage'] | ['xlm_sheet'] | ['autoexec', 'write'] | [] (없음)
#----------------------------------------------------------------------
def find_macro(path:str, form:str, only_suspicious:bool)->list[str]:
    if form == "zip":
        return _find_in_zip(path=path, only_suspicious=only_suspicious)
    if form == "ole":
        return _find_in_ole(source=path, only_suspicious=only_suspicious, depth=0)
    return []


#----------------------------------------------------------------------
# OOXML => zip 목록과 부품 종류표만 보면 되므로 깨끗한 파일은 바로 끝남
#----------------------------------------------------------------------
def _find_in_zip(path:str, only_suspicious:bool)->list[str]:
    with zipfile.ZipFile(path) as archive:
        names = [info.filename for info in archive.infolist()]
        lowered = [name.replace("\\", "/").lower() for name in names]
        types = b""
        for info in archive.infolist():
            if info.filename.lower() == "[content_types].xml" and info.flag_bits & 1 == 0:
                with archive.open(info) as f:
                    types = f.read(MAX_TYPES_BYTES).replace(b"\x00", b"").lower()       # UTF-16 으로 적어도 찾게 0 을 뺌
        # 부품 이름은 마음대로 바꿀 수 있어 종류표도 함께 봄
        has_sheet = any("/macrosheets/" in name for name in lowered) or b"macrosheet" in types
        vba_names = [names[index] for index, name in enumerate(lowered) if name.endswith("vbaproject.bin")]
        has_vba = len(vba_names) > 0 or b"vnd.ms-office.vbaproject" in types
        if has_sheet:
            return ["xlm_sheet"]
        if not has_vba:
            return []
        if not only_suspicious:
            return ["vba_storage"]
        if len(vba_names) == 0:
            return ["unreadable"]
        codes:list = []
        for name in vba_names:
            with archive.open(name) as f:
                data = f.read(MAX_STREAM_BYTES)
            codes += _find_in_ole(source=data, only_suspicious=True, depth=1) if olefile.isOleFile(data) else ["unreadable"]
        return list(dict.fromkeys(codes))


#----------------------------------------------------------------------
# 옛 Office · vbaProject.bin
#----------------------------------------------------------------------
def _find_in_ole(source, only_suspicious:bool, depth:int)->list[str]:
    ole = olefile.OleFileIO(io.BytesIO(source) if isinstance(source, bytes) else source)
    try:
        streams = ole.listdir(streams=True, storages=False)
        # 1) Excel 4.0 매크로 시트 (안에 끼워 넣은 엑셀까지)
        for entry in streams:
            if entry[-1] in XLS_STREAMS and _has_macro_sheet(ole.openstream(entry)):
                return ["xlm_sheet"]

        # 2) VBA => 'VBA' 라는 저장소 안의 흐름
        modules = [entry for entry in streams if any(part.upper() == "VBA" for part in entry[:-1])]
        codes:list = []
        if len(modules) > 0:
            if not only_suspicious:
                return ["vba_storage"]
            codes += suspicious_codes(texts=[module_text(ole.openstream(entry).read()) for entry in modules if _is_module(entry[-1])])

        # 3) 파워포인트는 매크로를 문서 흐름 안에 따로 압축해 둠
        for entry in streams:
            if entry[-1] == PPT_STREAM and depth < MAX_DEPTH:
                codes += _find_in_ppt(data=ole.openstream(entry).read(), only_suspicious=only_suspicious, depth=depth)
        return list(dict.fromkeys(codes))
    finally:
        ole.close()


# 글이 든 모듈인지 (dir · 미리 번역해 둔 것 · 양식의 배치 정보는 글이 아님)
def _is_module(name:str)->bool:
    return name.lower() not in ["dir", "_vba_project"] and re.match(r"__srp_", name, re.IGNORECASE) is None


#----------------------------------------------------------------------
# xls 의 시트 목록에 매크로 시트가 있는지 => BOUNDSHEET 레코드의 종류 칸이 1. 출처 : [MS-XLS] 2.4.28
#----------------------------------------------------------------------
def _has_macro_sheet(stream)->bool:
    is_first = True
    while True:
        header = stream.read(4)
        if len(header) < 4:
            return False
        record_id, size = struct.unpack("<HH", header)
        data = stream.read(size)
        if is_first and record_id & 0xFF != 0x09:       # BOF 로 시작하지 않으면 엑셀이 아님
            return False
        is_first = False
        if record_id == 0x0085 and len(data) >= 6 and data[5] == 1:
            return True
        if record_id == 0x000A:                         # 시트 목록이 든 첫 묶음의 끝
            return False


#----------------------------------------------------------------------
# ppt => 묶음 레코드를 차례로 보며 VBA 표시(0x0400)와 안에 든 OLE(0x1011)를 찾음. 출처 : [MS-PPT] 2.4.10 · 2.10.34
#----------------------------------------------------------------------
def _find_in_ppt(data:bytes, only_suspicious:bool, depth:int)->list[str]:
    codes:list = []
    has_flag = False
    position = 0
    while position + 8 <= len(data):
        version, record_type, size = struct.unpack_from("<HHI", data, position)
        position += 8
        is_container = version & 0x000F == 0x000F
        if is_container:                                # 안으로 들어감
            continue
        body = data[position:position + size]
        position += size
        if record_type == 0x0400 and len(body) >= 8:
            has_flag = has_flag or struct.unpack_from("<I", body, 4)[0] != 0
        if record_type == 0x1011:
            inner = _unpack_ole(body=body, is_packed=version >> 4 == 1)
            if olefile.isOleFile(inner):
                codes += _find_in_ole(source=inner, only_suspicious=only_suspicious, depth=depth + 1)
    if len(codes) == 0 and has_flag and not only_suspicious:
        return ["vba_storage"]
    return codes


def _unpack_ole(body:bytes, is_packed:bool)->bytes:
    if not is_packed:
        return body
    try:
        return zlib.decompressobj().decompress(body[4:], MAX_STREAM_BYTES)      # 앞 4바이트는 풀린 크기
    except zlib.error:
        return b""
